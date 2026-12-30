"""Ensaio P14 contínuo em servidor temporário.

Uso: .venv/Scripts/python.exe validacao/p14.py [--minutes 15] [--output ...]
Mantém 10 salas criadas com 8 participantes cada, um artista por sala a 25
lotes/s, palpites corretos escalonados, intervalos e reinício de partidas,
com amostragem periódica de CPU, memória, handles, latências e integridade.
Não toca no banco principal; usa banco, caixa, porta e processos temporários.
"""
import argparse
import asyncio
import json
import math
import os
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path

from aiohttp import ClientSession, CookieJar, TCPConnector, WSMsgType

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "validacao" / "resultados_p14.json"
ORIGIN = ""


def percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(fraction * len(ordered)) - 1))
    return round(ordered[index], 2)


def stats(values):
    if not values:
        return dict(count=0, mean=None, p50=None, p95=None, p99=None, max=None)
    return dict(count=len(values), mean=round(statistics.fmean(values), 2),
                p50=percentile(values, .5), p95=percentile(values, .95),
                p99=percentile(values, .99), max=round(max(values), 2))


def process_sample(pid):
    if os.name == "nt":
        command = (
            f"$all=@(Get-CimInstance Win32_Process); $ids=@({pid}); "
            "do { $new=@($all | Where-Object { ($ids -contains $_.ParentProcessId) -and "
            "($ids -notcontains $_.ProcessId) } | ForEach-Object { $_.ProcessId }); "
            "$ids += $new } while ($new.Count -gt 0); "
            "$cpu=0.0; $rss=0.0; $handles=0; foreach($p in $all) { "
            "if($ids -contains $p.ProcessId) { "
            "$cpu += [double]$p.UserModeTime + [double]$p.KernelModeTime; "
            "$rss += [double]$p.WorkingSetSize; $handles += [int]$p.HandleCount } }; "
            "Write-Output ($cpu / 10000000); Write-Output ([long]$rss); "
            "Write-Output ([int]$handles)"
        )
        try:
            completed = subprocess.run(["powershell", "-NoProfile", "-Command", command],
                                       capture_output=True, text=True, timeout=15)
            lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
            return {"cpu": float(lines[0].replace(",", ".")) if len(lines) > 0 else 0.0,
                    "rss": int(lines[1]) if len(lines) > 1 else 0,
                    "handles": int(lines[2]) if len(lines) > 2 else 0}
        except Exception:
            return {"cpu": 0.0, "rss": 0, "handles": 0}
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().split()
        ticks = os.sysconf("SC_CLK_TCK")
        cpu = (int(fields[13]) + int(fields[14])) / ticks
        pages = int(Path(f"/proc/{pid}/statm").read_text().split()[1])
        handles = len(os.listdir(f"/proc/{pid}/fd"))
        return {"cpu": cpu, "rss": pages * os.sysconf("SC_PAGE_SIZE"), "handles": handles}
    except Exception:
        return {"cpu": 0.0, "rss": 0, "handles": 0}


async def new_client(local_addr=None):
    connector = TCPConnector(local_addr=(local_addr, 0)) if local_addr else None
    session = ClientSession(base_url=ORIGIN, cookie_jar=CookieJar(unsafe=True), connector=connector)
    response = await session.get("/api/v1/session")
    body = await response.json()
    session.headers.update({"Origin": ORIGIN, "X-CSRF": body["csrf"]})
    return session


async def api(client, path, data=None, method=None):
    response = await client.request(method or ("POST" if data is not None else "GET"),
                                    "/api/v1/" + path, json=data)
    body = await response.json() if response.status != 204 else {}
    if response.status >= 400:
        raise RuntimeError(f"{path}: {response.status} {body}")
    if isinstance(body, dict) and "csrf" in body:
        client.headers["X-CSRF"] = body["csrf"]
    return body


class Room:
    def __init__(self, index, code, players):
        self.index = index
        self.code = code
        self.players = players
        self.cond = asyncio.Condition()
        self.latest = None
        self.ready_sent = False
        self.driven = set()
        self.probed = set()
        self.probe_count = 0
        self.sent_counts = {}
        self.results = {
            "index": index, "code": code, "rounds_driven": 0, "probes": 0,
            "board_checks": 0, "board_failures": 0, "state_checks": 0,
            "state_failures": 0, "unexpected_disconnects": 0, "errors": [],
            "games_started": 0, "results_seen": 0,
        }

    def player_by_uid(self, uid):
        for player in self.players:
            if player.uid == uid:
                return player
        return None


