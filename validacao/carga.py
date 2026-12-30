"""Ensaio progressivo de carga em servidor temporário.

Executar da raiz com o Python do projeto: .venv/Scripts/python.exe validacao/carga.py
Usa banco, caixa, porta e processos temporários. Não toca no banco principal.
"""
import asyncio
import json
import math
import os
import socket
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
OUT = ROOT / "validacao" / "resultados_carga.json"
PYTHON = sys.executable
ORIGIN = ""
HEALTH = {}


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
    try:
        import psutil  # opcional; não é dependência obrigatória
        process = psutil.Process(pid)
        info = process.memory_info()
        times = process.cpu_times()
        return {"cpu": times.user + times.system, "rss": info.rss}
    except Exception:
        pass
    if os.name == "nt":
        # O launcher do venv no Windows inicia o Python real como processo filho;
        # somamos o processo e seus descendentes para medir o servidor de fato.
        command = (
            f"$all=@(Get-CimInstance Win32_Process); $ids=@({pid}); "
            "do { $new=@($all | Where-Object { ($ids -contains $_.ParentProcessId) -and "
            "($ids -notcontains $_.ProcessId) } | ForEach-Object { $_.ProcessId }); "
            "$ids += $new } while ($new.Count -gt 0); "
            "$cpu=0.0; $rss=0.0; foreach($p in $all) { if($ids -contains $p.ProcessId) { "
            "$cpu += [double]$p.UserModeTime + [double]$p.KernelModeTime; "
            "$rss += [double]$p.WorkingSetSize } }; "
            "Write-Output ($cpu / 10000000); Write-Output ([long]$rss)"
        )
        try:
            completed = subprocess.run(["powershell", "-NoProfile", "-Command", command],
                                       capture_output=True, text=True, timeout=15)
            lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
            return {"cpu": float(lines[0].replace(",", ".")) if len(lines) > 0 else 0.0,
                    "rss": int(lines[1]) if len(lines) > 1 else 0}
        except Exception:
            return {"cpu": 0.0, "rss": 0}
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().split()
        ticks = os.sysconf("SC_CLK_TCK")
        cpu = (int(fields[13]) + int(fields[14])) / ticks
        pages = int(Path(f"/proc/{pid}/statm").read_text().split()[1])
        return {"cpu": cpu, "rss": pages * os.sysconf("SC_PAGE_SIZE")}
    except Exception:
        return {"cpu": 0.0, "rss": 0}


async def new_client(local_addr=None):
    connector = TCPConnector(local_addr=(local_addr, 0)) if local_addr else None
    session = ClientSession(base_url=ORIGIN, cookie_jar=CookieJar(unsafe=True), connector=connector)
    response = await session.get("/api/v1/session")
    body = await response.json()
    session.headers.update({"Origin": ORIGIN, "X-CSRF": body["csrf"]})
    return session


class Player:
    def __init__(self, session, label):
        self.session = session
        self.label = label
        self.ws = None
        self.state = None
        self.cond = asyncio.Condition()
        self.seq = 0
        self.send_lock = asyncio.Lock()
        self.echo_times = []
        self.echo_latencies = []
        self.phase_delays = []
        self.countdown_expected = None
        self.board_parts = []
        self.reader = None
        self.closed = False
        self.errors = []
        self.messages = 0

    async def handle(self, message):
        self.messages += 1
        kind = message.get("type")
        if kind == "state":
            now = time.perf_counter()
            phase = message.get("phase")
            if phase == "countdown":
                self.countdown_expected = now + message.get("remaining", 0)
            elif phase == "drawing" and self.countdown_expected is not None:
                self.phase_delays.append(max(0.0, (now - self.countdown_expected) * 1000))
                self.countdown_expected = None
            self.state = message
            async with self.cond:
                self.cond.notify_all()
        elif kind in ("begin", "points"):
            if self.echo_times:
                sent = self.echo_times.pop(0)
                self.echo_latencies.append((time.perf_counter() - sent) * 1000)
        elif kind == "board":
            self.board_parts.append(message.get("part", ""))
        elif kind == "error":
            self.errors.append(message.get("code"))
        elif kind in ("chat", "answer", "ack", "snapshot", "ready", "hide", "clear"):
            pass

    async def read_loop(self):
        try:
            async for message in self.ws:
                if message.type == WSMsgType.TEXT:
                    await self.handle(json.loads(message.data))
                elif message.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.ERROR):
                    break
        except Exception:
            pass
        finally:
            self.closed = True

    async def connect(self, code):
        self.state = None
        self.board_parts = []
        self.countdown_expected = None
        self.closed = False
        self.ws = await self.session.ws_connect("/ws/v1", max_msg_size=2**20)
        await self.ws.send_json(dict(v=1, type="sync", csrf=self.session.headers["X-CSRF"], room=code))
        while True:
            message = await self.ws.receive_json(timeout=8)
            await self.handle(message)
            if message.get("type") == "ready":
                break
        self.reader = asyncio.create_task(self.read_loop())

    async def send(self, payload):
        async with self.send_lock:
            self.seq += 1
            data = dict(payload, v=1, seq=self.seq)
            if self.state and "round" not in data and self.state.get("phase") == "drawing":
                data["round"] = self.state["round"]
            await self.ws.send_json(data)

    async def wait_state(self, predicate, timeout=20):
        async with asyncio.timeout(timeout):
            async with self.cond:
                await self.cond.wait_for(lambda: self.state is not None and predicate(self.state))
                return self.state


