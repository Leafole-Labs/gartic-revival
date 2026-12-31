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
        self.social_clients = defaultdict(set)
        self.limits = {}
        self.games = {}
        self.admission = asyncio.Lock()

    async def has_admin(self):
        rows = await self.db.query("SELECT 1 FROM users WHERE role='moderator' LIMIT 1")
        return bool(rows)

    async def require_setup(self):
        from .api import Invalid
        if not await self.has_admin():
            raise Invalid("Configuração inicial pendente.", 503)

    async def online_users(self):
        sids = [sid for sid, sockets in list(self.clients.items()) if sockets]
        if not sids:
            return set()
        marks = ",".join("?" for _ in sids)
        rows = await self.db.query(f"""SELECT DISTINCT principal FROM user_sessions
            WHERE id IN ({marks}) AND revokedAt IS NULL AND expiresAt>?""", (*sids, now()))
        return {row[0] for row in rows}

    async def is_online(self, uid):
        return uid in await self.online_users()

    async def social_broadcast(self, uid, payload):
        rows = await self.db.query("""SELECT id FROM user_sessions
            WHERE principal=? AND revokedAt IS NULL AND expiresAt>?""", (uid, now()))
        sockets = [ws for sid, in rows for ws in tuple(self.social_clients.get(sid, ()))]
        if not sockets:
            return
        async def send(ws):
            try:
                await asyncio.wait_for(ws.send_json(payload), 1)
            except Exception:
                pass
        await asyncio.gather(*(send(ws) for ws in sockets))

    async def notify_social(self, uid, kind, **fields):
        await self.social_broadcast(uid, {"type": "social", "kind": kind, "at": now(), **fields})

    async def notify_presence(self, uid):
        rows = await self.db.query("""SELECT CASE WHEN lowUser=? THEN highUser ELSE lowUser END friend
            FROM friendships WHERE (lowUser=? OR highUser=?) AND state='accepted'""", (uid, uid, uid))
        friends = [row[0] for row in rows]
        if friends:
            payload = {"type": "social", "kind": "presence", "userId": uid, "at": now()}
            await asyncio.gather(*(self.social_broadcast(friend, payload) for friend in friends))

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
            db.execute("UPDATE users SET status='active',until=NULL WHERE status='suspended' AND until<=? AND verifiedAt IS NOT NULL", (stamp,))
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