class Player:
    def __init__(self, room, session, label, nick, index):
        self.room = room
        self.session = session
        self.label = label
        self.nick = nick
        self.index = index
        self.ws = None
        self.state = None
        self.uid = None
        self.seq = 0
        self.send_lock = asyncio.Lock()
        self.echo_times = []
        self.echo_latencies = []
        self.phase_delays = []
        self.countdown_expected = None
        self.board_parts = []
        self.errors = []
        self.version_gaps = 0
        self.last_version = None
        self.closed = False
        self.reconnecting = False
        self.reader = None
        self.generation = 0

    async def handle(self, message):
        kind = message.get("type")
        version = message.get("version")
        if version is not None:
            if self.last_version is not None and version != self.last_version + 1:
                self.version_gaps += 1
            self.last_version = version
        if kind == "state":
            now = time.perf_counter()
            if message.get("you") is not None:
                self.uid = message["you"]
            phase = message.get("phase")
            if phase == "countdown":
                self.countdown_expected = now + message.get("remaining", 0)
            elif phase == "drawing" and self.countdown_expected is not None:
                self.phase_delays.append(max(0.0, (now - self.countdown_expected) * 1000))
                self.countdown_expected = None
            self.state = message
            async with self.room.cond:
                if self.room.latest is None or message["version"] > self.room.latest["version"]:
                    self.room.latest = message
                self.room.cond.notify_all()
        elif kind in ("begin", "points"):
            if self.echo_times:
                sent = self.echo_times.pop(0)
                self.echo_latencies.append((time.perf_counter() - sent) * 1000)
        elif kind == "board":
            self.board_parts.append(message.get("part", ""))
        elif kind == "error":
            self.errors.append(message.get("code"))

    async def read_loop(self, generation):
        try:
            async for message in self.ws:
                if message.type == WSMsgType.TEXT:
                    await self.handle(json.loads(message.data))
                elif message.type == WSMsgType.CLOSE:
                    break
        except Exception:
            pass
        finally:
            if generation == self.generation:
                self.closed = True
                if not self.reconnecting:
                    self.room.results["unexpected_disconnects"] += 1

    async def connect(self):
        self.state = None
        self.board_parts = []
        self.countdown_expected = None
        self.closed = False
        self.last_version = None
        self.generation += 1
        generation = self.generation
        self.ws = await self.session.ws_connect("/ws/v1", max_msg_size=2**20)
        await self.ws.send_json(dict(v=1, type="sync", room=self.room.code,
                                     csrf=self.session.headers["X-CSRF"]))
        while True:
            message = await self.ws.receive_json(timeout=8)
            await self.handle(message)
            if message.get("type") == "ready":
                break
        self.reader = asyncio.create_task(self.read_loop(generation))

    async def send(self, payload):
        async with self.send_lock:
            self.seq += 1
            data = dict(payload, v=1, seq=self.seq)
            if "round" not in data and self.state and self.state.get("phase") == "drawing":
                data["round"] = self.state["round"]
            await self.ws.send_json(data)


async def wait_phase_not(room, phase, timeout, stop):
    async with asyncio.timeout(timeout):
        async with room.cond:
            await room.cond.wait_for(
                lambda: stop.is_set() or (room.latest is not None and room.latest["phase"] != phase))


