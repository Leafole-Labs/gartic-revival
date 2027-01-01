import asyncio
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from .migrate import migrate, verify
from .config import private_path
from .util import now


def connect(path, readonly=False):
    db = sqlite3.connect(path.as_uri() + ("?mode=ro" if readonly else ""), uri=True,
                         isolation_level=None, timeout=3)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        if not readonly and db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
            raise RuntimeError("WAL indisponível")
        return db
    except BaseException:
        db.close()
        raise


def copy_verified(source, target):
    target = private_path(target)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.close(os.open(target,os.O_CREAT | os.O_EXCL | os.O_WRONLY,0o600))
    try:
        with closing(connect(target)) as dest:
            source.backup(dest)
            verify(dest)
            dest.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except BaseException:
        for suffix in ("", "-wal", "-shm"):
            Path(str(target)+suffix).unlink(missing_ok=True)
        raise
    return target


def backup_file(source):
    source = source.resolve()
    with closing(connect(source, True)) as db:
        if not db.execute("SELECT version FROM schema_migrations").fetchone():
            raise ValueError("Banco sem migrações")
        return copy_verified(db, backup_path(source))


def backup_path(source):
    return source.parent / "backups" / f"{source.stem}-{now()}-{uuid4().hex}.sqlite3"


def restore(source, target):
    with closing(connect(Path(source).resolve(), True)) as db:
        verify(db)
        if not db.execute("SELECT version FROM schema_migrations").fetchone():
            raise ValueError("Backup inválido")
        return copy_verified(db, Path(target).resolve())


def lock_instance(handle):
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


class Database:
    def __init__(self, path):
        self.path = path.resolve()
        self.writer = ThreadPoolExecutor(1, "sqlite-write")
        self.readers = ThreadPoolExecutor(2, "sqlite-read")
        self.slots = asyncio.Semaphore(256)
        self.db = self.lock = None

    def _open(self):
        if sqlite3.sqlite_version_info < (3, 37):
            raise RuntimeError("SQLite 3.37+ obrigatório")
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not self.path.exists():
            os.close(os.open(self.path,os.O_CREAT | os.O_EXCL | os.O_WRONLY,0o600))
        self.lock = Path(str(self.path) + ".lock").open("a+b")
        self.lock.seek(0)
        lock_instance(self.lock)
        self.db = connect(self.path)
        migrate(self.db, self._backup)
        stamp = now()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("UPDATE room_members SET leftAt=max(?,joinedAt), reason='restart' WHERE leftAt IS NULL", (stamp,))
            self.db.execute("UPDATE game_rounds SET state='cancelled',reason='abort',endedAt=? WHERE state='open'", (stamp,))
            self.db.execute("UPDATE games SET state='interrupted',endedAt=? WHERE state='running'", (stamp,))
            self.db.execute("UPDATE principals SET kind='anon',nick=NULL,nickKey=NULL WHERE kind='guest'")
            self.db.execute("""INSERT OR IGNORE INTO replays(round,game,author,visibility,state,
                durationMs,eventCount,createdAt,updatedAt)
                SELECT gr.id,gr.game,gr.artist,'private','interrupted',0,0,?,?
                FROM game_rounds gr WHERE gr.state='cancelled' AND gr.reason='abort'
                AND NOT EXISTS(SELECT 1 FROM replays r WHERE r.round=gr.id)""", (stamp, stamp))

    async def __aenter__(self):
        try:
            await asyncio.get_running_loop().run_in_executor(self.writer, self._open)
            return self
        except BaseException:
            await self.__aexit__(None, None, None)
            raise

    def _close(self):
        try:
            if self.db:
                self.db.close()
        finally:
            if self.lock:
                self.lock.close()

    async def __aexit__(self, *args):
        await asyncio.to_thread(self.readers.shutdown)
        await asyncio.get_running_loop().run_in_executor(self.writer, self._close)
        self.writer.shutdown()

    def _transaction(self, fn):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return fn(self.db)

    async def write(self, fn):
        async with self.slots:
            return await asyncio.get_running_loop().run_in_executor(self.writer, self._transaction, fn)

    def _query(self, sql, params):
        with closing(connect(self.path, True)) as db:
            return db.execute(sql, params).fetchall()

    async def query(self, sql, params=()):
        return await asyncio.get_running_loop().run_in_executor(self.readers, self._query, sql, params)

    async def records(self, sql, params=()):
        def read():
            with closing(connect(self.path, True)) as db:
                db.row_factory = sqlite3.Row
                return db.execute(sql, params).fetchall()
        return await asyncio.get_running_loop().run_in_executor(self.readers, read)

    def _backup(self):
        return copy_verified(self.db, backup_path(self.path))

    async def backup(self):
        return await asyncio.get_running_loop().run_in_executor(self.writer, self._backup)

    def _replace_from(self, source):
        source = Path(source).resolve()
        if source == self.path:
            raise ValueError("Origem igual ao banco ativo")
        with closing(connect(source, True)) as src:
            src.backup(self.db)
        self.db.execute("PRAGMA foreign_keys=ON")
        verify(self.db)

    async def restore_from(self, source):
        await asyncio.get_running_loop().run_in_executor(self.writer, self._replace_from, source)
