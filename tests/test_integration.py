"""Cenários de integração entre contas, salas, motor, WebSocket, SQLite e comunidade.

Todos os dados ficam em diretório temporário. O cenário D de reinício real do
processo é coberto por test_recovery.Recovery.
"""
import asyncio
import io
import tempfile
import unittest
from pathlib import Path

from aiohttp import ClientSession, CookieJar, WSMsgType
from aiohttp.test_utils import TestServer
from PIL import Image

from revival.app import create_app
from revival.config import Settings
from revival.services import SERVICES


try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin

class Integration(unittest.IsolatedAsyncioTestCase):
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
        kwargs = {"data": data} if isinstance(data, bytes) else {"json": data}
        response = await client.request(method or ("POST" if data is not None else "GET"),
                                        "/api/v1/" + path, **kwargs)
        value = await response.json() if response.status != 204 else {}
        self.assertEqual(response.status, status, (path, value))
        if "csrf" in value:
            client.headers["X-CSRF"] = value["csrf"]
        return value

    def token(self):
        return next((self.root / "mailbox").glob("*.txt")).read_text(encoding="utf8").strip().split("=")[-1]

    async def account(self, nick, name=None):
        client = await self.client()
        address = nick.lower() + "@example.org"
        fields = dict(nick=nick, email=address, confirmEmail=address, name=name or nick,
                      password="password-test", confirmPassword="password-test", accepted=True)
        await self.api(client, "users", fields)
        await self.api(client, "sessions", dict(nick=nick, password="password-test"))
        return client

    async def connect(self, client, code):
        ws = await client.ws_connect("/ws/v1")
        self.addAsyncCleanup(ws.close)
        await ws.send_json(dict(type="sync", v=1, room=code, csrf=client.headers["X-CSRF"]))
        await self.receive(ws, "ready")
        return ws

    async def receive(self, ws, kind):
        for _ in range(80):
            message = await ws.receive_json(timeout=3)
            if message.get("type") == kind:
                return message
        self.fail(kind)

    async def phase(self, ws, name):
        for _ in range(80):
            event = await self.receive(ws, "state")
            if event["phase"] == name:
                return event
        self.fail(name)

    async def wait_close(self, ws):
        async with asyncio.timeout(3):
            while True:
                message = await ws.receive()
                if message.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING):
                    return message.data

    @staticmethod
    def room_config(**overrides):
        config = dict(name="Sala Integrada", visibility="public", categories=[1], target=50,
                      drawSec=30, intervalSec=5, difficulty=0, capacity=2, toolkit="full")
        config.update(overrides)
        return config

    async def finish_match(self, x, y, stamp, rounds=4):
        sockets, seq = [x, y], [2, 2]
        for turn in range(rounds):
            if turn:
                stamp[0] += 11
            states = [await self.phase(x, "drawing"), await self.phase(y, "drawing")]
            artist_index = 0 if states[0]["word"] else 1
            self.assertTrue(states[artist_index]["word"])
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

    async def test_scenario_a_new_player_room_match_and_history(self):
        a = await self.client()
        fields = dict(nick="Ana", email="ana@example.org", confirmEmail="ana@example.org", name="Ana",
                      password="password-test", confirmPassword="password-test", accepted=True)
        await self.api(a, "users", fields)
        await self.api(a, "sessions", dict(nick="ana", password="password-test"))
        me = await self.api(a, "me")
        self.assertEqual((me["nick"], me["role"], me["status"]), ("Ana", "user", "active"))
        cfg = self.room_config(name="Sala da Ana")
        code = (await self.api(a, "rooms", cfg))["publicKey"]
        self.assertIn(code, [r["publicKey"] for r in (await self.api(a, "rooms?q=sala"))["rooms"]])
        self.assertTrue((await self.api(a, "rooms/" + code))["editable"])
        await self.api(a, "rooms/" + code + "/join", {})

        b = await self.account("Beto")
        await self.api(b, "rooms/" + code + "/join", {})
        match = self.service.games[code]
        stamp = [100.0]
        match.clock = lambda: stamp[0]
        x, y = await self.connect(a, code), await self.connect(b, code)
        for ws in (x, y):
            await ws.send_json(dict(v=1, type="ready", seq=1))
        await self.phase(x, "countdown")
        stamp[0] += 6
        result = await self.finish_match(x, y, stamp)
        self.assertEqual(result["winnerName"], "Ana")  # empate 50x50: ordem inicial

        self.assertEqual(await self.service.db.query("SELECT state FROM games"), [("finished",)])
        self.assertEqual(await self.service.db.query("SELECT sum(points),count(*) FROM scores"), [(100, 8)])
        # Sala criada entra no histórico do participante, mas não gera créditos globais.
        self.assertEqual((await self.api(a, "ranking?period=all"))["rows"], [])
        profile = await self.api(a, "users/Ana")
        self.assertEqual((profile["games"], len(profile["history"])), (0, 1))
        self.assertFalse(profile["history"][0]["ranked"])
        await self.api(a, "rooms/" + code + "/leave", {})
        await self.api(b, "rooms/" + code + "/leave", {})
        self.assertEqual((await self.api(a, "rooms/" + code))["occupied"], 0)

        # Agora uma sala padrão elegível: resultado entra no perfil e no ranking global.
        standard = next(r for r in (await self.api(a, "rooms"))["rooms"]
                        if r["kind"] == "standard" and r["difficulty"] == 0)
        code = standard["publicKey"]
        await self.api(a, "rooms/" + code + "/join", {})
        await self.api(b, "rooms/" + code + "/join", {})
        match = self.service.games[code]
        match.cfg["target"] = 50
        stamp = [100.0]
        match.clock = lambda: stamp[0]
        x, y = await self.connect(a, code), await self.connect(b, code)
        for ws in (x, y):
            await ws.send_json(dict(v=1, type="ready", seq=1))
        await self.phase(x, "countdown")
        stamp[0] += 6
        result = await self.finish_match(x, y, stamp)
        self.assertEqual(result["winnerName"], "Ana")
        ranking = await self.api(a, "ranking?period=all")
        self.assertEqual(sum(row["wins"] for row in ranking["rows"]), 1)
        self.assertEqual({row["nick"] for row in ranking["rows"]}, {"Ana", "Beto"})
        profile = await self.api(a, "users/Ana")
        self.assertEqual((profile["games"], len(profile["history"])), (1, 2))
        self.assertEqual((profile["points"], len([row for row in profile["history"] if row["ranked"]])), (50, 1))
        await self.api(a, "rooms/" + code + "/leave", {})
        await self.api(b, "rooms/" + code + "/leave", {})
        await self.api(a, "session", {}, "DELETE", 204)
        await self.api(a, "me", status=401)

    async def test_scenario_b_community_profile_post_search_report_moderation(self):
        a = await self.account("Autora")
        await self.api(a, "me", dict(name="Nome Privado", current="password-test"), "PATCH")
        self.assertEqual((await self.api(a, "users/Autora"))["name"], "Nome Privado")
        image = io.BytesIO()
        Image.new("RGB", (300, 200), "red").save(image, "JPEG")
        await self.api(a, "me/avatar", image.getvalue())
        guest = await self.client()
        photo = await guest.get("/api/v1/users/Autora/avatar")
        self.assertEqual(photo.status, 200)
        self.assertLessEqual(max(Image.open(io.BytesIO(await photo.read())).size), 256)
        public = await self.api(guest, "users/Autora")
        self.assertNotIn("name", public)
        self.assertTrue(public["avatar"])

        ops = [[1, 4, [[0, 0]]], [2, 8, [[10, 10], [20, 20]]]]
        drawing = await self.api(a, "drawings", dict(operations=ops))
        post = await self.api(a, "posts", dict(drawing=drawing["id"], title="Pão de Açúcar"))
        self.assertEqual((await self.api(guest, "posts?q=pao%20de%20acucar"))["rows"][0]["title"], "Pão de Açúcar")
        self.assertEqual((await self.api(guest, "search?q=aut"))["rows"][0]["nick"], "Autora")
        self.assertEqual((await self.api(guest, "drawings/" + str(drawing["id"])))["operations"], ops)
        await self.api(guest, "drawings", dict(operations=ops), status=403)
        b = await self.account("Beto")
        await self.api(b, "posts", dict(drawing=drawing["id"], title="Outro"), status=403)
        report = await self.api(b, "cases", dict(kind="report", target="post", id=post["id"], body="Conteúdo impróprio"))
        await self.api(b, "cases", dict(kind="report", target="targetUser", id=999999, body="Inexistente"), status=404)
        contact = await self.api(guest, "cases", dict(kind="contact", name="Visitante",
                                                      email="visitante@example.org", body="Dúvida sobre o mural"))
        await self.api(b, "cases", status=403)
        await self.service.db.write(lambda db: db.execute(
            "UPDATE users SET role='moderator' WHERE name='Beto'").rowcount)
        queue = (await self.api(b, "cases"))["rows"]
        self.assertEqual(len(queue), 2)
        case = next(row for row in queue if row["kind"] == "report")
        self.assertEqual(case["title"], "Pão de Açúcar")
        await self.api(b, "cases/" + str(case["id"]) + "/resolve", dict(action="hide", reason="Revisão"))
        self.assertEqual((await self.api(guest, "posts?q=pao%20de%20acucar"))["rows"], [])
        await self.api(guest, "drawings/" + str(drawing["id"]), status=404)
        self.assertEqual((await self.api(a, "drawings/" + str(drawing["id"])))["operations"], ops)
        contact_case = next(row for row in queue if row["kind"] == "contact")
        await self.api(b, "cases/" + str(contact_case["id"]) + "/resolve", dict(action="resolve", reason="Respondido"))

        other = await self.api(a, "drawings", dict(operations=[[0, 4, [[1, 1]]]]))
        published = await self.api(a, "posts", dict(drawing=other["id"], title="Segundo desenho"))
        await self.api(guest, "posts/" + str(published["id"]), {}, "DELETE", 403)
        await self.api(a, "posts/" + str(published["id"]), {}, "DELETE")
        self.assertEqual((await self.api(guest, "posts?kind=free"))["rows"], [])
        republished = await self.api(a, "posts", dict(drawing=other["id"], title="Segundo de novo"))
        self.assertEqual(republished["id"], published["id"])
        self.assertEqual((await self.api(guest, "posts?kind=free"))["rows"][0]["title"], "Segundo de novo")
        self.assertEqual(await self.service.db.query("SELECT action FROM case_actions ORDER BY id"),
                         [("hide",), ("resolve",)])
        self.assertFalse(await self.service.db.query("PRAGMA foreign_key_check"))

    async def test_scenario_c_private_room_settings_kick_and_empty_room(self):
        owner, player, third = [await self.account(name) for name in ("Dona", "Jogador", "Terceiro")]
        cfg = self.room_config(name="Sala Fechada", visibility="private", password="segredo1",
                               categories=[2], toolkit="basic", capacity=2)
        code = (await self.api(owner, "rooms", cfg))["publicKey"]
        self.assertNotIn(code, str(await self.api(third, "rooms")))
        detail = await self.api(third, "rooms/" + code)
        self.assertEqual((detail["toolkit"], detail["joined"]), ("basic", False))
        self.assertNotIn("passwordHash", detail)
        await self.api(third, "rooms/" + code + "/join", dict(password="errada"), status=403)
        await self.api(owner, "rooms/" + code + "/join", dict(password="segredo1"))
        await self.api(player, "rooms/" + code + "/join", dict(password="segredo1"))
        await self.api(third, "rooms/" + code + "/join", dict(password="segredo1"), status=409)

        match = self.service.games[code]
        stamp = [100.0]
        match.clock = lambda: stamp[0]
        x, y = await self.connect(owner, code), await self.connect(player, code)
        for ws in (x, y):
            await ws.send_json(dict(v=1, type="ready", seq=1))
        await self.phase(x, "countdown")
        stamp[0] += 6
        states = [await self.phase(x, "drawing"), await self.phase(y, "drawing")]
        artist, guesser = (x, y) if states[0]["word"] else (y, x)
        self.assertIsNone(states[1 if artist is x else 0]["word"])
        word, rid = states[0]["word"], states[0]["round"]
        await artist.send_json(dict(v=1, type="undo", seq=2, round=rid))
        self.assertEqual((await self.receive(artist, "error"))["type"], "error")
        await artist.send_json(dict(v=1, type="begin", seq=3, round=rid, color=2, width=4, points=[[10, 10]]))
        self.assertEqual((await self.receive(guesser, "begin"))["points"], [[10, 10]])
        await guesser.send_json(dict(v=1, type="guess", seq=2, round=rid, text=word))
        await self.phase(x, "interval")
        await self.phase(y, "interval")

        player_id = (await self.api(player, "me"))["id"]
        await self.api(owner, "rooms/" + code + "/kick", dict(id=player_id, reason="Comportamento"))
        self.assertEqual(await self.wait_close(y), 1000)
        self.assertEqual((await self.api(owner, "rooms/" + code))["occupied"], 1)
        self.assertEqual(await self.service.db.query("SELECT state FROM games"), [("interrupted",)])
        await self.api(player, "rooms/" + code + "/join", dict(password="segredo1"), status=403)
        await self.service.db.write(lambda db: db.execute(
            "UPDATE room_blocks SET createdAt=1, until=2 WHERE principal=?", (player_id,)).rowcount)
        await self.api(player, "rooms/" + code + "/join", dict(password="segredo1"))
        self.assertEqual((await self.api(owner, "rooms/" + code))["occupied"], 2)
        await self.api(owner, "rooms/" + code + "/leave", {})
        await self.api(player, "rooms/" + code + "/leave", {})
        self.assertEqual((await self.api(owner, "rooms/" + code))["occupied"], 0)
        await self.api(third, "rooms/" + code + "/join", dict(password="segredo1"))
        self.assertEqual((await self.api(third, "rooms/" + code))["occupied"], 1)
        await self.api(third, "rooms/" + code + "/leave", {})
        self.assertEqual((await self.api(third, "ranking?period=all"))["rows"], [])

    async def test_scenario_e_security_invalid_commands_and_access(self):
        a, b = await self.account("Alice"), await self.account("Bruno")
        raw = await a.ws_connect("/ws/v1")
        self.addAsyncCleanup(raw.close)
        await raw.send_json(dict(v=1, type="sync"))
        self.assertEqual(await self.wait_close(raw), 1008)
        guest = await self.client()
        await self.api(guest, "rooms", self.room_config(), status=403)

        room = next(r for r in (await self.api(a, "rooms"))["rooms"] if r["kind"] == "standard")
        code = room["publicKey"]
        await self.api(a, "rooms/" + code + "/join", {})
        await self.api(b, "rooms/" + code + "/join", {})
        match = self.service.games[code]
        stamp = [100.0]
        match.clock = lambda: stamp[0]
        match.cfg["target"] = 50
        x, y = await self.connect(a, code), await self.connect(b, code)
        for ws in (x, y):
            await ws.send_json(dict(v=1, type="ready", seq=1))
        await self.phase(x, "countdown")
        stamp[0] += 6
        states = [await self.phase(x, "drawing"), await self.phase(y, "drawing")]
        artist, guesser = (x, y) if states[0]["word"] else (y, x)
        artist_client, guesser_client = (a, b) if artist is x else (b, a)
        word, rid = states[0]["word"], states[0]["round"]
        await guesser.send_json(dict(v=1, type="guess", seq=2, round=rid, text="errada", score=9999))
        await self.receive(guesser, "error")
        await guesser.send_json(dict(v=1, type="begin", seq=3, round=rid, color=1, width=4, points=[[1, 1]]))
        await self.receive(guesser, "error")
        await artist.send_json(dict(v=1, type="begin", seq=2, round=rid, color=99, width=4, points=[[1, 1]]))
        await self.receive(artist, "error")
        await guesser.send_json(dict(v=1, type="guess", seq=4, round=rid + 1, text=word))
        await self.receive(guesser, "error")
        await guesser.send_json(dict(v=1, type="guess", seq=5, round=rid, text=word))
        await self.phase(x, "interval")
        await self.phase(y, "interval")
        self.assertTrue((await self.receive(guesser, "answer"))["correct"])
        guesser_id = (await self.api(guesser_client, "me"))["id"]
        self.assertEqual(match.players[guesser_id].score, 20)

        outsider = await self.account("Carol")
        await self.api(outsider, "cases", dict(kind="report", target="message", id=1, body="Sem vínculo"), status=404)
        await self.api(guest, "cases", dict(kind="report", target="targetUser", id=1, body="Visitante"), status=403)
        await self.api(outsider, "rooms/" + code + "/leave", {}, status=403)
        await self.api(outsider, "rooms/" + code + "/kick", dict(id=guesser_id, reason="Sem permissão"), status=403)
        await self.api(outsider, "cases", status=403)

        await self.api(artist_client, "session", {}, "DELETE", 204)
        self.assertEqual(await self.wait_close(artist), 1008)
        self.assertEqual((await self.api(guesser_client, "rooms/" + code))["occupied"], 1)
        joined = await self.api(outsider, "rooms/" + code + "/join", {})
        self.assertEqual(joined["publicKey"], code)
        self.assertFalse(await self.service.db.query("PRAGMA foreign_key_check"))