async def drive_round(room, state, stop, draw_seconds):
    round_id = state["round"]
    artist = room.player_by_uid(state["artist"])
    artist_state = await wait_player_state(artist, lambda s: s.get("phase") == "drawing" and s.get("round") == round_id, 3)
    word = artist_state.get("word")
    if artist is None or not word:
        room.results["errors"].append(f"rodada {round_id}: artista/palavra ausente")
        return
    strokes = points = batches = 0

    async def draw_loop():
        nonlocal strokes, points, batches
        started = time.perf_counter()
        index = 0
        while time.perf_counter() - started < draw_seconds and not stop.is_set():
            cycle = time.perf_counter()
            if index % 25 == 0:
                batch = [[(index * 7) % 640, (index * 11) % 480]]
                event = {"type": "begin", "color": 2, "width": 4, "points": batch, "round": round_id}
                strokes += 1
                points += 1
            else:
                batch = [[(index * 7) % 640, (index * 11) % 480],
                         [(index * 13) % 640, (index * 17) % 480]]
                event = {"type": "points", "points": batch, "round": round_id}
                points += 2
            artist.echo_times.append(time.perf_counter())
            await artist.send(event)
            batches += 1
            index += 1
            delay = 0.04 - (time.perf_counter() - cycle)
            if delay > 0:
                await asyncio.sleep(delay)

    await draw_loop()
    try:
        await artist.send({"type": "end", "round": round_id})
        async with asyncio.timeout(1):
            while artist.echo_times:
                await asyncio.sleep(0.01)
    except Exception:
        room.results["errors"].append(f"rodada {round_id}: eco pendente")
        artist.echo_times.clear()
    room.sent_counts[round_id] = (strokes, points)
    room.results["rounds_driven"] += 1
    if stop.is_set():
        return batches
    guessers = [p for p in room.players if p is not artist]
    for index, guesser in enumerate(guessers):
        try:
            await guesser.send({"type": "guess", "text": word, "round": round_id})
        except Exception as error:
            room.results["errors"].append(f"palpite {round_id}: {type(error).__name__}")
        await asyncio.sleep(0.07)
    try:
        await wait_phase_not(room, "drawing", 4, stop)
    except TimeoutError:
        room.results["errors"].append(f"rodada {round_id}: não fechou após palpites")
    return batches


async def wait_player_state(player, predicate, timeout):
    async with asyncio.timeout(timeout):
        while player.state is None or not predicate(player.state):
            await asyncio.sleep(0.01)
        return player.state


async def probe_room(room, round_id, stop):
    if stop.is_set():
        return
    probe = room.players[room.probe_count % len(room.players)]
    room.probe_count += 1
    room.results["probes"] += 1
    probe.reconnecting = True
    try:
        await probe.ws.close()
        await asyncio.sleep(0.05)
        await probe.connect()
        restored = probe.state
        expected_strokes, expected_points = room.sent_counts.get(round_id, (None, None))
        board = json.loads("".join(probe.board_parts)) if probe.board_parts else []
        board_strokes = len(board)
        board_points = sum(len(stroke[2]) for stroke in board)
        room.results["board_checks"] += 1
        if expected_strokes is None or (board_strokes, board_points) != (expected_strokes, expected_points):
            room.results["board_failures"] += 1
            room.results["errors"].append(
                f"quadro {round_id}: enviado {(expected_strokes, expected_points)} recebido {(board_strokes, board_points)}")
        async with asyncio.timeout(4):
            while True:
                versions = {p.state["version"] for p in room.players if p.state is not None}
                if len(versions) == 1 and versions != {None}:
                    break
                await asyncio.sleep(0.01)
        signatures = []
        for player in room.players:
            state = player.state
            signatures.append((state["phase"], state["round"], state["artist"], state["version"],
                               tuple((p["id"], p["score"], p["guessed"]) for p in state["players"])))
        room.results["state_checks"] += 1
        if len(set(signatures)) != 1:
            room.results["state_failures"] += 1
            room.results["errors"].append(f"estado divergente na rodada {round_id}")
    except Exception as error:
        room.results["errors"].append(f"sondagem {round_id}: {type(error).__name__}: {error}")
    finally:
        probe.reconnecting = False


async def driver(room, stop, draw_seconds):
    last_key = None
    while not stop.is_set():
        async with room.cond:
            await room.cond.wait_for(
                lambda: stop.is_set() or (room.latest is not None and
                                          (room.latest["version"], room.latest["phase"], room.latest["round"]) != last_key))
            if stop.is_set():
                break
            state = room.latest
            last_key = (state["version"], state["phase"], state["round"])
        phase = state["phase"]
        if phase == "waiting":
            if not room.ready_sent:
                room.ready_sent = True
                await asyncio.gather(*(p.send({"type": "ready"}) for p in room.players))
        elif phase == "countdown":
            room.ready_sent = True
        elif phase == "drawing":
            round_id = state["round"]
            if round_id not in room.driven:
                room.driven.add(round_id)
                await drive_round(room, state, stop, draw_seconds)
        elif phase == "interval":
            round_id = state["round"]
            if round_id not in room.probed and (room.results["rounds_driven"] - 1) % 5 == 0:
                room.probed.add(round_id)
                await probe_room(room, round_id, stop)
        elif phase == "result":
            room.results["results_seen"] += 1
            room.ready_sent = False
        elif phase == "saving":
            room.results["errors"].append("sala entrou em saving")


