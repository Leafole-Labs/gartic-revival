"""Testes de concorrência da Etapa 7. Somente bancos temporários."""
import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from aiohttp import ClientSession, CookieJar, WSMsgType
from aiohttp.test_utils import TestServer

from revival.app import create_app
from revival.auth import HOUR
from revival.config import Settings
from revival.database import connect
from revival.services import SERVICES


try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin

class ConcurrencyStage7(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = Settings(self.root / "test.db")
        self.app = create_app(self.settings)
        self.service = self.app[SERVICES]
        self.server = TestServer(self.app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        await bootstrap_admin(self.server, self.settings)

    async def client(self):
        client = ClientSession(base_url=self.server.make_url("/"), cookie_jar=CookieJar(unsafe=True))
        self.addAsyncCleanup(client.close)
        response = await client.get("/api/v1/session")
        client.headers.update({"Origin": self.settings.origin,
                               "X-CSRF": (await response.json())["csrf"]})
        return client

    async def api(self, client, path, data=None, method=None, status=200):
        response = await client.request(method or ("POST" if data is not None else "GET"),
                                        "/api/v1/" + path, json=data)
        value = await response.json() if response.status != 204 else {}
        self.assertEqual(response.status, status, (path, value))
        if "csrf" in value:
            client.headers["X-CSRF"] = value["csrf"]
        return value

    def token(self):
        return next((self.root / "mailbox").glob("*.txt")).read_text(encoding="utf8").strip().split("=")[-1]

    async def account(self, nick):
        client = await self.client()
        address = nick.lower() + "@example.org"
        fields = dict(nick=nick, email=address, confirmEmail=address, name=nick,
                      password="password-test", confirmPassword="password-test", accepted=True)
        await self.api(client, "users", fields)
        await self.api(client, "sessions", dict(nick=nick, password="password-test"))
        return client

    @staticmethod
    def room_config(**overrides):
        config = dict(name="Sala Concorrente", visibility="public", categories=[1], target=50,
                      drawSec=30, intervalSec=5, difficulty=0, capacity=2, toolkit="full")
        config.update(overrides)
        return config

    async def connect(self, client, code):
        socket = await client.ws_connect("/ws/v1")
        self.addAsyncCleanup(socket.close)
        await socket.send_json(dict(type="sync", v=1, room=code, csrf=client.headers["X-CSRF"]))
        await self.receive(socket, "ready")
        return socket

    async def receive(self, socket, kind):
        for _ in range(120):
            event = await socket.receive_json(timeout=4)
            if event.get("type") == kind:
                return event
        self.fail(kind)

    async def phase(self, socket, name):
        for _ in range(120):
            event = await self.receive(socket, "state")
            if event["phase"] == name:
                return event
        self.fail(name)

    async def until_phase(self, socket, names):
        for _ in range(120):
            event = await self.receive(socket, "state")
            if event["phase"] in names:
                return event
        self.fail(str(names))

    async def wait_close(self, socket):
        async with asyncio.timeout(4):
            while True:
                message = await socket.receive()
                if message.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING):
                    return message.data

    async def play_match(self, first, second, code, stamp):
        x, y = await self.connect(first, code), await self.connect(second, code)
        for socket in (x, y):
            await socket.send_json(dict(v=1, type="ready", seq=1))
        await self.phase(x, "countdown")
        stamp[0] += 6
        sockets, seq = [x, y], [2, 2]
        for turn in range(4):
            if turn:
                stamp[0] += 11
            states = [await self.phase(x, "drawing"), await self.phase(y, "drawing")]
            artist_index = 0 if states[0]["word"] else 1
            self.assertIsNone(states[1 - artist_index]["word"])
            guesser = sockets[1 - artist_index]
            seq[1 - artist_index] += 1
            await guesser.send_json(dict(v=1, type="guess", seq=seq[1 - artist_index],
                                         round=states[0]["round"], text=states[artist_index]["word"]))
            await self.phase(x, "interval")
            await self.phase(y, "interval")
        stamp[0] += 11
        result = await self.phase(x, "result")
        stamp[0] += 11
        await self.phase(x, "waiting")
        return result

    async def test_last_seat_concurrent_joins_and_leave_invariants(self):
        owner = await self.account("Dona")
        code = (await self.api(owner, "rooms", self.room_config(name="Disputa")))["publicKey"]
        guests = [await self.client() for _ in range(10)]

        async def attempt(index, guest):
            response = await guest.post("/api/v1/rooms/" + code + "/join", json={"nick": f"G{index:02d}"})
            body = await response.json()
            return response.status, body

        results = await asyncio.gather(*(attempt(i, g) for i, g in enumerate(guests)))
        statuses = [status for status, _ in results]
        self.assertEqual((statuses.count(200), statuses.count(409)), (2, 8))
        room = await self.api(owner, "rooms/" + code)
        self.assertEqual(room["occupied"], 2)
        db = self.service.db
        self.assertEqual(await db.query(
            "SELECT count(*) FROM room_members rm JOIN rooms r ON r.id=rm.room WHERE r.publicKey=? AND leftAt IS NULL",
            (code,)), [(2,)])

        winners = [g for g, (status, _) in zip(guests, results) if status == 200]
        newcomer = next(g for g, (status, _) in zip(guests, results) if status == 409)
        capacity_seen = []

        async def monitor():
            while True:
                count = (await db.query(
                    "SELECT count(*) FROM room_members rm JOIN rooms r ON r.id=rm.room WHERE r.publicKey=? AND leftAt IS NULL",
                    (code,)))[0][0]
                capacity_seen.append(count)
                await asyncio.sleep(0.002)

        async def leave(guest):
            response = await guest.post("/api/v1/rooms/" + code + "/leave", json={})
            await response.read()
            return response.status

        watcher = asyncio.create_task(monitor())
        try:
            outcome = await asyncio.gather(
                leave(winners[0]), leave(winners[1]), attempt(99, newcomer))
        finally:
            watcher.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await watcher
        self.assertEqual(outcome[0], 200)
        self.assertEqual(outcome[1], 200)
        self.assertIn(outcome[2][0], (200, 409))
        self.assertLessEqual(max(capacity_seen), 2)
        room = await self.api(owner, "rooms/" + code)
        active = (await db.query(
            "SELECT count(*) FROM room_members rm JOIN rooms r ON r.id=rm.room WHERE r.publicKey=? AND leftAt IS NULL",
            (code,)))[0][0]
        self.assertEqual(room["occupied"], active)
        self.assertIn(active, (0, 1))
        self.assertFalse(await db.query("PRAGMA foreign_key_check"))

    async def test_multiple_matches_parallel(self):
        accounts = [await self.account(nick) for nick in ("Ana", "Bia", "Caio", "Davi")]
        a1, a2, b1, b2 = accounts
        standard = [r for r in (await self.api(a1, "rooms"))["rooms"] if r["kind"] == "standard"][:2]
        matches = []
        for room, pair in zip(standard, ((a1, a2), (b1, b2))):
            code = room["publicKey"]
            for client in pair:
                await self.api(client, "rooms/" + code + "/join", {})
            matches.append((code, pair[0], pair[1]))
        guests = [await self.client() for _ in range(6)]
        for index in range(3):
            code = (await self.api(a1, "rooms", self.room_config(name=f"Paralela {index}")))["publicKey"]
            pair = (guests[2 * index], guests[2 * index + 1])
            await self.api(pair[0], "rooms/" + code + "/join", dict(nick=f"Convid{2 * index:02d}"))
            await self.api(pair[1], "rooms/" + code + "/join", dict(nick=f"Convid{2 * index + 1:02d}"))
            matches.append((code, pair[0], pair[1]))

        jobs = []
        for code, first, second in matches:
            match = self.service.games[code]
            stamp = [100.0]
            match.clock = lambda value=stamp: value[0]
            match.cfg["target"] = 50
            jobs.append(self.play_match(first, second, code, stamp))
        async with asyncio.timeout(40):
            results = await asyncio.gather(*jobs)
        self.assertEqual(len(results), 5)
        self.assertTrue(all(result["phase"] == "result" for result in results))
        db = self.service.db
        self.assertEqual(await db.query("SELECT count(*) FROM games WHERE state='finished'"), [(5,)])
        self.assertEqual(await db.query("SELECT count(*),sum(points) FROM scores"), [(40, 500)])
        ranking = (await self.api(a1, "ranking?period=all"))["rows"]
        self.assertEqual(sum(row["wins"] for row in ranking), 2)
        self.assertEqual(len(ranking), 4)
        self.assertFalse(await db.query("PRAGMA foreign_key_check"))

    async def test_concurrent_writes_reads_and_backups(self):
        author = await self.account("Autora")
        db = self.service.db

        async def saves():
            return await asyncio.gather(*(
                self.api(author, "drawings", dict(operations=[[0, 4, [[i % 639, i]]]]))
                for i in range(5)))

        async def reads():
            for _ in range(10):
                await db.query("SELECT count(*) FROM drawings")
                await self.api(author, "ranking?period=all")

        async def bump():
            for _ in range(20):
                await db.write(lambda conn: conn.execute(
                    "UPDATE rooms SET revision=revision+1 WHERE id=1").rowcount)

        async def snapshots():
            return [await db.backup() for _ in range(2)]

        async with asyncio.timeout(40):
            _, _, _, _, backups = await asyncio.gather(saves(), reads(), bump(), bump(), snapshots())
        self.assertEqual(await db.query("SELECT count(*) FROM drawings"), [(5,)])
        self.assertEqual(await db.query("SELECT revision FROM rooms WHERE id=1"), [(41,)])
        self.assertEqual(len(backups), 2)
        for path in backups:
            with closing(connect(path, True)) as copy:
                self.assertEqual(copy.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                self.assertFalse(copy.execute("PRAGMA foreign_key_check").fetchall())
        self.assertFalse(await db.query("PRAGMA foreign_key_check"))

    async def test_revocation_during_join_and_reconnect_race(self):
        user = await self.account("Revoga")
        observer = await self.account("Observadora")
        code = next(r for r in (await self.api(observer, "rooms"))["rooms"] if r["kind"] == "standard")["publicKey"]
        origin = self.settings.origin
        db = self.service.db
        match = None
        for iteration in range(8):
            async def join():
                response = await user.post("/api/v1/rooms/" + code + "/join", json={})
                await response.read()
                return response.status

            async def logout():
                response = await user.delete("/api/v1/session", headers={
                    "Origin": origin, "X-CSRF": user.headers["X-CSRF"]})
                await response.read()
                return response.status

            joined, logged_out = await asyncio.gather(join(), logout())
            self.assertIn(joined, (200, 401, 403))
            self.assertEqual(logged_out, 204)
            await asyncio.sleep(0.03)
            room = await self.api(observer, "rooms/" + code)
            active = (await db.query(
                """SELECT count(*) FROM room_members rm JOIN rooms r ON r.id=rm.room
                   WHERE r.publicKey=? AND leftAt IS NULL""", (code,)))[0][0]
            self.assertEqual((room["occupied"], active), (0, 0), iteration)
            match = self.service.games.get(code)
            if match:
                user_id = next((p.uid for p in match.players.values() if p.nick == "Revoga"), None)
                self.assertIsNone(user_id)
            await self.api(user, "session")
            await self.api(user, "sessions", dict(nick="Revoga", password="password-test"))

        # Reconexão concorrente da mesma sessão: a conexão antiga é substituída.
        artist = await self.account("Artista")
        other = await self.account("Outro")
        await self.api(artist, "rooms/" + code + "/join", {})
        await self.api(other, "rooms/" + code + "/join", {})
        match = self.service.games[code]
        stamp = [100.0]
        match.clock = lambda: stamp[0]
        x = await self.connect(artist, code)
        old = await self.connect(other, code)
        for socket in (x, old):
            await socket.send_json(dict(v=1, type="ready", seq=1))
        await self.phase(x, "countdown")
        stamp[0] += 6
        drawing = await self.phase(x, "drawing")
        word = drawing["word"] or (await self.phase(old, "drawing"))["word"]
        await x.send_json(dict(v=1, type="begin", seq=2, round=drawing["round"],
                               color=2, width=4, points=[[15, 16]]))
        replacement = artist.ws_connect("/ws/v1")
        new_socket = await replacement
        self.addAsyncCleanup(new_socket.close)
        await new_socket.send_json(dict(type="sync", v=1, room=code, csrf=artist.headers["X-CSRF"]))
        self.assertEqual(await self.wait_close(x), 1008)
        board, states = "", []
        async with asyncio.timeout(4):
            while True:
                event = await new_socket.receive_json(timeout=3)
                if event.get("type") == "board":
                    board += event["part"]
                elif event.get("type") == "state":
                    states.append(event)
                elif event.get("type") == "ready":
                    break
        self.assertIn("[15,16]", board)
        restored = next(event for event in states if event["phase"] == "drawing")
        self.assertEqual(restored["word"], word)
        await new_socket.send_json(dict(v=1, type="points", seq=3, round=restored["round"],
                                        points=[[20, 21]]))
        self.assertEqual((await self.receive(old, "points"))["points"], [[20, 21]])
        await new_socket.close()
        third = await artist.ws_connect("/ws/v1")
        self.addAsyncCleanup(third.close)
        await third.send_json(dict(type="sync", v=1, room=code, csrf=artist.headers["X-CSRF"]))
        states = []
        async with asyncio.timeout(4):
            while True:
                event = await third.receive_json(timeout=3)
                if event.get("type") == "state":
                    states.append(event)
                if event.get("type") == "ready":
                    break
        state = next(event for event in states if event["phase"] == "drawing")
        self.assertEqual(state["word"], word)
        roster = self.service.games[code].players[(await self.api(artist, "me"))["id"]]
        self.assertIsNotNone(roster.ws)
        self.assertFalse(roster.ws.closed)

    async def test_write_failure_isolated_and_retry(self):
        owner = await self.account("Dona")
        guests = [await self.client() for _ in range(4)]
        pairs = []
        for index in range(2):
            code = (await self.api(owner, "rooms", self.room_config(name=f"Falha {index}")))["publicKey"]
            first, second = guests[2 * index], guests[2 * index + 1]
            await self.api(first, "rooms/" + code + "/join", dict(nick=f"Falha{2 * index:02d}"))
            await self.api(second, "rooms/" + code + "/join", dict(nick=f"Falha{2 * index + 1:02d}"))
            match = self.service.games[code]
            stamp = [100.0]
            match.clock = lambda value=stamp: value[0]
            x, y = await self.connect(first, code), await self.connect(second, code)
            for socket in (x, y):
                await socket.send_json(dict(v=1, type="ready", seq=1))
            await self.phase(x, "countdown")
            stamp[0] += 6
            states = [await self.phase(x, "drawing"), await self.phase(y, "drawing")]
            pairs.append(dict(code=code, match=match, stamp=stamp, x=x, y=y,
                              artist=x if states[0]["word"] else y,
                              guesser=y if states[0]["word"] else x,
                              word=states[0]["word"] or states[1]["word"],
                              rid=states[0]["round"]))

        original = self.service.db.write
        failed = [False]

        async def flaky(fn):
            if fn.__name__ == "commit" and not failed[0]:
                failed[0] = True
                raise sqlite3.OperationalError("falha simulada de gravação")
            return await original(fn)

        self.service.db.write = flaky
        try:
            await asyncio.gather(*(
                item["guesser"].send_json(dict(v=1, type="guess", seq=2, round=item["rid"],
                                               text=item["word"])) for item in pairs))
            phases = await asyncio.gather(*(
                self.until_phase(item["guesser"], {"saving", "interval"}) for item in pairs))
        finally:
            self.service.db.write = original
        self.assertEqual(sorted(event["phase"] for event in phases), ["interval", "saving"])
        saved = next(item for item, event in zip(pairs, phases) if event["phase"] == "interval")
        paused = next(item for item, event in zip(pairs, phases) if event["phase"] == "saving")
        paused_event = next(event for item, event in zip(pairs, phases) if item is paused)
        self.assertIsNone(paused_event["word"])
        self.assertEqual(await self.service.db.query("SELECT count(*) FROM scores"), [(2,)])
        paused["stamp"][0] += 6
        saved["stamp"][0] += 11
        await self.phase(paused["x"], "interval")
        await self.phase(saved["x"], "drawing")
        self.assertEqual(await self.service.db.query("SELECT count(*),sum(points) FROM scores"), [(4, 50)])
        self.assertFalse(await self.service.db.query("PRAGMA foreign_key_check"))


if __name__ == "__main__":
    unittest.main()
