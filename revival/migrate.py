import hashlib
import secrets
import unicodedata
from pathlib import Path

from .util import now

MIGRATIONS = Path(__file__).with_name("migrations")


def key(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.lower())
                   if not unicodedata.combining(c))


def seed(db, catalog):
    lines = catalog.splitlines()
    if len(lines) != 26:
        raise ValueError("Catálogo incompleto")
    for line in lines:
        name, terms = line.split("|")
        words = terms.split()
        if len(set(map(key, words))) < 10:
            raise ValueError("Tema insuficiente")
        category = db.execute("INSERT INTO categories(name,nameKey,active) VALUES(?,?,1)",
                              (name, key(name))).lastrowid
        db.executemany("""INSERT INTO words(category,term,answerKey,difficulty,active)
                          VALUES(?,?,?,1,1)""", [(category, w, key(w)) for w in words])
        room = db.execute("""INSERT INTO rooms(publicKey,name,nameKey,kind,visibility,capacity,
            target,drawSec,intervalSec,difficulty,toolkit,revision,createdAt)
            VALUES(?,?,?,'standard','public',8,100,90,10,0,'full',1,?)""",
                          (secrets.token_urlsafe(16), name, key(name), now())).lastrowid
        db.execute("INSERT INTO room_categories VALUES(?,?)", (room, category))


def verify(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Falha de integridade")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Chave estrangeira inválida")


def migrate(db, backup, directory=MIGRATIONS):
    exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='schema_migrations'").fetchone()
    history = db.execute("SELECT version,checksum FROM schema_migrations ORDER BY version").fetchall() if exists else []
    if not exists and db.execute("SELECT 1 FROM sqlite_master").fetchone():
        raise ValueError("Banco sem histórico conhecido")
    scripts = sorted(directory.glob("[0-9][0-9][0-9].sql"))
    if not scripts or len(history) > len(scripts):
        raise ValueError("Versão incompatível")
    for version, path in enumerate(scripts, 1):
        sql = path.read_text(encoding="utf8")
        catalog = path.with_suffix(".txt").read_text(encoding="utf8") if version == 1 else ""
        checksum = hashlib.sha256((sql + chr(0) + catalog).encode()).digest()
        if int(path.stem) != version:
            raise ValueError("Migração fora de ordem")
        if version <= len(history):
            if history[version-1] != (version, checksum):
                raise ValueError("Checksum incompatível")
            continue
        if version > 1:
            backup()
        with db:
            db.executescript("BEGIN IMMEDIATE;\n" + sql)
            if version == 1:
                seed(db, catalog)
            verify(db)
            db.execute("INSERT INTO schema_migrations VALUES(?,?,?)", (version, checksum, now()))
    verify(db)
