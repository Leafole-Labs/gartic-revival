import asyncio
import hashlib
import secrets
from dataclasses import dataclass

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError

from .util import now

HOUR = 3600_000
HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1, type=Type.ID)


def token():
    return secrets.token_urlsafe(32)


def digest(value):
    return hashlib.sha256(value.encode()).digest()


class Passwords:
    def __init__(self):
        self.slots = asyncio.Semaphore(2)

    async def hash(self, password):
        async with self.slots:
            return await asyncio.to_thread(HASHER.hash, password)

    async def verify(self, hashed, password):
        if not hashed.startswith("$argon2id$"):
            return False
        async with self.slots:
            try:
                return await asyncio.to_thread(HASHER.verify, hashed, password)
            except (InvalidHashError, VerificationError):
                return False


@dataclass(frozen=True)
class Session:
    id: int
    principal: int
    secret: str
    csrf: str
    expires: int


class Sessions:
    def __init__(self, db, clock=now):
        self.db = db
        self.clock = clock

    async def create(self, principal=None, expected_hash=None):
        secret, csrf = token(), token()
        stamp = self.clock()
        expires = stamp + 7 * 24 * HOUR

        def issue(db):
            owner = principal
            if expected_hash and not db.execute(
                    "SELECT 1 FROM users WHERE id=? AND passwordHash=? AND status='active'",
                    (owner,expected_hash)).fetchone():
                raise ValueError("Credencial alterada")
            if owner is None:
                owner = db.execute("INSERT INTO principals(kind,createdAt) VALUES('anon',?)",
                                   (stamp,)).lastrowid
            sid = db.execute("""INSERT INTO user_sessions
                (principal,digest,csrfDigest,createdAt,lastSeenAt,expiresAt)
                VALUES(?,?,?,?,?,?)""",
                (owner, digest(secret), digest(csrf), stamp, stamp, expires)).lastrowid
            return Session(sid, owner, secret, csrf, expires)

        return await self.db.write(issue)

    async def lookup(self, secret, csrf=None, touch=True):
        if not secret or len(secret) != 43:
            return None
        stamp = self.clock()

        def check(db):
            row = db.execute("""SELECT s.id,s.principal,s.csrfDigest,s.expiresAt,s.lastSeenAt,p.kind
                FROM user_sessions s JOIN principals p ON p.id=s.principal
                LEFT JOIN users u ON u.id=p.id
                WHERE s.digest=? AND s.revokedAt IS NULL AND s.expiresAt>?
                AND p.retiredAt IS NULL AND (p.kind!='user' OR u.status IN ('active','pending'))""",
                             (digest(secret), stamp)).fetchone()
            if not row:
                return None
            sid, owner, expected, expires, seen, kind = row
            if stamp - seen >= (24 if kind == "user" else 2) * HOUR:
                return None
            if csrf is not None and not secrets.compare_digest(expected, digest(csrf)):
                return None
            if touch:
                db.execute("UPDATE user_sessions SET lastSeenAt=? WHERE id=?", (stamp, sid))
            return Session(sid, owner, secret, csrf or "", expires)

        return await self.db.write(check)

    async def revoke(self, session):
        await self.db.write(lambda db: db.execute(
            "UPDATE user_sessions SET revokedAt=? WHERE id=? AND revokedAt IS NULL",
            (self.clock(), session.id)).rowcount)