def db_integrity(path):
    if not path.exists():
        return {}
    connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        result = {}
        result["integrity"] = connection.execute("PRAGMA integrity_check").fetchone()[0]
        result["foreign_keys"] = len(connection.execute("PRAGMA foreign_key_check").fetchall())
        result["games_by_state"] = {row[0]: row[1] for row in connection.execute(
            "SELECT state,count(*) FROM games GROUP BY state")}
        result["rounds_by_state_reason"] = {
            f"{row[0]}/{row[1]}": row[2] for row in connection.execute(
                "SELECT state,coalesce(reason,'-'),count(*) FROM game_rounds GROUP BY state,reason")}
        result["guesses"] = connection.execute("SELECT count(*),sum(correct) FROM guesses").fetchone()[:]
        result["scores"] = connection.execute("SELECT count(*) FROM scores").fetchone()[0]
        result["wrong_guess_scores"] = connection.execute(
            "SELECT count(*) FROM scores s JOIN guesses g ON g.id=s.guess WHERE g.correct=0").fetchone()[0]
        result["duplicate_credits"] = connection.execute(
            "SELECT count(*) FROM (SELECT guess,kind,count(*) c FROM scores GROUP BY guess,kind HAVING c>1)"
        ).fetchone()[0]
        result["correct_without_two_credits"] = connection.execute(
            """SELECT count(*) FROM (SELECT g.id FROM guesses g
               LEFT JOIN scores s ON s.guess=g.id WHERE g.correct=1
               GROUP BY g.id HAVING count(s.guess)!=2 OR
               sum(CASE WHEN s.kind='guess' THEN 1 ELSE 0 END)!=1 OR
               sum(CASE WHEN s.kind='artist' THEN 1 ELSE 0 END)!=1)""").fetchone()[0]
        result["score_total_points"] = connection.execute("SELECT coalesce(sum(points),0) FROM scores").fetchone()[0]
        return result
    finally:
        connection.close()


