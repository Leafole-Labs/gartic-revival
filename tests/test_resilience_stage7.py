"""Falhas, configuração e recuperação da Etapa 7. Dados somente temporários."""
import asyncio
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientSession, CookieJar, WSMsgType
from aiohttp.test_utils import TestServer

from revival.app import create_app
from revival.config import ROOT, STATIC, Settings
from revival.database import Database, backup_file, connect, restore
from revival.services import SERVICES
from revival.util import now


try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin

class ResilienceStage7(unittest.IsolatedAsyncioTestCase):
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

    async def restart_server(self):
        self.app = create_app(self.settings)
        self.service = self.app[SERVICES]
        self.server = TestServer(self.app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)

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

    def test_configuration_validation_and_cli_errors(self):
        with patch.dict(os.environ, {"REVIVAL_ENV": "staging"}, clear=False):
            with self.assertRaises(ValueError):
                Settings.load()
        with patch.dict(os.environ, {"REVIVAL_PORT": "abc"}, clear=False):
            with self.assertRaises(ValueError):
                Settings.load()
        for origin in ("http://example.test", "https://example.test/", "https://u:p@example.test"):
            with self.assertRaises(ValueError):
                Settings(self.root / "x.db", origin=origin, production=True)
        with self.assertRaises(ValueError):
            Settings(self.root / "x.db", host="192.168.1.10")
        with self.assertRaises(ValueError):
            Settings(self.root / "x.db", origin="http://example.test:8080")
        self.assertEqual(Settings(self.root / "x.db", host="0.0.0.0").host, "0.0.0.0")
        self.assertEqual(Settings(self.root / "x.db", host="0.0.0.0",
                                  origin="http://192.168.1.10:8080").origin, "http://192.168.1.10:8080")
        with self.assertRaises(ValueError):
            Settings(STATIC / "proibido.db")
        with self.assertRaises(ValueError):
            Settings(ROOT / "Web archive" / "proibido.db")
        with self.assertRaises(ValueError):
            Settings(self.root / "x.db", mailbox=STATIC / "caixa")
        with self.assertRaises(ValueError):
            Settings(self.root / "x.db", mailbox=self.root / "x.db")
        self.assertTrue(Settings(self.root / "x.db", "https://example.test", production=True))
        env = dict(os.environ, REVIVAL_ENV="invalido")
        bad = subprocess.run([sys.executable, "-m", "revival", "backup"], env=env,
                             capture_output=True, text=True, timeout=20)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("Configuração inválida", bad.stderr)
        self.assertNotIn("Traceback", bad.stderr)
        target = self.root / "restaurado.db"
        env = dict(os.environ, REVIVAL_ENV="development", REVIVAL_DB=str(self.root / "cli.db"),
                   REVIVAL_ORIGIN="http://127.0.0.1:8080")
        bad = subprocess.run([sys.executable, "-m", "revival", "restore",
                              str(self.root / "nao-existe.sqlite3"), str(target)],
                             env=env, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("Restauração recusada", bad.stderr)
        self.assertNotIn("Traceback", bad.stderr)
        self.assertFalse(target.exists())

    async def test_corrupted_database_and_invalid_backups(self):
        isolated = self.root / "corrupt"
        isolated.mkdir()
        corrupt = isolated / "corrompido.sqlite3"
        corrupt.write_bytes(b"nao e um banco sqlite" * 100)
        original = corrupt.read_bytes()
        with self.assertRaises(sqlite3.DatabaseError):
            async with Database(corrupt):
                self.fail("banco corrompido abriu")
        self.assertEqual(corrupt.read_bytes(), original)
        self.assertFalse((isolated / "backups").exists())

        with self.assertRaises(sqlite3.DatabaseError):
            backup_file(corrupt)
        self.assertFalse((isolated / "backups").exists())

        db = self.service.db
        await db.write(lambda c: c.execute(
            "UPDATE rooms SET revision=7 WHERE id=1").rowcount)
        backups = self.root / "backups"
        before = set(backups.glob("*.sqlite3")) if backups.exists() else set()
        with patch("revival.database.verify", side_effect=ValueError("falha simulada")):
            with self.assertRaises(ValueError):
                await db.backup()
        after = set(backups.glob("*.sqlite3")) if backups.exists() else set()
        self.assertEqual(after, before)
        good = await db.backup()
        with closing(connect(good, True)) as copy:
            self.assertEqual(copy.execute("SELECT revision FROM rooms WHERE id=1").fetchone(), (7,))
        empty = isolated / "vazio.sqlite3"
        with closing(sqlite3.connect(empty)):
            pass
        target = isolated / "nao-criar.sqlite3"
        with self.assertRaises((ValueError, sqlite3.Error)):
            restore(empty, target)
        self.assertFalse(target.exists())
        with self.assertRaises(sqlite3.DatabaseError):
            restore(corrupt, target)
        self.assertFalse(target.exists())
        target.write_bytes(b"existente")
        with self.assertRaises(FileExistsError):
            restore(good, target)
        self.assertEqual(target.read_bytes(), b"existente")

    async def test_mailbox_failure_rolls_back_password_link(self):
        client = await self.client()
        fields = dict(nick="Falha", email="falha@example.org", confirmEmail="falha@example.org",
                      name="Falha", password="password-test", confirmPassword="password-test",
                      accepted=True)
        await self.api(client, "users", fields)
        mailbox = self.settings.mailbox
        mailbox.parent.mkdir(parents=True, exist_ok=True)
        mailbox.write_text("bloqueio", encoding="utf8")
        await self.api(client, "resets", dict(email="falha@example.org"), status=500)
        self.assertEqual(await self.service.db.query("SELECT count(*) FROM account_tokens"), [(0,)])
        mailbox.unlink()
        await self.api(client, "resets", dict(email="falha@example.org"))
        self.assertEqual(await self.service.db.query("SELECT count(*) FROM account_tokens"), [(1,)])
        self.assertEqual(len(list(mailbox.glob("*.txt"))), 1)

    async def test_graceful_shutdown_during_match_reconciles(self):
        a, b = await self.client(), await self.client()
        code = next(r for r in (await self.api(a, "rooms"))["rooms"] if r["kind"] == "standard")["publicKey"]
        await self.api(a, "rooms/" + code + "/join", dict(nick="Queda1"))
        await self.api(b, "rooms/" + code + "/join", dict(nick="Queda2"))
        match = self.service.games[code]
        stamp = [100.0]
        match.clock = lambda: stamp[0]
        x, y = await a.ws_connect("/ws/v1"), await b.ws_connect("/ws/v1")
        self.addAsyncCleanup(x.close)
        self.addAsyncCleanup(y.close)
        for socket, client in ((x, a), (y, b)):
            await socket.send_json(dict(type="sync", v=1, room=code, csrf=client.headers["X-CSRF"]))
            await self.receive(socket, "ready")
            await socket.send_json(dict(v=1, type="ready", seq=1))
        await self.phase(x, "countdown")
        stamp[0] += 6
        await self.phase(x, "drawing")
        await self.server.close()
        async with asyncio.timeout(3):
            while True:
                message = await x.receive()
                if message.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING):
                    break
        self.assertEqual(message.data, 1001)
        await self.restart_server()
        rows = await self.service.db.query("SELECT state FROM games")
        self.assertEqual(rows, [("interrupted",)])
        self.assertEqual(await self.service.db.query(
            "SELECT state,reason FROM game_rounds"), [("cancelled", "abort")])
        self.assertEqual(await self.service.db.query(
            "SELECT reason FROM room_members WHERE leftAt IS NOT NULL"), [("restart",), ("restart",)])
        self.assertEqual(await self.service.db.query(
            "SELECT count(*) FROM principals WHERE kind='guest'"), [(0,)])
        self.assertEqual(await self.service.db.query(
            "SELECT count(*) FROM room_members WHERE leftAt IS NULL"), [(0,)])

    async def test_cleanup_expired_sessions_tokens_and_mailbox(self):
        client = await self.client()
        fields = dict(nick="Pendente", email="pendente@example.org",
                      confirmEmail="pendente@example.org", name="Pendente",
                      password="password-test", confirmPassword="password-test", accepted=True)
        await self.api(client, "users", fields)
        mailbox = self.settings.mailbox
        self.assertEqual(list(mailbox.glob("*.txt")) if mailbox.exists() else [], [])
        guest_principal = (await self.api(client, "me"))["id"]
        await self.api(client, "resets", dict(email="pendente@example.org"))
        files = list(mailbox.glob("*.txt"))
        self.assertEqual(len(files), 1)
        await self.service.cleanup()
        self.assertEqual(await self.service.db.query("SELECT count(*) FROM account_tokens"), [(1,)])
        self.assertEqual(len(list(mailbox.glob("*.txt"))), 1)
        self.assertEqual(await self.service.db.query(
            "SELECT count(*) FROM principals WHERE id=?", (guest_principal,)), [(1,)])
        future = now() + 8 * 24 * 3600 * 1000
        with patch("revival.services.now", return_value=future):
            await self.service.cleanup()
            await self.service.cleanup()
        self.assertEqual(await self.service.db.query("SELECT count(*) FROM account_tokens"), [(0,)])
        self.assertEqual(list(mailbox.glob("*.txt")), [])
        self.assertEqual(await self.service.db.query("SELECT count(*) FROM user_sessions"), [(0,)])
        self.assertEqual(await self.service.db.query(
            "SELECT count(*) FROM principals WHERE id=?", (guest_principal,)), [(0,)])

    async def test_trusted_proxy_forwarded_for_is_opt_in(self):
        with self.assertRaises(ValueError):
            Settings(self.root / "x.db", trusted_proxy="*")
        with self.assertRaises(ValueError):
            Settings(self.root / "x.db", trusted_proxy="999.1.1.1")
        env = dict(os.environ, REVIVAL_TRUSTED_PROXY="127.0.0.1",
                   REVIVAL_DB=str(self.root / "proxy.db"), REVIVAL_ORIGIN="http://127.0.0.1:8080")
        with patch.dict(os.environ, env, clear=False):
            self.assertEqual(Settings.load().trusted_proxy, "127.0.0.1")

        # Sem proxy confiável configurado, X-Forwarded-For é ignorado.
        client = await self.client()
        for index in range(5):
            response = await client.post("/api/v1/cases", headers={"X-Forwarded-For": f"203.0.113.{index}"},
                                         json=dict(kind="contact", name="Visitante",
                                                   email="v@example.org", body=f"Mensagem {index}"))
            self.assertEqual(response.status, 200)
            await response.read()
        response = await client.post("/api/v1/cases", headers={"X-Forwarded-For": "203.0.113.99"},
                                     json=dict(kind="contact", name="Visitante",
                                               email="v@example.org", body="Excesso"))
        self.assertEqual(response.status, 429)

        trusted = create_app(Settings(self.root / "proxy.db", trusted_proxy="127.0.0.1"))
        trusted_server = TestServer(trusted)
        await trusted_server.start_server()
        self.addAsyncCleanup(trusted_server.close)
        proxy_settings = trusted[SERVICES].settings
        await bootstrap_admin(trusted_server, proxy_settings)
        proxy_client = ClientSession(base_url=trusted_server.make_url("/"), cookie_jar=CookieJar(unsafe=True))
        self.addAsyncCleanup(proxy_client.close)
        response = await proxy_client.get("/api/v1/session")
        csrf = (await response.json())["csrf"]
        proxy_client.headers.update({"Origin": proxy_settings.origin, "X-CSRF": csrf})

        for index in range(6):
            response = await proxy_client.post(
                "/api/v1/cases", headers={"X-Forwarded-For": f"198.51.100.{index}"},
                json=dict(kind="contact", name="Visitante", email="v@example.org", body=f"IP {index}"))
            self.assertEqual(response.status, 200, index)
            await response.read()
        for attempt in range(6):
            response = await proxy_client.post(
                "/api/v1/cases", headers={"X-Forwarded-For": "192.0.2.50, 203.0.113.9"},
                json=dict(kind="contact", name="Visitante", email="v@example.org", body=f"Repetido {attempt}"))
            if attempt < 5:
                self.assertEqual(response.status, 200, attempt)
            else:
                self.assertEqual(response.status, 429)
            await response.read()
        for attempt in range(6):
            response = await proxy_client.post(
                "/api/v1/cases", headers={"X-Forwarded-For": "invalido"},
                json=dict(kind="contact", name="Visitante", email="v@example.org", body=f"Inválido {attempt}"))
            if attempt < 5:
                self.assertEqual(response.status, 200, attempt)
            else:
                self.assertEqual(response.status, 429)
            await response.read()


if __name__ == "__main__":
    unittest.main()