async def post(client, path, data):
    response = await client.post("/api/v1/" + path, json=data)
    body = await response.json()
    await response.read()
    return response.status, body


async def join_player(player, code, nick):
    status, body = await post(player.session, "rooms/" + code + "/join", {"nick": nick})
    if status != 200:
        raise RuntimeError(f"join {code} {nick}: {status} {body}")
    await player.connect(code)


async def send_ready(player):
    await player.send({"type": "ready"})


async def room_activity(room, duration, metrics, stop_flag):
    players = room["players"]
    code = room["code"]
    try:
        await asyncio.gather(*(join_player(p, code, p.nick) for p in players))
        await asyncio.gather(*(send_ready(p) for p in players))
        states = await asyncio.gather(*(p.wait_state(lambda s: s["phase"] == "drawing", 15)
                                        for p in players))
        if not all(sum(1 for p in state["players"] if p["playing"]) == len(players) for state in states):
            raise RuntimeError("elenco incompleto")
        artist = next(p for p, state in zip(players, states) if state.get("word"))
        round_id = states[0]["round"]
        sent_strokes = sent_points = 0
        batches = [0]
        active = True

        async def draw_loop():
            nonlocal sent_strokes, sent_points
            next_send = time.perf_counter()
            index = 0
            while active and not stop_flag.is_set():
                if index % 25 == 0:
                    points = [[(index * 7) % 640, (index * 11) % 480]]
                    event = {"type": "begin", "color": 2, "width": 4, "points": points, "round": round_id}
                    sent_strokes += 1
                    sent_points += 1
                else:
                    points = [[(index * 7) % 640, (index * 11) % 480],
                              [(index * 13) % 640, (index * 17) % 480]]
                    event = {"type": "points", "points": points, "round": round_id}
                    sent_points += 2
                artist.echo_times.append(time.perf_counter())
                await artist.send(event)
                batches[0] += 1
                index += 1
                next_send += 0.04
                delay = next_send - time.perf_counter()
                if delay > 0:
                    await asyncio.sleep(delay)
            with suppress(Exception):
                await artist.send({"type": "end", "round": round_id})

        others = [p for p in players if p is not artist]

        async def chat_guess_loop():
            started = time.perf_counter()
            chat_n = guess_n = 0
            while time.perf_counter() - started < duration and not stop_flag.is_set():
                elapsed = time.perf_counter() - started
                if elapsed >= chat_n * 2.5:
                    target = others[chat_n % len(others)]
                    if target.state and target.state.get("phase") == "drawing":
                        try:
                            await target.send({"type": "chat", "text": f"mensagem {room['index']} {chat_n}"})
                            metrics["chat_sent"] += 1
                        except Exception:
                            metrics["send_failures"] += 1
                    chat_n += 1
                if elapsed >= guess_n * 1.5:
                    target = others[(guess_n + 1) % len(others)]
                    if target.state and target.state.get("phase") == "drawing":
                        try:
                            await target.send({"type": "guess", "text": f"errada {guess_n}",
                                               "round": round_id})
                            metrics["guesses_sent"] += 1
                        except Exception:
                            metrics["send_failures"] += 1
                    guess_n += 1
                await asyncio.sleep(0.05)

        draw_task = asyncio.create_task(draw_loop())
        mix_task = asyncio.create_task(chat_guess_loop())
        await asyncio.sleep(duration)
        active = False
        await asyncio.gather(draw_task, mix_task)
        await asyncio.sleep(0.15)

        # Ressincronização: um cliente reconecta e compara o quadro com o enviado.
        probe = players[0]
        with suppress(Exception):
            await probe.ws.close()
        await asyncio.sleep(0.05)
        await probe.connect(code)
        restored = probe.state
        board = json.loads("".join(probe.board_parts)) if probe.board_parts else []
        board_points = sum(len(stroke[2]) for stroke in board)
        room["board_ok"] = len(board) == sent_strokes and board_points == sent_points
        room["sent_strokes"] = sent_strokes
        room["sent_points"] = sent_points
        room["board_strokes"] = len(board)
        room["board_points"] = board_points
        await asyncio.gather(*(p.wait_state(lambda s: s.get("version", 0) >= restored["version"], 5)
                               for p in players))
        signatures = []
        for player in players:
            state = player.state
            signatures.append((state["phase"], state["round"], state["artist"], state["version"],
                               tuple((p["id"], p["score"], p["guessed"]) for p in state["players"])))
        room["state_ok"] = len(set(signatures)) == 1
        room["success"] = room["board_ok"] and room["state_ok"]
        metrics["draw_batches"] += batches[0]
        metrics["echo_latencies"].extend(artist.echo_latencies)
        for player in players:
            metrics["phase_delays"].extend(player.phase_delays)
            metrics["protocol_errors"].extend(player.errors)
            metrics["messages"] += player.messages
        if not room["success"]:
            metrics["rooms_diverged"] += 1
    except Exception as error:
        metrics["room_errors"].append(f"{code}: {type(error).__name__}: {error}")
        room["success"] = False
        room["error"] = f"{type(error).__name__}: {error}"


