"""Regras do motor sob relógio controlado (P05/P06). Dados temporários."""
import tempfile
import unittest
from pathlib import Path

from aiohttp import ClientSession, CookieJar
from aiohttp.test_utils import TestServer

from revival.app import create_app
from revival.config import Settings
from revival.services import SERVICES


try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin

class EngineRulesStage7(unittest.IsolatedAsyncioTestCase):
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

    async def api(self, client, path, data=None, method=None):
        response = await client.request(method or ("POST" if data is not None else "GET"),
                                        "/api/v1/" + path, json=data)
        value = await response.json() if response.status != 204 else {}
        self.assertEqual(response.status, 200, (path, value))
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

    async def receive(self, socket, kind):
        for _ in range(160):
            event = await socket.receive_json(timeout=4)
            if event.get("type") == kind:
                return event
        self.fail(kind)

    async def phase(self, socket, name):
        for _ in range(160):
            event = await self.receive(socket, "state")
            if event["phase"] == name:
                return event
        self.fail(name)

    async def start_match(self, clients, code, **overrides):
        for client in clients:
            await self.api(client, "rooms/" + code + "/join", {})
        match = self.service.games[code]
        stamp = [100.0]
        match.clock = lambda: stamp[0]
        match.cfg.update(overrides)
        sockets = []
        for client in clients:
            socket = await client.ws_connect("/ws/v1")
            self.addAsyncCleanup(socket.close)
            await socket.send_json(dict(type="sync", v=1, room=code, csrf=client.headers["X-CSRF"]))
            await self.receive(socket, "ready")
            await socket.send_json(dict(v=1, type="ready", seq=1))
            sockets.append(socket)
        ready = False
        for _ in range(100):
            event = await self.receive(sockets[-1], "state")
            if all(player["ready"] for player in event["players"]) and event["phase"] in ("waiting", "countdown"):
                ready = True
                break
        self.assertTrue(ready)
        await self.phase(sockets[0], "countdown")
        stamp[0] += 6
        return match, stamp, sockets

    async def test_score_curve_and_exact_deadline(self):
        first, second = await self.account("Ana"), await self.account("Beto")
        room = next(r for r in (await self.api(first, "rooms"))["rooms"] if r["kind"] == "standard")
        code = room["publicKey"]
        match, stamp, (x, y) = await self.start_match([first, second], code,
                                                      target=500, drawSec=30, intervalSec=5)
        states = [await self.phase(x, "drawing"), await self.phase(y, "drawing")]
        artist, guesser = (0, 1) if states[0]["word"] else (1, 0)
        word = states[artist]["word"]
        stamp[0] += 12
        await (y if guesser else x).send_json(dict(v=1, type="guess", seq=2,
                                                   round=states[0]["round"], text=word))
        await self.phase(x, "interval")
        await self.phase(y, "interval")
        self.assertEqual(await self.service.db.query("SELECT kind,points FROM scores ORDER BY points DESC"),
                         [("guess", 16), ("artist", 5)])
        stamp[0] += 5
        states = [await self.phase(x, "drawing"), await self.phase(y, "drawing")]
        word = states[0]["word"] or states[1]["word"]
        # No prazo exato o turno fecha por tempo antes de qualquer palpite.
        stamp[0] += 30
        await x.send_json(dict(v=1, type="guess", seq=2, round=states[0]["round"], text=word))
        await self.phase(x, "interval")
        await self.phase(y, "interval")
        rounds = await self.service.db.query(
            "SELECT state,reason FROM game_rounds ORDER BY id")
        self.assertEqual(rounds, [("closed", "all"), ("closed", "time")])
        self.assertEqual(await self.service.db.query("SELECT count(*) FROM scores"), [(2,)])

    async def test_five_cycles_without_hits_ends_without_winner(self):
        first, second = await self.account("Ana"), await self.account("Beto")
        room = next(r for r in (await self.api(first, "rooms"))["rooms"] if r["kind"] == "standard")
        code = room["publicKey"]
        match, stamp, (x, y) = await self.start_match([first, second], code,
                                                      target=500, drawSec=30, intervalSec=5)
        await self.phase(x, "drawing")
        await self.phase(y, "drawing")
        for turn in range(10):
            stamp[0] += 30
            await self.phase(x, "interval")
            await self.phase(y, "interval")
            stamp[0] += 5
            if turn < 9:
                await self.phase(x, "drawing")
                await self.phase(y, "drawing")
        result = await self.phase(x, "result")
        self.assertIsNone(result["winner"])
        self.assertIsNone(result["winnerName"])
        db = self.service.db
        self.assertEqual(await db.query("SELECT state,winner FROM games"), [("finished", None)])
        self.assertEqual(await db.query("SELECT count(*) FROM game_rounds"), [(10,)])
        self.assertEqual(await db.query("SELECT count(distinct answerKey) FROM game_rounds"), [(10,)])
        self.assertEqual(await db.query(
            "SELECT state,reason,count(*) FROM game_rounds GROUP BY state,reason"),
            [("closed", "time", 10)])
        self.assertEqual(await db.query(
            "SELECT cycle,count(*) FROM game_rounds GROUP BY cycle ORDER BY cycle"),
            [(1, 2), (2, 2), (3, 2), (4, 2), (5, 2)])
        self.assertEqual(await db.query(
            "SELECT count(*) FROM game_players WHERE abandonedAt IS NOT NULL"), [(0,)])
        self.assertEqual(await db.query("SELECT count(*) FROM scores"), [(0,)])
        ranking = await self.api(first, "ranking?period=all")
        self.assertIsNone(ranking["winner"])
        self.assertEqual(sum(row["wins"] for row in ranking["rows"]), 0)

    async def test_all_guess_and_artist_abandonment(self):
        clients = [await self.account(nick) for nick in ("Ana", "Beto", "Caio")]
        room = next(r for r in (await self.api(clients[0], "rooms"))["rooms"] if r["kind"] == "standard")
        code = room["publicKey"]
        match, stamp, sockets = await self.start_match(clients, code,
                                                       target=500, drawSec=30, intervalSec=5)
        states = [await self.phase(socket, "drawing") for socket in sockets]
        artist = next(i for i, state in enumerate(states) if state["word"])
        word = states[artist]["word"]
        guessers = [i for i in range(3) if i != artist]
        round_id = states[0]["round"]
        await sockets[guessers[0]].send_json(dict(v=1, type="guess", seq=2, round=round_id, text=word))
        self.assertTrue((await self.receive(sockets[guessers[0]], "answer"))["correct"])
        event = await self.phase(sockets[artist], "drawing")
        self.assertEqual(event["phase"], "drawing")
        first_id = states[guessers[0]]["you"]
        self.assertTrue(next(p for p in event["players"] if p["id"] == first_id)["guessed"])
        await sockets[guessers[1]].send_json(dict(v=1, type="guess", seq=2, round=round_id, text=word))
        for socket in sockets:
            await self.phase(socket, "interval")
        self.assertEqual(await self.service.db.query(
            "SELECT state,reason FROM game_rounds ORDER BY id"), [("closed", "all")])
        self.assertEqual(await self.service.db.query(
            "SELECT count(*),sum(points) FROM scores WHERE round=?", (round_id,)), [(4, 50)])

        stamp[0] += 5
        states = [await self.phase(socket, "drawing") for socket in sockets]
        second_artist = next(i for i, state in enumerate(states) if state["word"])
        second_guessers = [i for i in range(3) if i != second_artist]
        second_word = states[second_artist]["word"]
        await sockets[second_guessers[0]].send_json(dict(
            v=1, type="guess", seq=3, round=states[0]["round"], text=second_word))
        await self.phase(sockets[second_artist], "drawing")
        await sockets[second_artist].close()
        remaining = [socket for i, socket in enumerate(sockets) if i != second_artist]
        departed_id = states[second_artist]["you"]
        offline = False
        for _ in range(100):
            event = await self.receive(remaining[0], "state")
            if event["phase"] == "drawing" and not next(
                    p for p in event["players"] if p["id"] == departed_id)["online"]:
                offline = True
                break
        self.assertTrue(offline)
        stamp[0] += 31
        for socket in remaining:
            await self.phase(socket, "interval")
        self.assertEqual(await self.service.db.query(
            "SELECT reason FROM game_rounds ORDER BY id"), [("all",), ("departure",)])
        abandoned = await self.service.db.query(
            "SELECT count(*) FROM game_players WHERE abandonedAt IS NOT NULL")
        self.assertEqual(abandoned, [(1,)])
        self.assertEqual(await self.service.db.query("SELECT count(*),sum(points) FROM scores"), [(6, 75)])
        self.assertFalse(await self.service.db.query("PRAGMA foreign_key_check"))


if __name__ == "__main__":
    unittest.main()
