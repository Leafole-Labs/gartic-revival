import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp import CookieJar, WSMsgType, WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

from revival.app import create_app
from revival.config import Settings
from revival.services import SERVICES

try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.settings = Settings(Path(tmp.name) / "test.db")
        self.app = create_app(self.settings)
        self.client = TestClient(TestServer(self.app), cookie_jar=CookieJar(unsafe=True))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        await bootstrap_admin(self.client, self.settings)
        self.headers = {"Origin": self.settings.origin}

    async def open_socket(self, **options):
        self.csrf = (await (await self.client.get("/api/v1/session")).json())["csrf"]
        ws = await self.client.ws_connect("/ws/v1", headers=self.headers, **options)
        await ws.send_json({"v": 1, "type": "sync", "csrf": self.csrf})
        ready = await ws.receive_json(timeout=3)
        self.assertEqual(ready["type"], "ready")
        self.assertEqual(len(ready["client"]), 32)
        return ws

    async def test_startup_and_static(self):
        home = await (await self.client.get("/")).text()
        self.assertIn("Re:Art", home)
        self.assertIn("/static/img/favicon.png", home)
        for path in ("/static/status.js", "/static/status.css", "/static/img/favicon.png", "/health"):
            self.assertEqual((await self.client.get(path)).status, 200)
        r = await self.client.get("/api/v1/diagnostics")
        self.assertEqual(await r.json(), {"schema": 5, "journal": "wal", "foreignKeys": True})

    async def test_portal_routes_and_assets(self):
        for path in ("/", "/cadastro/", "/contato/", "/destaques/", "/sobre/"):
            page = await self.client.get(path)
            self.assertEqual(page.status, 200)
            self.assertIn("/static/js/portal.js", await page.text())
        for path in ("css/portal.css", "css/blocks.css", "js/portal.js", "js/layout.js",
                     "js/home.js", "js/internal.js", "img/logoHome2x.png", "img/logoGtc10.png"):
            self.assertEqual((await self.client.get("/static/" + path)).status, 200)
        self.assertIn("Diagnóstico", await (await self.client.get("/diagnostico/")).text())
        layout = await (await self.client.get("/static/js/layout.js")).text()
        self.assertNotIn("gartic.io/", layout)
        self.assertNotIn('class="promo"', layout)
        self.assertNotIn("Gartic.com.br", layout)
        self.assertIn("Esse é um projeto independente e não tem ligação com o Gartic da onrizon.", layout)
        for removed in ("Notícias do acervo", "Jogue também", "garticphone.com", "stopots.com",
                        "Nossos Apps", "youtube.com/gartic", "Canal"):
            self.assertNotIn(removed, layout)
        self.assertIn('https://github.com/Leafole-Labs/gartic-revival', layout)
        self.assertIn('GitHub do Projeto', layout)
        home = await (await self.client.get("/static/js/home.js")).text()
        for removed in ("garticphone.com", "garticphone_new", "stopots.com", "bannerStopotS"):
            self.assertNotIn(removed, home)

    async def test_http_errors(self):
        for path in ("/missing", "/static/001.sql", "/Web%20archive/1"):
            r = await self.client.get(path)
            self.assertEqual(r.status, 404)
            self.assertEqual((await r.json())["requestId"], r.headers["X-Request-ID"])
        self.assertEqual((await self.client.post("/health", headers=self.headers)).status, 405)
        with patch.object(self.app[SERVICES].db, "query", side_effect=RuntimeError("private")):
            r = await self.client.get("/health")
            self.assertEqual(r.status, 500)
            self.assertNotIn("private", await r.text())

    async def test_secure_cookie(self):
        settings = Settings(self.settings.db.with_name("prod.db"), "https://example.test", production=True)
        async with TestClient(TestServer(create_app(settings))) as client:
            r = await client.get("/api/v1/session", headers={"Host": "example.test"})
            self.assertTrue(r.cookies["sid"]["secure"])
            self.assertTrue(r.cookies["sid"]["httponly"])
            self.assertEqual(r.cookies["sid"]["samesite"], "Lax")
            self.assertTrue(r.cookies["csrf"]["secure"])

    async def test_ws_lifecycle(self):
        ws = await self.open_socket()
        await ws.send_json({"v": 1, "type": "ping"})
        self.assertEqual((await ws.receive_json(timeout=2))["type"], "pong")
        await ws.close()
        for _ in range(50):
            if not self.app[SERVICES].clients:
                break
            await asyncio.sleep(.01)
        self.assertFalse(self.app[SERVICES].clients)

    async def test_ws_denied(self):
        with self.assertRaises(WSServerHandshakeError) as caught:
            await self.client.ws_connect("/ws/v1", headers=self.headers)
        self.assertEqual(caught.exception.status, 401)
        await self.client.get("/api/v1/session")
        with self.assertRaises(WSServerHandshakeError) as caught:
            await self.client.ws_connect("/ws/v1", origin="https://example.test")
        self.assertEqual(caught.exception.status, 403)
        ws = await self.client.ws_connect("/ws/v1", headers=self.headers)
        await ws.send_json({"v": 1, "type": "sync", "csrf": "bad"})
        self.assertEqual((await ws.receive(timeout=3)).data, 1008)

    async def test_invalid_frames(self):
        ws = await self.open_socket()
        for data in ("{", "[]", '{"v":1,"type":"score"}'):
            await ws.send_str(data)
            self.assertEqual((await ws.receive_json(timeout=2))["code"], "invalid_message")
        self.assertEqual((await ws.receive(timeout=2)).data, 1008)
        ws = await self.open_socket()
        await ws.send_str("a" * 9000)
        self.assertEqual((await ws.receive(timeout=2)).data, 1009)

    async def test_heartbeat(self):
        with patch("revival.websocket.PING", .05), patch("revival.websocket.TIMEOUT", .15):
            ws = await self.open_socket(autoping=False)
            self.assertEqual((await ws.receive(timeout=2)).type, WSMsgType.PING)
            self.assertEqual((await ws.receive(timeout=2)).data, 1001)

    async def test_binary_and_rate_limit(self):
        ws = await self.open_socket()
        await ws.send_bytes(b"{}")
        self.assertEqual((await ws.receive_json(timeout=2))["code"], "invalid_message")
        for _ in range(10):
            await ws.send_json({"v": 1, "type": "ping"})
        for _ in range(9):
            self.assertEqual((await ws.receive_json(timeout=2))["type"], "pong")
        self.assertEqual((await ws.receive(timeout=2)).data, 1008)

    async def test_host_and_development_config(self):
        response = await self.client.get("/health", headers={"Host": "other.test"})
        self.assertEqual(response.status, 403)
        with self.assertRaises(ValueError):
            Settings(self.settings.db, host="192.168.1.10")
        with self.assertRaises(ValueError):
            Settings(self.settings.db, production=True)
        wildcard = Settings(self.settings.db.with_name("wildcard.db"), host="0.0.0.0")
        app = create_app(wildcard)
        async with TestClient(TestServer(app), cookie_jar=CookieJar(unsafe=True)) as client:
            response = await client.get("/api/v1/session")
            self.assertEqual(response.status, 200)
            session = await response.json()
            base = f"{response.url.scheme}://{response.url.host}:{response.url.port}"
            await bootstrap_admin(base + "/", base)
            csp = response.headers["Content-Security-Policy"]
            self.assertIn(f"ws://{response.url.host}:{response.url.port}", csp)
            self.assertIn(f"wss://{response.url.host}:{response.url.port}", csp)
            self.assertIn("https://static.cloudflareinsights.com", csp)
            response = await client.get("/health", headers={"Host": "0.0.0.0:8080"})
            self.assertEqual(response.status, 200)
            contact = dict(kind="contact", name="Teste", email="t@example.org", body="Oi")
            response = await client.post("/api/v1/cases", json=contact,
                                         headers={"Origin": base, "X-CSRF": session["csrf"]})
            self.assertEqual(response.status, 200)
            https_origin = f"https://{response.url.host}:{response.url.port}"
            response = await client.post("/api/v1/cases", json=contact,
                                         headers={"Origin": https_origin, "X-CSRF": session["csrf"]})
            self.assertEqual(response.status, 200)
            response = await client.post("/api/v1/cases", json=contact,
                                         headers={"Host": "192.168.10.20:8080",
                                                  "Origin": "http://192.168.10.20:8080",
                                                  "X-CSRF": session["csrf"]})
            self.assertEqual(response.status, 200)
            response = await client.post("/api/v1/cases", json=contact,
                                         headers={"Origin": "https://evil.example", "X-CSRF": session["csrf"]})
            self.assertEqual(response.status, 403)
            socket = await client.ws_connect("/ws/v1", headers={"Origin": base})
            await socket.send_json({"v": 1, "type": "sync", "csrf": session["csrf"]})
            self.assertEqual((await socket.receive_json(timeout=3))["type"], "ready")
            await socket.close()

    async def test_logout_disconnects(self):
        ws = await self.open_socket()
        r = await self.client.delete("/api/v1/session", headers=self.headers)
        self.assertEqual(r.status, 403)
        task = asyncio.create_task(ws.receive(timeout=4))
        r = await self.client.delete("/api/v1/session", headers={**self.headers, "X-CSRF": self.csrf})
        self.assertEqual(r.status, 204)
        self.assertEqual((await task).data, 1008)

    async def test_shutdown_with_client(self):
        ws = await self.open_socket()
        task = asyncio.create_task(ws.receive(timeout=4))
        await self.client.server.close()
        self.assertEqual((await task).data, 1001)
        self.assertFalse(self.app[SERVICES].clients)