async def run_stage(pid, stage, rooms, clients, duration, metrics):
    start = time.perf_counter()
    first_sample = await asyncio.to_thread(process_sample, pid)
    samples = [first_sample]
    stop_sampling = asyncio.Event()

    async def sampler():
        while not stop_sampling.is_set():
            await asyncio.sleep(1.5)
            samples.append(await asyncio.to_thread(process_sample, pid))

    sample_task = asyncio.create_task(sampler())
    stop_flag = asyncio.Event()
    metrics.update(chat_sent=0, guesses_sent=0, send_failures=0, draw_batches=0,
                   echo_latencies=[], phase_delays=[], protocol_errors=[], messages=0,
                   rooms_diverged=0, room_errors=[])
    http_latencies = []
    stop_http = asyncio.Event()

    async def http_probe():
        paths = ("ranking?period=all", "posts?kind=all", "rooms")
        index = 0
        while not stop_http.is_set():
            path = paths[index % len(paths)]
            index += 1
            begin = time.perf_counter()
            try:
                response = await clients["control"].get("/api/v1/" + path)
                await response.read()
                if response.status != 200:
                    metrics["room_errors"].append(f"http {path}:{response.status}")
                http_latencies.append((time.perf_counter() - begin) * 1000)
            except Exception as error:
                metrics["room_errors"].append(f"http {path}:{type(error).__name__}")
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop_http.wait(), 0.5)

    http_task = asyncio.create_task(http_probe())
    await asyncio.gather(*(room_activity(room, duration, metrics, stop_flag) for room in rooms))
    stop_http.set()
    with suppress(Exception):
        await http_task
    stop_sampling.set()
    sample_task.cancel()
    with suppress(asyncio.CancelledError):
        await sample_task
    last = await asyncio.to_thread(process_sample, pid)
    samples.append(last)
    elapsed = time.perf_counter() - start
    cpu_delta = max(0.0, last["cpu"] - first_sample["cpu"])
    cpu_percent = round(cpu_delta / max(elapsed, 0.001) * 100, 2)
    memory_peak = max(s.get("rss", 0) for s in samples)
    echo = stats(metrics["echo_latencies"])
    phase = stats(metrics["phase_delays"])
    http_stats = stats(http_latencies)
    success = (not metrics["room_errors"] and metrics["rooms_diverged"] == 0
               and metrics["send_failures"] == 0 and not metrics["protocol_errors"])
    result = dict(
        stage=stage, clients=sum(len(room["players"]) for room in rooms), rooms=len(rooms),
        websockets=sum(len(room["players"]) for room in rooms),
        duration_seconds=round(elapsed, 2), activity_seconds=duration,
        draw_batches=metrics["draw_batches"], chat_sent=metrics["chat_sent"],
        guesses_sent=metrics["guesses_sent"], messages_received=metrics["messages"],
        echo_ms=echo, phase_delay_ms=phase, http_query_ms=http_stats,
        cpu_percent_one_core=cpu_percent, memory_rss_peak_bytes=memory_peak,
        memory_rss_peak_mb=round(memory_peak / 1048576, 1),
        protocol_errors=metrics["protocol_errors"][:10],
        room_errors=metrics["room_errors"][:10],
        rooms_diverged=metrics["rooms_diverged"],
        rooms_detail=[{k: room.get(k) for k in ("index", "code", "success", "board_ok", "state_ok",
                                                "sent_strokes", "sent_points", "board_strokes",
                                                "board_points", "error")}
                      for room in rooms],
        success=success,
    )
    return result


