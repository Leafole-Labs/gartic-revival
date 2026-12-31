"""Configuração de .env e entrega opcional de recuperação por SMTP."""
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientSession, CookieJar
from aiohttp.test_utils import TestServer

import revival.config as config_module
from revival.app import create_app
from revival.config import Settings
from revival.services import SERVICES

try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin


class FakeSMTP:
    instances = []
    starttls_supported = True

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.timeout = host, port, timeout
        self.started_tls = False
        self.logged = None
        self.sent = []
        self.quit_called = False
        FakeSMTP.instances.append(self)

    def ehlo(self):
        return (250, b"ok")

    def has_extn(self, name):
        return name.lower() == "starttls" and self.starttls_supported

    def starttls(self):
        self.started_tls = True

    def login(self, login, password):
        self.logged = (login, password)

    def send_message(self, message):
        self.sent.append(message)

    def quit(self):
        self.quit_called = True

    def close(self):
        pass


class EmailStage8(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        FakeSMTP.instances.clear()
        FakeSMTP.starttls_supported = True

    async def start_app(self, settings):
        app = create_app(settings)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        await bootstrap_admin(server, settings)
        return app, server

    async def client(self, server, settings):
        client = ClientSession(base_url=server.make_url("/"), cookie_jar=CookieJar(unsafe=True))
        self.addAsyncCleanup(client.close)
        response = await client.get("/api/v1/session")
        body = await response.json()
        client.headers.update({"Origin": settings.origin, "X-CSRF": body["csrf"]})
        return client, body

    async def api(self, client, server, path, data=None, method=None, status=200):
        response = await client.request(method or ("POST" if data is not None else "GET"),
                                        "/api/v1/" + path, json=data)
        body = await response.json() if response.status != 204 else {}
        self.assertEqual(response.status, status, (path, body))
        if "csrf" in body:
            client.headers["X-CSRF"] = body["csrf"]
        return body

    async def register(self, client, server, nick="MailUser"):
        address = nick.lower() + "@example.org"
        fields = dict(nick=nick, email=address, confirmEmail=address, name=nick,
                      password="password-test", confirmPassword="password-test", accepted=True)
        await self.api(client, server, "users", fields)
        return address

    async def test_env_file_loading_validation_and_precedence(self):
        env_file = self.root / ".env"
        database = (self.root / "env.db").as_posix()
        env_file.write_text(
            "# comentário\n"
            f"REVIVAL_DB={database}\n"
            "REVIVAL_PORT=8123\n"
            "REVIVAL_ORIGIN=http://127.0.0.1:8123\n"
            "GARTIC_EMAIL=YES\n"
            "GARTIC_EMAIL_SMTP_SERVER=\"smtp.example.test\"\n"
            "GARTIC_EMAIL_SMTP_PORT=2525\n"
            "GARTIC_EMAIL_SMTP_LOGIN='sender@example.test'\n"
            "GARTIC_EMAIL_SMTP_PASSWORD='segredo smtp'\n",
            encoding="utf8")
        with patch.object(config_module, "ENV_FILE", env_file), patch.dict(os.environ, {}, clear=True):
            settings = Settings.load()
            self.assertTrue(settings.email_enabled)
            self.assertEqual((settings.smtp_server, settings.smtp_port, settings.smtp_login, settings.smtp_password),
                             ("smtp.example.test", 2525, "sender@example.test", "segredo smtp"))
            self.assertEqual((settings.port, settings.origin), (8123, "http://127.0.0.1:8123"))
            self.assertEqual(settings.db, Path(database).resolve())
        with patch.object(config_module, "ENV_FILE", env_file), \
                patch.dict(os.environ, {"GARTIC_EMAIL": "NO"}, clear=True):
            disabled = Settings.load()
            self.assertFalse(disabled.email_enabled)
            self.assertIsNone(disabled.smtp_password)
        env_file.write_text(f"REVIVAL_DB={database}\nGARTIC_EMAIL=YES\n"
                            "GARTIC_EMAIL_SMTP_SERVER=smtp.test\nGARTIC_EMAIL_SMTP_PORT=587\n"
                            "GARTIC_EMAIL_SMTP_LOGIN=user\n", encoding="utf8")
        with patch.object(config_module, "ENV_FILE", env_file), patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                Settings.load()
        env_file.write_text(f"REVIVAL_DB={database}\nGARTIC_EMAIL=YES\n"
                            "GARTIC_EMAIL_SMTP_SERVER=smtp.test\nGARTIC_EMAIL_SMTP_PORT=abc\n"
                            "GARTIC_EMAIL_SMTP_LOGIN=user\nGARTIC_EMAIL_SMTP_PASSWORD=pass\n",
                            encoding="utf8")
        with patch.object(config_module, "ENV_FILE", env_file), patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                Settings.load()

    async def test_password_reset_is_delivered_by_smtp_when_enabled(self):
        settings = Settings(self.root / "email.db", email_enabled=True, smtp_server="smtp.test",
                            smtp_port=587, smtp_login="sender@test", smtp_password="smtp-secret")
        app, server = await self.start_app(settings)
        client, session = await self.client(server, settings)
        self.assertTrue(session["email"])
        address = await self.register(client, server)
        self.assertFalse((self.root / "mailbox").exists())
        with patch("revival.mailer.smtplib.SMTP", FakeSMTP):
            result = await self.api(client, server, "resets", dict(email=address))
        self.assertEqual(result, {"delivery": "email"})
        self.assertEqual(len(FakeSMTP.instances), 1)
        smtp = FakeSMTP.instances[0]
        self.assertEqual((smtp.host, smtp.port), ("smtp.test", 587))
        self.assertTrue(smtp.started_tls)
        self.assertEqual(smtp.logged, ("sender@test", "smtp-secret"))
        self.assertEqual(len(smtp.sent), 1)
        message = smtp.sent[0]
        self.assertEqual(message["To"], address)
        self.assertIn("Redefinição", message["Subject"])
        body = message.get_content()
        token = re.search(r"#reset=([A-Za-z0-9_-]+)", body).group(1)
        self.assertIn("minutos", body.lower())
        await self.api(client, server, "resets/confirm",
                       dict(token=token, password="nova-senha-123", confirmPassword="nova-senha-123"))
        fresh, _ = await self.client(server, settings)
        await self.api(fresh, server, "sessions", dict(nick="MailUser", password="password-test"), status=401)
        await self.api(fresh, server, "sessions", dict(nick="MailUser", password="nova-senha-123"))

    async def test_smtp_ssl_port_465(self):
        settings = Settings(self.root / "ssl.db", email_enabled=True, smtp_server="smtp.test",
                            smtp_port=465, smtp_login="sender@test", smtp_password="secret")
        with patch("revival.mailer.smtplib.SMTP_SSL", FakeSMTP):
            from revival.mailer import send_link
            from revival.util import now
            send_link(settings, "to@test", "reset", "token-value", now() + 1_800_000)
        smtp = FakeSMTP.instances[-1]
        self.assertEqual((smtp.host, smtp.port), ("smtp.test", 465))
        self.assertFalse(smtp.started_tls)
        self.assertEqual(smtp.logged, ("sender@test", "secret"))

    async def test_smtp_failure_returns_503_and_does_not_leave_active_token(self):
        settings = Settings(self.root / "fail.db", email_enabled=True, smtp_server="smtp.test",
                            smtp_port=2525, smtp_login="sender@test", smtp_password="secret")
        app, server = await self.start_app(settings)
        client, _ = await self.client(server, settings)
        address = await self.register(client, server)
        with patch("revival.mailer.send_link", side_effect=OSError("smtp fora do ar")):
            await self.api(client, server, "resets", dict(email=address), status=503)
        tokens = await app[SERVICES].db.query(
            "SELECT count(*) FROM account_tokens WHERE consumedAt IS NULL")
        self.assertEqual(tokens, [(0,)])
        with patch("revival.mailer.smtplib.SMTP", FakeSMTP):
            result = await self.api(client, server, "resets", dict(email=address))
        self.assertEqual(result, {"delivery": "email"})
        self.assertEqual(len(FakeSMTP.instances[-1].sent), 1)

    async def test_local_mode_keeps_email_flag_false(self):
        settings = Settings(self.root / "local.db")
        app, server = await self.start_app(settings)
        client, session = await self.client(server, settings)
        self.assertFalse(session["email"])
        address = await self.register(client, server)
        result = await self.api(client, server, "resets", dict(email=address))
        self.assertEqual(result, {"delivery": "local"})
        files = list((self.root / "mailbox").glob("*.txt"))
        self.assertEqual(len(files), 1)


if __name__ == "__main__":
    unittest.main()