async def main():
    global ORIGIN
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=float, default=15.0)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--target", type=int, default=150)
    parser.add_argument("--draw-seconds", type=float, default=8.0)
    parser.add_argument("--sample-seconds", type=float, default=5.0)
    args = parser.parse_args()
    duration = args.minutes * 60
    results = {
        "environment": {
            "python": sys.version.split()[0], "platform": sys.platform,
            "started_utc": datetime.now(timezone.utc).isoformat(),
            "version": None, "duration_target_seconds": duration,
            "rooms": 10, "participants_per_room": 8,
            "room": {"target": args.target, "drawSec": 30, "intervalSec": 5, "capacity": 8,
                     "themes": 1, "toolkit": "full"},
            "draw_seconds_per_round": args.draw_seconds,
            "client_source_addresses": "127.0.0.2..81 (cada cliente virtual em IP loopback próprio)",
        },
        "targets": {"echo_p95_ms_lt": 250, "phase_p95_ms_lt": 500,
                    "zero_duplicate_credits": True, "zero_divergence_after_resync": True},
        "samples": [],
    }
    rooms = []
    all_players = []
    owner = control = None
    server = None
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        ORIGIN = f"http://127.0.0.1:{port}"
        db_path = Path(tmp) / "p14.sqlite3"
        mailbox = Path(tmp) / "mailbox"
        env = dict(os.environ, REVIVAL_HOST="127.0.0.1", REVIVAL_PORT=str(port),
                   REVIVAL_ORIGIN=ORIGIN, REVIVAL_DB=str(db_path),
                   REVIVAL_MAILBOX=str(mailbox), REVIVAL_ENV="development")
        server = subprocess.Popen([sys.executable, "-m", "revival"], cwd=ROOT, env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            async with ClientSession(base_url=ORIGIN) as probe:
                for _ in range(100):
                    try:
                        async with probe.get("/health") as response:
                            if response.status == 200:
                                results["environment"]["version"] = (await response.json())["version"]
                                break
                    except Exception:
                        pass
                    await asyncio.sleep(0.1)
            if results["environment"]["version"] is None:
                raise RuntimeError("Servidor temporário não iniciou")
            control = await new_client("127.0.0.250")
            owner = await new_client("127.0.0.251")
            address = "p14@example.org"
            await api(owner, "users", dict(nick="DonoP14", email=address, confirmEmail=address,
                                            name="Dono P14", password="password-test",
                                            confirmPassword="password-test", accepted=True))
            await api(owner, "sessions", dict(nick="DonoP14", password="password-test"))
            room_codes = []
            for index in range(10):
                config = dict(name=f"P14 Sala {index + 1:02d}", visibility="public", categories=[1],
                              capacity=8, target=args.target, drawSec=30, intervalSec=5,
                              difficulty=0, toolkit="full")
                body = await api(owner, "rooms", config)
                room_codes.append(body["publicKey"])
            sessions = [await new_client(f"127.0.0.{index + 2}") for index in range(80)]
            for index in range(10):
                room = Room(index, room_codes[index], [])
                for seat in range(8):
                    position = index * 8 + seat
                    player = Player(room, sessions[position], f"R{index + 1}P{seat + 1}",
                                    f"P14R{index + 1:02d}P{seat + 1}", position)
                    room.players.append(player)
                    all_players.append(player)
                rooms.append(room)
            await asyncio.gather(*(api(p.session, "rooms/" + p.room.code + "/join", {"nick": p.nick})
                                   for p in all_players))
            await asyncio.gather(*(p.connect() for p in all_players))
            start = time.perf_counter()
            stop = asyncio.Event()
            sample_task = asyncio.create_task(sample_loop(server.pid, start, stop, args.sample_seconds, results))
            drivers = [asyncio.create_task(driver(room, stop, args.draw_seconds)) for room in rooms]

            async def progress():
                while not stop.is_set():
                    await asyncio.sleep(30)
                    if not stop.is_set():
                        elapsed = time.perf_counter() - start
                        rounds = sum(room.results["rounds_driven"] for room in rooms)
                        print(json.dumps({"progress_seconds": round(elapsed, 1), "rounds_driven": rounds,
                                          "errors": sum(len(r.results["errors"]) for r in rooms)}), flush=True)

            progress_task = asyncio.create_task(progress())
            while time.perf_counter() - start < duration:
                await asyncio.sleep(min(1.0, max(0.0, duration - (time.perf_counter() - start))))
            stop.set()
            for room in rooms:
                async with room.cond:
                    room.cond.notify_all()
            await asyncio.gather(*drivers, return_exceptions=True)
            progress_task.cancel()
            with suppress(asyncio.CancelledError):
                await progress_task
            sample_task.cancel()
            with suppress(asyncio.CancelledError):
                await sample_task
            elapsed = time.perf_counter() - start
            final_sample = await asyncio.to_thread(process_sample, server.pid)
            results["duration_seconds"] = round(elapsed, 2)
            results["final_sample"] = final_sample
            results["db"] = await asyncio.to_thread(db_integrity, db_path)
            results["db_bytes"] = db_path.stat().st_size if db_path.exists() else 0
            results["wal_bytes"] = (Path(str(db_path) + "-wal").stat().st_size
                                    if Path(str(db_path) + "-wal").exists() else 0)
            echo = []
            phase = []
            version_gaps = 0
            protocol_errors = []
            for player in all_players:
                echo.extend(player.echo_latencies)
                phase.extend(player.phase_delays)
                version_gaps += player.version_gaps
                protocol_errors.extend(player.errors)
            results["echo_ms"] = stats(echo)
            results["phase_delay_ms"] = stats(phase)
            results["version_gaps"] = version_gaps
            results["protocol_errors"] = protocol_errors[:20]
            results["protocol_error_count"] = len(protocol_errors)
            results["rooms"] = [room.results for room in rooms]
            results["totals"] = {
                "rounds_driven": sum(room.results["rounds_driven"] for room in rooms),
                "games_finished": results["db"].get("games_by_state", {}).get("finished", 0),
                "probes": sum(room.results["probes"] for room in rooms),
                "board_checks": sum(room.results["board_checks"] for room in rooms),
                "board_failures": sum(room.results["board_failures"] for room in rooms),
                "state_checks": sum(room.results["state_checks"] for room in rooms),
                "state_failures": sum(room.results["state_failures"] for room in rooms),
                "unexpected_disconnects": sum(room.results["unexpected_disconnects"] for room in rooms),
                "room_errors": [error for room in rooms for error in room.results["errors"]][:20],
                "room_error_count": sum(len(room.results["errors"]) for room in rooms),
            }
            results["samples_analysis"] = analyse_samples(results["samples"], results["environment"]["duration_target_seconds"])
            results["passed"] = (
                results["echo_ms"]["p95"] is not None and results["echo_ms"]["p95"] < 250
                and results["phase_delay_ms"]["p95"] is not None and results["phase_delay_ms"]["p95"] < 500
                and results["totals"]["board_failures"] == 0
                and results["totals"]["state_failures"] == 0
                and results["totals"]["unexpected_disconnects"] == 0
                and results["totals"]["room_error_count"] == 0
                and results["protocol_error_count"] == 0
                and results["version_gaps"] == 0
                and results["db"].get("wrong_guess_scores") == 0
                and results["db"].get("duplicate_credits") == 0
                and results["db"].get("correct_without_two_credits") == 0
                and results["db"].get("integrity") == "ok"
                and results["db"].get("foreign_keys") == 0
                and results["duration_seconds"] >= duration - 1
            )
            for session in [*sessions, owner, control]:
                with suppress(Exception):
                    await session.close()
        finally:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"],
                               capture_output=True, timeout=15)
            else:
                server.terminate()
            with suppress(Exception):
                server.wait(timeout=10)
    results["environment"]["finished_utc"] = datetime.now(timezone.utc).isoformat()
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")
    summary = {key: results[key] for key in ("environment", "duration_seconds", "echo_ms",
                                             "phase_delay_ms", "version_gaps", "protocol_error_count",
                                             "totals", "db", "samples_analysis", "passed")}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if results["passed"] else 1


