"""Testes de segurança da Etapa 7. Somente bancos e caixas temporários."""
import asyncio
import base64
import io
import json
import tempfile
import unittest
from pathlib import Path

from aiohttp import ClientSession, CookieJar, WSMsgType
from aiohttp.test_utils import TestServer
from PIL import Image, PngImagePlugin

from revival.app import create_app
from revival.auth import HOUR
from revival.config import Settings
from revival.services import SERVICES
from revival.util import now


try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin

class SecurityStage7(unittest.IsolatedAsyncioTestCase):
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
        kwargs = {"data": io.BytesIO(data)} if isinstance(data, bytes) else {"json": data}
        response = await client.request(method or ("POST" if data is not None else "GET"),
                                        "/api/v1/" + path, **kwargs)
        value = await response.json() if response.status != 204 else {}
        self.assertEqual(response.status, status, (path, value))
        if "csrf" in value:
            client.headers["X-CSRF"] = value["csrf"]
        return value

    def token(self):
        return next((self.root / "mailbox").glob("*.txt")).read_text(encoding="utf8").strip().split("=")[-1]

    def cookie(self, client, name):
        return client.cookie_jar.filter_cookies(self.server.make_url("/"))[name].value

    async def account(self, nick, name=None):
        client = await self.client()
        address = nick.lower() + "@example.org"
        fields = dict(nick=nick, email=address, confirmEmail=address, name=name or nick,
                      password="password-test", confirmPassword="password-test", accepted=True)
        await self.api(client, "users", fields)
        await self.api(client, "sessions", dict(nick=nick, password="password-test"))
        return client

    async def ws(self, client, code):
        socket = await client.ws_connect("/ws/v1")
        self.addAsyncCleanup(socket.close)
        await socket.send_json(dict(type="sync", v=1, room=code, csrf=client.headers["X-CSRF"]))
        return socket

    async def receive(self, socket, kind):
        for _ in range(80):
            event = await socket.receive_json(timeout=3)
            if event.get("type") == kind:
                return event
        self.fail(kind)

    async def phase(self, socket, name):
        for _ in range(80):
            event = await self.receive(socket, "state")
            if event["phase"] == name:
                return event
        self.fail(name)

    @staticmethod
    def room_config(**overrides):
        config = dict(name="Sala Segura", visibility="public", categories=[1], target=50,
                      drawSec=30, intervalSec=5, difficulty=0, capacity=2, toolkit="full")
        config.update(overrides)
        return config

    async def test_csrf_origin_and_session_rotation(self):
        a = await self.client()
        origin, csrf = self.settings.origin, a.headers["X-CSRF"]
        for method, path, data in (
            ("POST", "drawings", {"operations": [[0, 4, [[1, 1]]]]}),
            ("PATCH", "me", {"name": "X", "current": "x"}),
            ("POST", "rooms", self.room_config()),
            ("POST", "cases", {"kind": "contact", "name": "A", "email": "a@b.co", "body": "Oi"}),
        ):
            response = await a.request(method, "/api/v1/" + path, json=data,
                                       headers={"Origin": origin, "X-CSRF": "invalido"})
            self.assertEqual(response.status, 401, path)
        response = await a.request("POST", "/api/v1/cases",
                                   json={"kind": "contact", "name": "A", "email": "a@b.co", "body": "Oi"},
                                   headers={"Origin": "https://evil.example", "X-CSRF": csrf})
        self.assertEqual(response.status, 403)
        response = await a.request("POST", "/api/v1/cases",
                                   json={"kind": "contact", "name": "A", "email": "a@b.co", "body": "Oi"},
                                   headers={"Origin": "", "X-CSRF": csrf})
        self.assertEqual(response.status, 403)
        response = await a.get("/api/v1/me", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(response.status, 403)
        response = await a.delete("/api/v1/session", headers={"Origin": origin, "X-CSRF": ""})
        self.assertEqual(response.status, 403)

        fields = dict(nick="Rotacao", email="rot@example.org", confirmEmail="rot@example.org",
                      name="Rotacao", password="password-test", confirmPassword="password-test", accepted=True)
        await self.api(a, "users", fields)
        old_sid, old_csrf = self.cookie(a, "sid"), a.headers["X-CSRF"]
        await self.api(a, "sessions", dict(nick="Rotacao", password="password-test"))
        self.assertNotEqual(self.cookie(a, "sid"), old_sid)
        self.assertNotEqual(a.headers["X-CSRF"], old_csrf)
        async with ClientSession(base_url=self.server.make_url("/")) as raw:
            response = await raw.get("/api/v1/me", headers={"Cookie": "sid=" + old_sid,
                                                            "Origin": origin})
            self.assertEqual(response.status, 401)
        self.assertEqual((await self.api(a, "me"))["nick"], "Rotacao")

    async def test_sql_injection_and_stored_markup_are_data(self):
        a = await self.account("Alice")
        payload_name = "<script>alert(1)</script>"
        await self.api(a, "me", dict(name=payload_name, current="password-test"), "PATCH")
        self.assertEqual((await self.api(a, "users/Alice"))["name"], payload_name)
        drawing = await self.api(a, "drawings", dict(operations=[[0, 4, [[1, 1]]]]))
        title = '"><img src=x onerror="window.__xss=1">'
        await self.api(a, "posts", dict(drawing=drawing["id"], title=title))
        rows = (await self.api(a, "posts?q=onerror"))["rows"]
        self.assertEqual(rows[0]["title"], title)
        for query in ("%27%20OR%201%3D1%20--", "%22%20OR%201%3D1%20--", "%27%3B%20DROP%20TABLE%20users%3B--"):
            self.assertEqual((await self.api(a, "posts?q=" + query))["rows"], [])
            self.assertEqual((await self.api(a, "search?q=" + query))["rows"], [])
            self.assertEqual((await self.api(a, "ranking?q=" + query))["rows"], [])
        await self.api(a, "availability?nick=%27%20OR%201%3D1--", status=400)
        await self.api(a, "sessions", dict(nick="' OR 1=1 --", password="x"), status=400)
        await self.api(a, "users/%27%20OR%201%3D1--", status=400)
        await self.api(a, "drawings/%27%20OR%201%3D1--", status=400)
        self.assertEqual(await self.service.db.query("""SELECT count(*) FROM users u JOIN principals p ON p.id=u.id
            WHERE u.role='user' AND p.nickKey!='sistema'"""), [(1,)])
        response = await a.get("/?q=%3Cscript%3Ealert(1)%3C/script%3E")
        self.assertEqual(response.status, 200)
        self.assertNotIn("<script>alert(1)</script>", await response.text())

    async def test_avatar_upload_hardening(self):
        a = await self.account("Autora")
        b = await self.client()
        for payload in (b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", b"<html></html>", b"\x89PNG\r\n\x1a\nbroken",
                        b"x" * 2097153):
            await self.api(a, "me/avatar", payload, status=400)
        png = io.BytesIO()
        info = PngImagePlugin.PngInfo()
        info.add_text("secret", "nao-vazar")
        Image.new("RGBA", (64, 64), (255, 0, 0, 255)).save(png, "PNG", pnginfo=info)
        self.assertIn(b"secret", png.getvalue())
        await self.api(a, "me/avatar", png.getvalue())
        photo = await b.get("/api/v1/users/Autora/avatar")
        self.assertEqual(photo.status, 200)
        raw = await photo.read()
        self.assertTrue(raw.startswith(b"\x89PNG"))
        self.assertNotIn(b"secret", raw)
        self.assertNotIn(b"nao-vazar", raw)

        frames = [Image.new("RGB", (20, 20), "red"), Image.new("RGB", (20, 20), "blue")]
        gif = io.BytesIO()
        frames[0].save(gif, "GIF", save_all=True, append_images=frames[1:])
        self.service.limits.clear()
        await self.api(a, "me/avatar", gif.getvalue())
        converted = Image.open(io.BytesIO(await (await b.get("/api/v1/users/Autora/avatar")).read()))
        self.assertEqual(converted.format, "PNG")
        self.assertEqual((converted.size, converted.getpixel((0, 0))[:3]), ((20, 20), (255, 0, 0)))

        self.service.limits.clear()
        big = io.BytesIO()
        Image.new("RGB", (2001, 2001), "white").save(big, "PNG")
        await self.api(a, "me/avatar", big.getvalue(), status=400)

        created = await self.client()
        address = "ativa@example.org"
        small = io.BytesIO()
        Image.new("RGB", (8, 8), "green").save(small, "PNG")
        await self.api(created, "users", dict(nick="Ativa", email=address, confirmEmail=address,
                                              name="Ativa", password="password-test",
                                              confirmPassword="password-test", accepted=True,
                                              avatar=base64.b64encode(small.getvalue()).decode()))
        self.assertEqual((await b.get("/api/v1/users/Ativa/avatar")).status, 200)
        await self.service.db.write(lambda db: db.execute(
            "UPDATE users SET status='disabled' WHERE name='Ativa'").rowcount)
        await self.api(b, "users/Ativa/avatar", status=404)

    async def test_access_control_sessions_and_moderation(self):
        a, b, mod = [await self.account(name) for name in ("Alice", "Bruno", "Modera")]
        await self.service.db.write(lambda db: db.execute(
            "UPDATE users SET role='moderator' WHERE name='Modera'").rowcount)
        drawing = await self.api(a, "drawings", dict(operations=[[0, 4, [[1, 1]]]]))
        await self.api(b, "drawings/" + str(drawing["id"]), status=404)
        self.assertEqual((await self.api(mod, "drawings/" + str(drawing["id"])))["operations"], [[0, 4, [[1, 1]]]])
        post = await self.api(a, "posts", dict(drawing=drawing["id"], title="Obra"))
        await self.api(b, "posts", dict(drawing=drawing["id"], title="Obra"), status=403)
        await self.api(b, "posts/" + str(post["id"]), {}, "DELETE", 403)
        await self.api(b, "me", dict(name="Hack", current="password-test"), "PATCH")  # muda só a própria conta
        await self.api(b, "me", dict(name="Hack", current="errada"), "PATCH", status=403)
        await self.api(b, "cases", status=403)
        report = await self.api(b, "cases", dict(kind="report", target="post", id=post["id"], body="Denúncia"))
        case_id = next(row["id"] for row in (await self.api(mod, "cases"))["rows"])
        await self.api(b, "cases/" + str(case_id) + "/resolve", dict(action="hide", reason="x"), status=403)

        # Duas sessões da mesma conta continuam válidas; trocar a senha revoga todas.
        second = await self.client()
        await self.api(second, "sessions", dict(nick="Alice", password="password-test"))
        self.assertEqual((await self.api(a, "me"))["nick"], "Alice")
        self.assertEqual((await self.api(second, "me"))["nick"], "Alice")
        await self.api(a, "me", dict(name="Alice", current="password-test", password="nova-senha-123",
                                     confirmPassword="nova-senha-123"), "PATCH")
        await self.api(a, "me", status=401)
        await self.api(second, "me", status=401)
        fresh = await self.client()
        await self.api(fresh, "sessions", dict(nick="Alice", password="password-test"), status=401)
        await self.api(fresh, "sessions", dict(nick="Alice", password="nova-senha-123"))

        # Sala privada e moderação.
        cfg = self.room_config(name="Privada Segura", visibility="private", password="segredo1")
        code = (await self.api(fresh, "rooms", cfg))["publicKey"]
        await self.api(fresh, "rooms/" + code + "/join", dict(password="segredo1"))
        self.assertIn(code, str(await self.api(mod, "rooms")))
        await self.api(mod, "rooms/" + code + "/join", dict(password="errada"), status=403)
        await self.api(b, "rooms/" + code + "/join", dict(password="errada"), status=403)
        await self.api(b, "rooms/" + code, dict(cfg, revision=1), "PATCH", status=403)
        await self.api(b, "rooms/" + code + "/kick", dict(id=1, reason="x"), status=403)
        await self.api(b, "rooms/" + code, {}, "DELETE", status=403)

        # Moderador não desativa a si mesmo nem outro moderador; caso permanece aberto.
        mod_id = (await self.api(mod, "me"))["id"]
        await self.api(b, "cases", dict(kind="report", target="targetUser", id=mod_id, body="Abuso"))
        rows = (await self.api(mod, "cases"))["rows"]
        target_case = next(row for row in rows if row["targetUser"] == mod_id)
        await self.api(mod, "cases/" + str(target_case["id"]) + "/resolve",
                       dict(action="disable", reason="Teste"), status=400)
        open_ids = {row["id"] for row in (await self.api(mod, "cases"))["rows"]}
        self.assertIn(target_case["id"], open_ids)
        await self.api(mod, "cases/" + str(target_case["id"]) + "/resolve",
                       dict(action="reject", reason="Sem fundamento"))

    async def test_moderation_actions_suggest_and_dispute(self):
        a, b, mod = [await self.account(name) for name in ("Alice", "Bruno", "Modera")]
        await self.service.db.write(lambda db: db.execute(
            "UPDATE users SET role='moderator' WHERE name='Modera'").rowcount)
        await self.api(b, "cases", dict(kind="suggest", category=1, body="Nova palavra", term="Palavra Nova"))
        await self.api(a, "cases", dict(kind="dispute", category=1, body="Revisar", term="alto"))
        rows = (await self.api(mod, "cases"))["rows"]
        suggest = next(row for row in rows if row["kind"] == "suggest")
        dispute = next(row for row in rows if row["kind"] == "dispute")
        await self.api(mod, "cases/" + str(suggest["id"]) + "/resolve",
                       dict(action="addWord", reason="Aprovada"))
        word = await self.service.db.query(
            "SELECT active,difficulty FROM words WHERE category=1 AND answerKey='palavra nova'")
        self.assertEqual(word, [(1, 1)])
        await self.api(mod, "cases/" + str(dispute["id"]) + "/resolve",
                       dict(action="disableWord", reason="Retirada"))
        word = await self.service.db.query(
            "SELECT active FROM words WHERE category=1 AND answerKey='alto'")
        self.assertEqual(word, [(0,)])
        actions = await self.service.db.query("SELECT action FROM case_actions ORDER BY id")
        self.assertEqual(actions, [("addWord",), ("disableWord",)])

    async def test_secret_word_tokens_and_logs_not_leaked(self):
        a, b = await self.account("Alice"), await self.account("Bruno")
        room = next(r for r in (await self.api(a, "rooms"))["rooms"] if r["kind"] == "standard")
        code = room["publicKey"]
        await self.api(a, "rooms/" + code + "/join", {})
        await self.api(b, "rooms/" + code + "/join", {})
        match = self.service.games[code]
        stamp = [100.0]
        match.clock = lambda: stamp[0]
        match.cfg["target"] = 50
        x, y = await self.ws(a, code), await self.ws(b, code)
        for socket in (x, y):
            await self.receive(socket, "ready")
            await socket.send_json(dict(v=1, type="ready", seq=1))
        await self.phase(x, "countdown")
        stamp[0] += 6
        states = [await self.phase(x, "drawing"), await self.phase(y, "drawing")]
        artist, guesser = (x, y) if states[0]["word"] else (y, x)
        artist_client, guesser_client = (a, b) if artist is x else (b, a)
        word = states[0]["word"] or states[1]["word"]
        self.assertIsNone(states[1 if artist is x else 0]["word"])
        self.assertNotIn(word, str(await self.api(guesser_client, "rooms/" + code)))
        await artist.send_json(dict(v=1, type="begin", seq=2, round=states[0]["round"],
                                    color=2, width=4, points=[[11, 12]]))
        self.assertNotIn(word, json.dumps(await self.receive(guesser, "begin")))
        await guesser.send_json(dict(v=1, type="guess", seq=2, round=states[0]["round"], text="errada"))
        answer = await self.receive(guesser, "answer")
        self.assertFalse(answer["correct"])
        self.assertNotIn(word, json.dumps(answer))
        await guesser.send_json(dict(v=1, type="guess", seq=3, round=states[0]["round"], text=word))
        interval = await self.phase(guesser, "interval")
        await self.phase(artist, "interval")
        self.assertEqual(interval["word"], word)
        rows = await self.service.db.query("SELECT id FROM drawings")
        self.assertEqual(len(rows), 1)
        await self.api(artist_client, "drawings/" + str(rows[0][0]), status=200)
        await self.api(guesser_client, "drawings/" + str(rows[0][0]), status=404)

        logged = await self.client()
        with self.assertLogs("revival", level="INFO") as captured:
            await self.api(logged, "sessions", dict(nick="Alice", password="password-test"))
            logs = "\n".join(captured.output)
        self.assertNotIn("password-test", logs)
        self.assertNotIn(word, logs)
        self.assertNotIn(self.cookie(a, "sid"), logs)
        self.assertNotIn("alice@example.org", logs)

    async def test_session_inactivity_expiry(self):
        base = now()
        clock = [base]
        self.service.sessions.clock = lambda: clock[0]
        guest = await self.client()
        self.assertEqual((await self.api(guest, "me"))["kind"], "anon")
        clock[0] = base + 2 * HOUR - 1
        self.assertEqual((await self.api(guest, "me"))["kind"], "anon")
        clock[0] = base + 2 * HOUR
        await self.api(guest, "me", status=401)

        clock[0] = base
        user = await self.client()
        address = "expira@example.org"
        fields = dict(nick="Expira", email=address, confirmEmail=address, name="Expira",
                      password="password-test", confirmPassword="password-test", accepted=True)
        await self.api(user, "users", fields)
        await self.api(user, "sessions", dict(nick="Expira", password="password-test"))
        clock[0] = base + 23 * HOUR
        await self.api(user, "cases", dict(kind="contact", name="Expira", email=address, body="Atividade"))
        clock[0] = base + 46 * HOUR
        self.assertEqual((await self.api(user, "me"))["nick"], "Expira")
        clock[0] = base + 70 * HOUR
        await self.api(user, "me", status=401)

    async def test_moderation_disable_account_and_hide_message(self):
        a, b, mod = [await self.account(name) for name in ("Alice", "Bruno", "Modera")]
        await self.service.db.write(lambda db: db.execute(
            "UPDATE users SET role='moderator' WHERE name='Modera'").rowcount)
        b_id = (await self.api(b, "me"))["id"]
        room = next(r for r in (await self.api(a, "rooms"))["rooms"] if r["kind"] == "standard")
        code = room["publicKey"]
        await self.api(a, "rooms/" + code + "/join", {})
        await self.api(b, "rooms/" + code + "/join", {})
        x, y = await self.ws(a, code), await self.ws(b, code)
        await self.receive(x, "ready")
        await self.receive(y, "ready")
        await y.send_json(dict(v=1, type="chat", seq=2, text="mensagem visível"))
        message = await self.receive(x, "chat")
        await self.api(a, "cases", dict(kind="report", target="message", id=message["id"], body="Ofensa"))
        await self.api(a, "cases", dict(kind="report", target="targetUser", id=b_id, body="Reincidência"))
        cases = (await self.api(mod, "cases"))["rows"]
        message_case = next(row for row in cases if row["message"] == message["id"])
        user_case = next(row for row in cases if row["targetUser"] == b_id)
        await self.api(mod, "cases/" + str(message_case["id"]) + "/resolve",
                       dict(action="hide", reason="Mensagem removida"))
        self.assertEqual((await self.receive(x, "hide"))["id"], message["id"])
        self.assertTrue(await self.service.db.query(
            "SELECT removedAt FROM messages WHERE id=?", (message["id"],)))
        match = self.service.games[code]
        self.assertNotIn(message["id"], [item["id"] for item in match.chat])
        await self.api(mod, "cases/" + str(user_case["id"]) + "/resolve",
                       dict(action="disable", reason="Conta desativada"))
        async with asyncio.timeout(3):
            while True:
                frame = await y.receive()
                if frame.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING):
                    break
        self.assertEqual(frame.data, 1008)
        self.assertEqual(await self.service.db.query(
            "SELECT status FROM users WHERE id=?", (b_id,)), [("disabled",)])
        await self.api(b, "me", status=401)
        login = await self.client()
        await self.api(login, "sessions", dict(nick="Bruno", password="password-test"), status=403)
        self.assertEqual(await self.service.db.query(
            "SELECT action FROM case_actions ORDER BY id"), [("hide",), ("disable",)])

    async def test_rate_limits_password_and_contact(self):
        owner, visitor = await self.account("Dona"), await self.client()
        cfg = self.room_config(name="Fechada", visibility="private", password="segredo1")
        code = (await self.api(owner, "rooms", cfg))["publicKey"]
        wrong = [await self.api(visitor, "rooms/" + code + "/join", dict(password="errada"), status=403)
                 for _ in range(10)]
        self.assertEqual(len(wrong), 10)
        await self.api(visitor, "rooms/" + code + "/join", dict(password="segredo1"), status=429)
        guest = await self.client()
        for i in range(5):
            await self.api(guest, "cases", dict(kind="contact", name="Visitante",
                                                email="v@example.org", body="Mensagem %d" % i))
        await self.api(guest, "cases", dict(kind="contact", name="Visitante",
                                            email="v@example.org", body="Excesso"), status=429)


if __name__ == "__main__":
    unittest.main()
