"""Entradas inválidas e campos extras não devem causar erro interno (P12)."""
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

class FuzzStage7(unittest.IsolatedAsyncioTestCase):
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
        self.client = ClientSession(base_url=self.server.make_url("/"), cookie_jar=CookieJar(unsafe=True))
        self.addAsyncCleanup(self.client.close)
        response = await self.client.get("/api/v1/session")
        self.client.headers.update({"Origin": self.settings.origin,
                                    "X-CSRF": (await response.json())["csrf"]})
        address = "fuzz@example.org"
        fields = dict(nick="Fuzz", email=address, confirmEmail=address, name="Fuzz",
                      password="password-test", confirmPassword="password-test", accepted=True)
        await self.post("users", fields)
        login = await self.client.post("/api/v1/sessions", json=dict(nick="Fuzz", password="password-test"),
                                       headers={"Origin": self.settings.origin,
                                                "X-CSRF": self.client.headers["X-CSRF"]})
        self.assertEqual(login.status, 200)
        self.client.headers["X-CSRF"] = (await login.json())["csrf"]

    async def post(self, path, data):
        response = await self.client.post("/api/v1/" + path, json=data)
        self.assertLess(response.status, 500, path)
        await response.read()

    async def test_malformed_json_fields_and_queries_are_rejected(self):
        malformed = [
            ("PATCH", "me", {}),
            ("PATCH", "me", {"name": "X"}),
            ("PATCH", "me", {"name": [], "current": 1}),
            ("PATCH", "me", {"name": "Fuzz", "current": "password-test", "password": 123}),
            ("PATCH", "me", {"name": "Fuzz", "current": "password-test",
                             "password": "curta", "confirmPassword": "curta"}),
            ("POST", "drawings", {}),
            ("POST", "drawings", {"operations": None}),
            ("POST", "drawings", {"operations": [[]]}),
            ("POST", "drawings", {"operations": [[True, 4, [[1, 1]]]]}),
            ("POST", "drawings", {"operations": [[0, 3, [[1, 1]]]]}),
            ("POST", "drawings", {"operations": [[0, 4, [[700, 1]]]]}),
            ("POST", "drawings", {"operations": [[0, 0, [[1, 1], [2, 2]]]]}),
            ("POST", "drawings", {"operations": [[0, 0, []]]}),
            ("POST", "drawings", {"operations": [[0, 0, [[640, 1]]]]}),
            ("POST", "posts", {}),
            ("POST", "posts", {"drawing": "abc"}),
            ("POST", "posts", {"drawing": 9999999}),
            ("POST", "rooms", {}),
            ("POST", "rooms", {"name": "abc", "categories": [1], "capacity": True, "target": 50,
                               "drawSec": 30, "intervalSec": 5, "difficulty": 0,
                               "visibility": "public", "toolkit": "full"}),
            ("POST", "rooms", {"name": "abc", "categories": [1, 1], "capacity": 2, "target": 50,
                               "drawSec": 30, "intervalSec": 5, "difficulty": 0,
                               "visibility": "public", "toolkit": "full"}),
            ("POST", "rooms", {"name": "abc", "categories": [999], "capacity": 2, "target": 50,
                               "drawSec": 30, "intervalSec": 5, "difficulty": 0,
                               "visibility": "public", "toolkit": "full"}),
            ("POST", "rooms", {"name": "abc", "categories": [1], "capacity": 2, "target": 50,
                               "drawSec": 30, "intervalSec": 5, "difficulty": 4,
                               "visibility": "public", "toolkit": "full"}),
            ("POST", "rooms", {"name": "abc", "categories": [1], "capacity": 2, "target": 50,
                               "drawSec": 30, "intervalSec": 5, "difficulty": 0,
                               "visibility": "private", "toolkit": "full"}),
            ("POST", "cases", {}),
            ("POST", "cases", {"kind": "report", "body": "x"}),
            ("POST", "cases", {"kind": "report", "target": "post", "id": "abc", "body": "x"}),
            ("POST", "cases", {"kind": "suggest", "body": "x", "category": 999, "term": "abc"}),
            ("POST", "cases", {"kind": "dispute", "body": "x", "category": 1, "term": "inexistente"}),
            ("POST", "cases", {"kind": "contact", "body": "x", "name": "", "email": "a@b.co"}),
            ("POST", "cases", {"kind": "contact", "body": "x", "name": "A", "email": "invalido"}),
            ("POST", "rooms/inexistente/join", {"nick": "!"}),
            ("POST", "rooms/inexistente/leave", {}),
            ("POST", "rooms/inexistente/kick", {"id": "x", "reason": ""}),
            ("PATCH", "rooms/inexistente", {}),
            ("DELETE", "rooms/inexistente", {}),
        ]
        for method, path, data in malformed:
            response = await self.client.request(method, "/api/v1/" + path, json=data)
            self.assertLess(response.status, 500, (method, path, data, await response.text()))
            self.assertIn(response.status, (400, 403, 404, 409), (method, path, data))
        for payload in (b"[]", b'"texto"', b"{", b"null", b'{"a":' + b"[" * 1000 + b"]" * 1000 + b"}"):
            response = await self.client.post("/api/v1/cases", data=payload,
                                              headers={"Content-Type": "application/json"})
            self.assertLess(response.status, 500, payload[:30])
            self.assertIn(response.status, (400, 413))
        response = await self.client.post("/api/v1/cases", data=b"{}",
                                          headers={"Content-Type": "text/plain"})
        self.assertEqual(response.status, 400)
        queries = [
            "availability", "availability?nick=%21", "users/%21", "users/inexistente",
            "search?q=a", "search?q=%27%22%3C%3E", "posts?kind=outro", "posts?page=0",
            "posts?page=abc", "posts?page=" + "9" * 25, "ranking?period=semana",
            "ranking?period=all&metric=invalida&category=abc", "ranking?category=-1",
            "drawings/0", "drawings/abc", "drawings/" + "9" * 25,
            "rooms?category=abc", "diagnostics",
        ]
        for path in queries:
            response = await self.client.get("/api/v1/" + path)
            self.assertLess(response.status, 500, path)
            await response.read()
        self.assertFalse(await self.service.db.query("PRAGMA foreign_key_check"))


if __name__ == "__main__":
    unittest.main()