async def sample_loop(pid, start, stop, interval, results):
    while not stop.is_set():
        sample = await asyncio.to_thread(process_sample, pid)
        sample["t"] = round(time.perf_counter() - start, 2)
        results["samples"].append(sample)
        try:
            await asyncio.wait_for(stop.wait(), interval)
        except asyncio.TimeoutError:
            pass


def analyse_samples(samples, duration):
    if not samples:
        return {}
    for previous, current in zip(samples, samples[1:]):
        dt = max(current["t"] - previous["t"], 0.001)
        current["cpu_percent"] = round(max(0.0, current["cpu"] - previous["cpu"]) / dt * 100, 2)
    cpu = [sample["cpu_percent"] for sample in samples[1:] if "cpu_percent" in sample]
    rss_mb = [sample["rss"] / 1048576 for sample in samples]
    handles = [sample["handles"] for sample in samples]
    third = max(1, len(samples) // 3)
    first_avg = round(statistics.fmean(rss_mb[:third]), 2)
    last_avg = round(statistics.fmean(rss_mb[-third:]), 2)
    return {
        "samples_count": len(samples),
        "cpu_percent_mean": round(statistics.fmean(cpu), 2) if cpu else None,
        "cpu_percent_p95": percentile(cpu, .95),
        "cpu_percent_max": round(max(cpu), 2) if cpu else None,
        "rss_start_mb": round(rss_mb[0], 2),
        "rss_min_mb": round(min(rss_mb), 2),
        "rss_max_mb": round(max(rss_mb), 2),
        "rss_end_mb": round(rss_mb[-1], 2),
        "rss_first_third_avg_mb": first_avg,
        "rss_last_third_avg_mb": last_avg,
        "rss_delta_last_vs_first_mb": round(last_avg - first_avg, 2),
        "handles_start": handles[0],
        "handles_min": min(handles),
        "handles_max": max(handles),
        "handles_end": handles[-1],
        "handles_delta": handles[-1] - handles[0],
    }


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
