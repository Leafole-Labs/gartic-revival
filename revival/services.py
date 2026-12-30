import asyncio
from collections import defaultdict

from aiohttp import web

from .auth import Passwords, Sessions
from .config import Settings
from .database import Database
from .util import now


class Services:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.db = Database(settings.db)
        self.sessions = Sessions(self.db)
        self.passwords = Passwords()
        self.clients = defaultdict(set)
        self.limits = {}
        self.games = {}
        self.admission = asyncio.Lock()

    async def revoke_connections(self, uid):
        for sid, in await self.db.query("SELECT id FROM user_sessions WHERE principal=? AND revokedAt IS NOT NULL", (uid,)):
            await self.disconnect(sid)

    async def disconnect(self, sid, code=1008):
        sockets = tuple(self.clients.get(sid, ()))
        await asyncio.gather(*(ws.close(code=code) for ws in sockets))
        if code != 1008:
            return
        for uid, key in await self.db.query("SELECT principal,digest FROM user_sessions WHERE id=?", (sid,)):
            for match in list(self.games.values()):
                if uid not in match.players:
                    continue
                async with match.lock:
                    player = match.players.get(uid)
                    if player and player.session_key == key and not match.pending:
                        await match.remove(uid, "leave")

    async def cleanup(self):
        stamp = now()
        self.limits = {k:q for k,q in self.limits.items() if q and q[-1]>stamp-3600000}

        def purge(db):
            expired = db.execute("SELECT digest,expiresAt FROM account_tokens WHERE expiresAt<=? OR consumedAt IS NOT NULL",
                                 (stamp,)).fetchall()
            db.execute("DELETE FROM request_receipts WHERE expiresAt<=?", (stamp,))
            db.execute("DELETE FROM account_tokens WHERE expiresAt<=?", (stamp,))
            db.execute("DELETE FROM user_sessions WHERE expiresAt<=? OR revokedAt IS NOT NULL", (stamp,))
            db.execute("""DELETE FROM principals WHERE kind='anon' AND
                NOT EXISTS(SELECT 1 FROM room_members WHERE principal=principals.id)
                AND NOT EXISTS(SELECT 1 FROM room_blocks WHERE principal=principals.id) AND
                NOT EXISTS(SELECT 1 FROM user_sessions WHERE principal=principals.id)
                AND NOT EXISTS(SELECT 1 FROM request_receipts WHERE principal=principals.id)""")
            db.execute("""DELETE FROM messages WHERE createdAt<? AND
                NOT EXISTS(SELECT 1 FROM cases WHERE message=messages.id)""",(stamp-2592000000,))
            db.execute("DELETE FROM guesses WHERE correct=0 AND receivedAt<?",(stamp-2592000000,))
            return expired

        expired = await self.db.write(purge)
        if expired:
            from .accounts import mailbox
            for digest,until in expired:
                (mailbox(self)/f"{until}-{digest.hex()}.txt").unlink(missing_ok=True)


SERVICES = web.AppKey("services", Services)
