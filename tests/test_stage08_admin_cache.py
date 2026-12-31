"""Cache estático, backups/restauração administrativa e migração 006."""
import asyncio
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientSession, CookieJar
from aiohttp.test_utils import TestServer

from revival.app import create_app
from revival.config import Settings
from revival.database import Database, connect
from revival.migrate import MIGRATIONS, migrate
from revival.services import SERVICES

try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin


class AdminCacheStage08(unittest.IsolatedAsyncioTestCase):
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
        client.headers.update({"Origin": self.settings.origin, "X-CSRF": (await response.json())["csrf"]})
        return client

    async def api(self, client, path, data=None, method=None, status=200):
        response = await client.request(method or ("POST" if data is not None else "GET"),
                                        "/api/v1/" + path, json=data)
        value = await response.json() if response.status != 204 else {}
        self.assertEqual(response.status, status, (path, value))
        if isinstance(value, dict) and "csrf" in value:
            client.headers["X-CSRF"] = value["csrf"]
        return value

    async def admin(self):
        client = await self.client()
        await self.api(client, "sessions", dict(nick="ZzAdminSetup", password="password-test"))
        return client

    async def account(self, nick):
        client = await self.client()
        address = nick.lower() + "@example.org"
        fields = dict(nick=nick, name=nick, email=address, confirmEmail=address,
                      password="password-test", confirmPassword="password-test", accepted=True)
        created = await self.api(client, "users", fields)
        if created:  # registro público retorna ativo
            pass
        return client

    async def test_static_cache_headers_etag_304_fingerprint_and_no_store_api(self):
        client = await self.client()
        first = await client.get("/static/css/portal.css")
        self.assertEqual(first.status, 200)
        cache = first.headers["Cache-Control"]
        self.assertEqual(cache, "public, max-age=0, must-revalidate")
        etag = first.headers["ETag"]
        self.assertTrue(etag.startswith('"') and etag.endswith('"'))
        last_modified = first.headers["Last-Modified"]
        self.assertTrue(last_modified)
        body = await first.read()
        self.assertIn(b"body", body)
        conditional = await client.get("/static/css/portal.css", headers={"If-None-Match": etag})
        self.assertEqual(conditional.status, 304)
        self.assertEqual(await conditional.read(), b"")
        self.assertEqual(conditional.headers["Cache-Control"], cache)
        since = await client.get("/static/css/portal.css", headers={"If-Modified-Since": last_modified})
        self.assertEqual(since.status, 304)
        fingerprint = etag.strip('"')[:12]
        immutable = await client.get(f"/static/css/portal.css?v={fingerprint}")
        self.assertEqual(immutable.status, 200)
        self.assertEqual(immutable.headers["Cache-Control"], "public, max-age=31536000, immutable")
        mismatch = await client.get("/static/css/portal.css?v=invalido")
        self.assertEqual(mismatch.status, 200)
        self.assertEqual(mismatch.headers["Cache-Control"], "public, max-age=0, must-revalidate")
        image = await client.get("/static/img/favicon.png")
        self.assertEqual(image.status, 200)
        self.assertIn("public", image.headers["Cache-Control"])
        home = await (await client.get("/")).text()
        self.assertRegex(home, r'/static/js/portal\.js\?v=[0-9a-f]{12}')
        self.assertRegex(home, r'/static/css/portal\.css\?v=[0-9a-f]{12}')
        session = await client.get("/api/v1/session")
        self.assertEqual(session.headers["Cache-Control"], "no-store")
        api = await client.get("/api/v1/posts")
        self.assertEqual(api.headers["Cache-Control"], "no-store")
        missing = await client.get("/static/001.sql")
        self.assertEqual(missing.status, 404)
        self.assertEqual(missing.headers["Cache-Control"], "no-store")

    async def test_backup_permissions_crud_download_and_restore_permission(self):
        admin = await self.admin()
        alice = await self.account("AliceBackup")
        self.assertEqual((await self.api(admin, "me"))["canRestore"], 1)
        await self.api(alice, "sessions", dict(nick="AliceBackup", password="password-test"))
        await self.api(alice, "admin/backups", status=403)
        await self.api(alice, "admin/backups", {"reason": "Sem permissão"}, status=403)
        admin_id = (await self.api(admin, "me"))["id"]
        alice_id = (await self.api(alice, "me"))["id"]
        await self.api(admin, f"admin/users/{alice_id}/promote", {"reason": "Moderadora sem restauração"})
        self.assertEqual((await self.api(alice, "me"))["role"], "moderator")
        self.assertEqual((await self.api(alice, "me"))["canRestore"], 0)
        await self.api(alice, "admin/backups", status=403)
        await self.api(alice, "admin/restore", {"backup": "x.sqlite3", "confirm": "RESTAURAR", "reason": "x"}, status=403)
        await self.api(alice, f"admin/users/{alice_id}/restore-permission", {"allowed": True, "reason": "x"}, status=403)
        granted = await self.api(admin, f"admin/users/{alice_id}/restore-permission",
                                {"allowed": True, "reason": "Ajuda em backups"})
        self.assertEqual(granted, {"id": alice_id, "canRestore": True})
        self.assertEqual((await self.api(alice, "me"))["canRestore"], 1)
        await self.api(alice, f"admin/users/{alice_id}/restore-permission", {"allowed": False, "reason": "Auto"}, status=403)
        # Criação, listagem, download e remoção.
        created = await self.api(admin, "admin/backups", {"reason": "Backup de teste"})
        self.assertRegex(created["name"], r"^[A-Za-z0-9][A-Za-z0-9._-]*\.sqlite3$")
        self.assertEqual((created["integrity"], created["schema"], created["size"] > 0), ("ok", 7, True))
        path = (self.root / "backups" / created["name"]).resolve()
        self.assertTrue(path.is_file())
        listing = await self.api(admin, "admin/backups")
        self.assertIn(created["name"], [row["name"] for row in listing["rows"]])
        download = await admin.get("/api/v1/admin/backups/" + created["name"])
        self.assertEqual(download.status, 200)
        self.assertEqual(download.headers["Content-Type"], "application/octet-stream")
        self.assertIn(created["name"], download.headers["Content-Disposition"])
        self.assertEqual(await download.read(), path.read_bytes())
        audit = await self.api(admin, "admin/audit")
        actions = [row["action"] for row in audit["rows"]]
        self.assertIn("backup_create", actions)
        self.assertIn("backup_download", actions)
        deleted = await self.api(admin, "admin/backups/" + created["name"], {"reason": "Limpeza"}, "DELETE")
        self.assertEqual(deleted, {"deleted": True, "name": created["name"]})
        self.assertFalse(path.exists())
        self.assertNotIn(created["name"], [row["name"] for row in (await self.api(admin, "admin/backups"))["rows"]])
        # Backup consistente durante escritas concorrentes.
        writes = [self.service.db.write(lambda db, i=i: db.execute(
            "UPDATE rooms SET revision=revision+1 WHERE id=?", (i,)).rowcount) for i in range(1, 8)]
        result = await asyncio.gather(self.api(admin, "admin/backups", {"reason": "Concorrente"}), *writes)
        self.assertEqual(result[0]["integrity"], "ok")
        # Traversal e arquivo inexistente.
        await self.api(admin, "admin/restore", {"backup": "../test.db", "confirm": "RESTAURAR", "reason": "x"}, status=400)
        await self.api(admin, "admin/restore", {"backup": "nao-existe.sqlite3", "confirm": "RESTAURAR", "reason": "x"}, status=404)

    async def test_restore_validation_success_safety_rollback_and_audit(self):
        admin = await self.admin()
        alice = await self.account("Antes")
        base_backup = await self.api(admin, "admin/backups", {"reason": "Estado A"})
        name = base_backup["name"]
        # Mutação após o backup.
        await self.account("Depois")
        self.assertEqual((await self.api(admin, "admin/users?q=Depois"))["rows"][0]["nick"], "Depois")
        # Validações que não alteram o banco.
        await self.api(admin, "admin/restore", {"backup": name, "confirm": "restaurar", "reason": "x"}, status=400)
        await self.api(admin, "admin/restore", {"backup": name, "confirm": "RESTAURAR", "reason": ""}, status=400)
        corrupt = self.root / "backups" / "corrompido.sqlite3"
        corrupt.write_bytes(b"isto nao e sqlite")
        await self.api(admin, "admin/restore", {"backup": "corrompido.sqlite3",
                                               "confirm": "RESTAURAR", "reason": "x"}, status=400)
        self.assertEqual((await self.api(admin, "admin/users?q=Depois"))["rows"][0]["nick"], "Depois")
        listed = await self.api(admin, "admin/backups")
        corrupt_row = next(row for row in listed["rows"] if row["name"] == "corrompido.sqlite3")
        self.assertTrue(corrupt_row["integrity"].startswith("inválido"))
        # Restauração bem-sucedida.
        restored = await self.api(admin, "admin/restore", {"backup": name,
                                                          "confirm": "RESTAURAR", "reason": "Voltar ao estado A"})
        self.assertEqual((restored["restored"], restored["backup"]), (True, name))
        self.assertRegex(restored["safety"], r"\.sqlite3$")
        self.assertNotEqual(restored["safety"], name)
        self.assertEqual((await self.api(admin, "admin/users?q=Depois"))["rows"], [])
        self.assertEqual((await self.api(admin, "admin/users?q=Antes"))["rows"][0]["nick"], "Antes")
        audit = await self.api(admin, "admin/audit")
        entry = next(row for row in audit["rows"] if row["action"] == "restore_backup")
        self.assertEqual((entry["adminNick"], entry["reason"]), ("ZzAdminSetup", "Voltar ao estado A"))
        self.assertEqual(entry["metadata"]["backup"], name)
        backups = [row["name"] for row in (await self.api(admin, "admin/backups"))["rows"]]
        self.assertIn(restored["safety"], backups)
        self.assertEqual((await admin.get("/health")).status, 200)
        # Falha durante a troca: rollback automático para o backup de segurança.
        second = await self.api(admin, "admin/backups", {"reason": "Estado B"})
        await self.account("Depois2")
        real_restore = self.service.db.restore_from
        calls = {"n": 0}
        async def flaky(source):
            calls["n"] += 1
            await real_restore(source)
            if calls["n"] == 1:
                raise RuntimeError("falha simulada após cópia parcial")
        with patch.object(self.service.db, "restore_from", side_effect=flaky):
            failed = await self.api(admin, "admin/restore", {"backup": second["name"],
                                                            "confirm": "RESTAURAR", "reason": "Teste de falha"}, status=500)
        self.assertIn("estado anterior foi preservado", failed["error"])
        self.assertEqual(calls["n"], 2)
        self.assertEqual((await self.api(admin, "admin/users?q=Depois2"))["rows"][0]["nick"], "Depois2")
        self.assertEqual((await api_json(admin, "me"))["role"], "moderator")
        self.assertEqual((await admin.get("/health")).status, 200)

    async def test_upgrade_v5_to_v6_preserves_data_and_seeds(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        old = root / "v5"
        old.mkdir()
        for name in ("001.sql", "001.txt", "002.sql", "003.sql", "004.sql", "005.sql"):
            shutil.copyfile(MIGRATIONS / name, old / name)
        path = root / "legado.db"
        with closing(connect(path)) as db:
            migrate(db, lambda: None, old)
            db.execute("INSERT INTO principals(kind,nick,nickKey,createdAt) VALUES('user','AdminOld','adminold',42)")
            admin_id = db.execute("SELECT id FROM principals WHERE nickKey='adminold'").fetchone()[0]
            db.execute("""INSERT INTO users(id,name,email,emailKey,passwordHash,role,status,acceptedAt,
                policyVersion,revision,verifiedAt) VALUES(?,?,?,?,?,'moderator','active',42,'1',1,42)""",
                (admin_id, "Admin Old", "old@example.org", "old@example.org",
                 "$argon2id$v=19$m=65536,t=3,p=1$YWJj$YWJj"))
            db.execute("""INSERT INTO drawings(author,operations,revision,createdAt,updatedAt)
                VALUES(?,?,1,42,42)""", (admin_id, b'[[1,4,[[1,1]]]]'))
        async with Database(path) as db:
            self.assertEqual(await db.query("SELECT version FROM schema_migrations ORDER BY version"),
                             [(1,), (2,), (3,), (4,), (5,), (6,), (7,)])
            self.assertEqual(await db.query("SELECT canRestore FROM users WHERE id=?", (admin_id,)), [(1,)])
            self.assertEqual(await db.query("""SELECT u.canRestore FROM users u JOIN principals p ON p.id=u.id
                WHERE p.nickKey='sistema'"""), [(0,)])
            self.assertEqual(await db.query("SELECT count(*) FROM achievements WHERE active=1"), [(14,)])
            self.assertEqual(await db.query("SELECT count(*) FROM drawings WHERE author=?", (admin_id,)), [(1,)])
            tables = {row[0] for row in await db.query("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"user_palettes", "replays", "replay_events", "achievements",
                             "user_achievements", "seasons"} <= tables)
            self.assertEqual(len(tables), 38)
            self.assertFalse(await db.query("PRAGMA foreign_key_check"))


async def api_json(client, path):
    response = await client.get("/api/v1/" + path)
    return await response.json()


if __name__ == "__main__":
    unittest.main()
