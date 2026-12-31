import asyncio
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from revival.auth import HOUR, Passwords, Sessions
from revival.database import Database, connect, restore
from revival.migrate import MIGRATIONS, migrate, verify


class DataTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.sqlite3"

    async def test_schema_and_restart(self):
        async with Database(self.path) as db:
            self.assertEqual(await db.query("PRAGMA journal_mode"), [("wal",)])
            self.assertEqual(await db.query("PRAGMA foreign_keys"), [(1,)])
            self.assertEqual(await db.query("SELECT count(*) FROM sqlite_master WHERE type='table'"), [(32,)])
            self.assertEqual(await db.query("SELECT version FROM schema_migrations ORDER BY version"), [(1,),(2,),(3,),(4,),(5,)])
            self.assertEqual(await db.query("SELECT count(*) FROM words"), [(809,)])
            self.assertEqual(await db.query(
                "SELECT count(*) FROM words w JOIN categories c ON c.id=w.category WHERE c.nameKey='minecraft' AND w.active"),
                [(58,)])
            self.assertEqual(await db.query("SELECT count(*) FROM words WHERE active=0"), [(1,)])
            self.assertEqual(await db.query(
                """SELECT count(*) FROM words w JOIN categories c ON c.id=w.category
                   WHERE c.nameKey='minecraft' AND w.answerKey='mesa' AND w.active=0"""), [(1,)])
            self.assertEqual(await db.query(
                """SELECT count(*) FROM words w JOIN categories c ON c.id=w.category
                   WHERE c.nameKey IN ('espanhol','geral') AND w.answerKey='mesa' AND w.active=1"""), [(2,)])
            requested = {
                "casa","castelo","torre","ponte","portal","caverna","mina","vila","barco","foguete","estatua","labirinto",
                "creeper","zumbi","esqueleto","enderman","dragao","porco","vaca","lobo","aranha","aldeao",
                "espada","picareta","arco","bau","tocha","cama","pocao","armadura","tnt","balde",
                "vulcao","ilha","deserto","floresta","neve","arco iris","eclipse","praia"}
            active = {row[0] for row in await db.query(
                """SELECT w.answerKey FROM words w JOIN categories c ON c.id=w.category
                   WHERE c.nameKey='minecraft' AND w.active""")}
            self.assertTrue(requested <= active, requested - active)
            current = await Sessions(db).create()
            await db.write(lambda c: c.execute(
                "INSERT INTO room_members(room,principal,joinedAt) VALUES(1,?,0)", (current.principal,)).rowcount)
        async with Database(self.path) as db:
            self.assertEqual(await db.query("SELECT count(*) FROM rooms"), [(26,)])
            self.assertEqual(await db.query("SELECT reason FROM room_members"), [("restart",)])
            self.assertEqual((await Sessions(db).lookup(current.secret)).id, current.id)

    async def test_constraints_and_rollback(self):
        async with Database(self.path) as db:
            def invalid(c):
                c.execute("INSERT INTO principals(kind,createdAt) VALUES('anon',1)")
                c.execute("INSERT INTO room_categories VALUES(1,99999)")
            with self.assertRaises(sqlite3.IntegrityError):
                await db.write(invalid)
            self.assertEqual(await db.query("SELECT count(*) FROM principals WHERE nickKey!='sistema'"), [(0,)])
            with self.assertRaises(sqlite3.IntegrityError):
                await db.write(lambda c: c.execute("UPDATE rooms SET capacity=1"))
            self.assertFalse(await db.query("PRAGMA foreign_key_check"))

    async def test_upgrade_existing_database(self):
        old = self.path.parent / "v1"
        old.mkdir()
        for name in ("001.sql","001.txt"):
            shutil.copyfile(MIGRATIONS/name,old/name)
        with closing(connect(self.path)) as db:
            migrate(db,None,old)
            db.execute("UPDATE rooms SET name='Sala anterior' WHERE id=1")
            db.execute("INSERT INTO principals(kind,createdAt) VALUES('anon',42)")
        async with Database(self.path) as db:
            self.assertEqual(await db.query("SELECT name FROM rooms WHERE id=1"),[('Sala anterior',)])
            self.assertEqual(await db.query("SELECT createdAt FROM principals WHERE coalesce(nickKey,'')!='sistema'"),[(42,)])
            self.assertEqual(await db.query("SELECT nick FROM principals WHERE nickKey='sistema'"),[('SISTEMA',)])
            groups = await db.query("SELECT count(*) FROM words GROUP BY category,difficulty")
            self.assertEqual(sorted(groups),[(10,)]*77+[(39,)])
            self.assertFalse(await db.query("PRAGMA foreign_key_check"))
        backups = list((self.path.parent/"backups").glob("*.sqlite3"))
        versions = set()
        for backup in backups:
            with closing(connect(backup, True)) as old_db:
                versions.add(old_db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0])
        self.assertEqual(versions, {1, 2, 3, 4})

    async def test_serial_writes_and_lock(self):
        async with Database(self.path) as db:
            with self.assertRaises(OSError):
                async with Database(self.path):
                    self.fail("segunda instância")
            await asyncio.gather(*(db.write(lambda c: c.execute(
                "UPDATE rooms SET revision=revision+1 WHERE id=1").rowcount) for _ in range(50)))
            self.assertEqual(await db.query("SELECT revision FROM rooms WHERE id=1"), [(51,)])

    def test_bad_migration_and_checksum(self):
        directory = self.path.parent / "migrations"
        shutil.copytree(MIGRATIONS, directory)
        backups = []
        with closing(connect(self.path)) as db:
            migrate(db, lambda: None, directory)
            (directory / "006.sql").write_text("CREATE TABLE bad(id INTEGER); INVALID;", encoding="utf8")
            with self.assertRaises(sqlite3.Error):
                migrate(db, lambda: backups.append(True), directory)
            self.assertEqual(backups, [True])
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='bad'").fetchone())
            (directory / "001.sql").write_text("SELECT 1;", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Checksum"):
                migrate(db, None, directory)

    async def test_backup_restore(self):
        target = self.path.with_name("restored.db")
        async with Database(self.path) as db:
            await db.write(lambda c: c.execute("UPDATE rooms SET revision=42 WHERE id=1").rowcount)
            snapshot = await db.backup()
            await db.write(lambda c: c.execute("UPDATE rooms SET revision=43 WHERE id=1").rowcount)
        restore(snapshot, target)
        with self.assertRaises(FileExistsError):
            restore(snapshot, target)
        async with Database(target) as db:
            self.assertEqual(await db.query("SELECT revision FROM rooms WHERE id=1"), [(42,)])
            await db.write(verify)

    async def test_password(self):
        p = Passwords()
        hashed = await p.hash("teste-local-unico")
        self.assertTrue(hashed.startswith("$argon2id$"))
        self.assertNotEqual(hashed, await p.hash("teste-local-unico"))
        self.assertTrue(await p.verify(hashed, "teste-local-unico"))
        self.assertFalse(await p.verify(hashed, "incorreta"))
        self.assertFalse(await p.verify("invalido", "incorreta"))

    async def test_sessions(self):
        async with Database(self.path) as db:
            stamp = 1
            service = Sessions(db, lambda: stamp)
            a, b = await service.create(), await service.create()
            self.assertNotEqual(a.secret, b.secret)
            stored = await db.query("SELECT digest,csrfDigest FROM user_sessions WHERE id=?", (a.id,))
            self.assertEqual([len(x) for x in stored[0]], [32, 32])
            self.assertNotIn(a.secret, repr(stored))
            self.assertEqual(await service.lookup(a.secret, a.csrf), a)
            self.assertIsNone(await service.lookup(a.secret, b.csrf))
            await service.revoke(a)
            self.assertIsNone(await service.lookup(a.secret))
            stamp += 2 * HOUR
            self.assertIsNone(await service.lookup(b.secret))
            c = await service.create()
            stamp = c.expires
            self.assertIsNone(await service.lookup(c.secret))
