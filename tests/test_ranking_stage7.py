"""Limites UTC, tema e métricas do ranking (P09) em banco temporário."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientSession, CookieJar
from aiohttp.test_utils import TestServer

from revival.app import create_app
from revival.config import Settings
from revival.services import SERVICES


try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin

class RankingStage7(unittest.IsolatedAsyncioTestCase):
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
        for _ in range(100):
            event = await socket.receive_json(timeout=3)
            if event.get("type") == kind:
                return event
        self.fail(kind)

    async def phase(self, socket, name):
        for _ in range(100):
            event = await self.receive(socket, "state")
            if event["phase"] == name:
                return event
        self.fail(name)

    async def test_utc_period_boundaries_category_and_void(self):
        first, second = await self.account("Ana"), await self.account("Beto")
        room = next(r for r in (await self.api(first, "rooms"))["rooms"] if r["kind"] == "standard")
        code = room["publicKey"]
        await self.api(first, "rooms/" + code + "/join", {})
        await self.api(second, "rooms/" + code + "/join", {})
        match = self.service.games[code]
        stamp = [100.0]
        match.clock = lambda: stamp[0]
        match.cfg["target"] = 50
        sockets = []
        for client in (first, second):
            socket = await client.ws_connect("/ws/v1")
            self.addAsyncCleanup(socket.close)
            await socket.send_json(dict(type="sync", v=1, room=code, csrf=client.headers["X-CSRF"]))
            await self.receive(socket, "ready")
            sockets.append(socket)
        for socket in sockets:
            await socket.send_json(dict(v=1, type="ready", seq=1))
        await self.phase(sockets[0], "countdown")
        stamp[0] += 6
        seq = [2, 2]
        for turn in range(4):
            if turn:
                stamp[0] += 11
            states = [await self.phase(sockets[0], "drawing"), await self.phase(sockets[1], "drawing")]
            artist = 0 if states[0]["word"] else 1
            guesser = 1 - artist
            seq[guesser] += 1
            await sockets[guesser].send_json(dict(
                v=1, type="guess", seq=seq[guesser], round=states[0]["round"],
                text=states[artist]["word"]))
            await self.phase(sockets[0], "interval")
            await self.phase(sockets[1], "interval")
        stamp[0] += 11
        await self.phase(sockets[0], "result")

        game_id = (await self.service.db.query("SELECT id FROM games"))[0][0]
        fixed = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed

        day = fixed.replace(hour=0, minute=0, second=0, microsecond=0)
        week = day - timedelta(days=day.weekday())
        month = day.replace(day=1)
        year = day.replace(month=1, day=1)

        async def set_ended(stamp_ms, state="finished"):
            await self.service.db.write(lambda db: db.execute(
                "UPDATE games SET endedAt=?,state=? WHERE id=?", (stamp_ms, state, game_id)).rowcount)

        async def ranking(**params):
            query = "&".join(f"{key}={value}" for key, value in params.items())
            return await self.api(first, "ranking?" + query)

        def ms(value):
            return int(value.timestamp() * 1000)

        with patch("revival.community.datetime", Clock):
            await set_ended(ms(day))
            for period in ("day", "week", "month", "year", "all"):
                data = await ranking(period=period)
                self.assertEqual((len(data["rows"]), data["winner"]), (2, "Ana"), period)
            self.assertEqual(sum(row["wins"] for row in (await ranking(period="day"))["rows"]), 1)

            await set_ended(ms(day) - 1)
            self.assertEqual((await ranking(period="day"))["rows"], [])
            self.assertIsNone((await ranking(period="day"))["winner"])
            for period in ("week", "month", "year", "all"):
                self.assertEqual(len((await ranking(period=period))["rows"]), 2, period)

            await set_ended(ms(week) - 1)
            for period in ("day", "week"):
                self.assertEqual((await ranking(period=period))["rows"], [], period)
            for period in ("month", "year", "all"):
                self.assertEqual(len((await ranking(period=period))["rows"]), 2, period)

            await set_ended(ms(month) - 1)
            for period in ("day", "week", "month"):
                self.assertEqual((await ranking(period=period))["rows"], [], period)
            for period in ("year", "all"):
                self.assertEqual(len((await ranking(period=period))["rows"]), 2, period)

            await set_ended(ms(year) - 1)
            for period in ("day", "week", "month", "year"):
                self.assertEqual((await ranking(period=period))["rows"], [], period)
            self.assertEqual(len((await ranking(period="all"))["rows"]), 2)

            await set_ended(ms(day))
            categories = (await self.api(first, "categories"))["categories"]
            geral = next(row["id"] for row in categories if row["name"].lower() == "geral")
            self.assertEqual(len((await ranking(period="all", category=0))["rows"]), 2)
            self.assertEqual(len((await ranking(period="all", category=room["categories"][0]))["rows"]), 2)
            if geral != room["categories"][0]:
                self.assertEqual((await ranking(period="all", category=geral))["rows"], [])
            by_wins = await ranking(period="all", metric="wins")
            self.assertEqual(by_wins["rows"][0]["nick"], "Ana")
            self.assertEqual(by_wins["rows"][0]["wins"], 1)

            await set_ended(ms(day), state="void")
            self.assertEqual((await ranking(period="all"))["rows"], [])
            self.assertIsNone((await ranking(period="all"))["winner"])


if __name__ == "__main__":
    unittest.main()