async def main():
    global ORIGIN
    results = {"environment": {"python": sys.version.split()[0], "platform": sys.platform,
                               "started_utc": datetime.now(timezone.utc).isoformat()},
               "stages": []}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        ORIGIN = f"http://127.0.0.1:{port}"
        db_path = Path(tmp) / "carga.sqlite3"
        env = dict(os.environ, REVIVAL_HOST="127.0.0.1", REVIVAL_PORT=str(port),
                   REVIVAL_ORIGIN=ORIGIN, REVIVAL_DB=str(db_path),
                   REVIVAL_MAILBOX=str(Path(tmp) / "mailbox"), REVIVAL_ENV="development")
        server = subprocess.Popen([PYTHON, "-m", "revival"], cwd=ROOT, env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            async with ClientSession(base_url=ORIGIN) as probe:
                for _ in range(100):
                    try:
                        async with probe.get("/health") as response:
                            if response.status == 200:
                                HEALTH.update(await response.json())
                                break
                    except Exception:
                        pass
                    await asyncio.sleep(0.1)
            if not HEALTH:
                raise RuntimeError("Servidor temporário não iniciou")
            results["environment"]["version"] = HEALTH.get("version")
            # Cada cliente usa um endereço loopback próprio (127.0.0.x) para
            # representar IPs independentes diante dos limites por IP.
            control = await new_client("127.0.0.250")
            response = await control.get("/api/v1/rooms")
            rooms_body = await response.json()
            standard = [r for r in rooms_body["rooms"] if r["kind"] == "standard"]
            if len(standard) < 15:
                raise RuntimeError("Salas padrão insuficientes")
            pool = [await new_client(f"127.0.0.{index + 2}") for index in range(80)]
            control_clients = {"control": control}
            stage_specs = [(1, 1, 4, 8), (2, 4, 8, 12), (3, 10, 8, 20)]
            next_room = 0
            for stage, room_count, per_room, duration in stage_specs:
                rooms = []
                offset = 0
                for index in range(room_count):
                    code = standard[next_room]["publicKey"]
                    next_room += 1
                    room_players = []
                    for seat in range(per_room):
                        player = Player(pool[offset], f"S{stage}R{index}P{seat}")
                        player.nick = f"S{stage}R{index}P{seat}"
                        room_players.append(player)
                        offset += 1
                    rooms.append({"index": index, "code": code, "players": room_players})
                result = await run_stage(server.pid, stage, rooms, control_clients, duration, {})
                result["db_bytes"] = db_path.stat().st_size if db_path.exists() else 0
                result["wal_bytes"] = (Path(str(db_path) + "-wal").stat().st_size
                                       if Path(str(db_path) + "-wal").exists() else 0)
                results["stages"].append(result)
                print(json.dumps(result, ensure_ascii=False), flush=True)
                for room in rooms:
                    for player in room["players"]:
                        with suppress(Exception):
                            await player.ws.close()
                await asyncio.sleep(0.05)
                await asyncio.gather(*(post(session, "rooms/" + room["code"] + "/leave", {})
                                       for room in rooms for session in
                                       [p.session for p in room["players"]]))
            results["summary"] = {
                "all_stages_success": all(stage["success"] for stage in results["stages"]),
                "max_clients": max(stage["clients"] for stage in results["stages"]),
                "max_websockets": max(stage["websockets"] for stage in results["stages"]),
                "echo_p95_ms": {str(stage["stage"]): stage["echo_ms"]["p95"] for stage in results["stages"]},
                "phase_p95_ms": {str(stage["stage"]): stage["phase_delay_ms"]["p95"] for stage in results["stages"]},
                "p14_reference": {"rooms": 10, "participants_per_room": 8, "duration_minutes": 15,
                                  "p95_echo_limit_ms": 250, "p95_phase_limit_ms": 500},
                "full_p14_executed": False,
                "note": "Ensaio progressivo reduzido (10 salas x 8 por 20 s no maior estágio); "
                        "o ensaio contínuo de 15 min da matriz P14 não foi executado.",
            }
            for session in [*pool, control]:
                with suppress(Exception):
                    await session.close()
        finally:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"],
                               capture_output=True, timeout=15)
            else:
                server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
    results["environment"]["finished_utc"] = datetime.now(timezone.utc).isoformat()
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")
    print(json.dumps(results["summary"], ensure_ascii=False, indent=2))
    return 0 if results["summary"]["all_stages_success"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
