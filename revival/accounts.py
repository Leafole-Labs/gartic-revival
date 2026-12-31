import asyncio
import base64
import io
import os
import re

from aiohttp import web
from PIL import Image

from . import mailer, system
from .api import Invalid, endpoint, limit, nick, require, text
from .auth import HOUR, digest, token
from .config import private_path
from .routes import session_response
from .util import log, now


def email(value):
    value = text(value, 50).lower()
    require(re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', value), "E-mail inválido")
    return value


def password(data):
    value = data.get('password')
    text(value, 128, 12)
    require(value == data.get('confirmPassword'), "Senhas diferentes")
    return value


def mailbox(service):
    return private_path(service.settings.mailbox)


def deliver(service, address, purpose, raw, expires):
    folder = mailbox(service)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / f"{expires}-{digest(raw).hex()}.txt"
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf8") as f:
        f.write(f"{address}\n{service.settings.origin}/#{purpose}={raw}\n")


def issue(db, uid, purpose, raw, expires):
    db.execute("UPDATE account_tokens SET consumedAt=? WHERE user=? AND purpose=? AND consumedAt IS NULL",
               (now(), uid, purpose))
    db.execute("INSERT INTO account_tokens(user,purpose,digest,createdAt,expiresAt) VALUES(?,?,?,?,?)",
               (uid, purpose, digest(raw), now(), expires))


@endpoint("GET", "/availability")
async def available(c, d):
    login = nick(d.get("nick"))
    if system.is_reserved_nick(login):
        return {"available": False}
    return {"available": not await c.rows("SELECT 1 FROM principals WHERE nickKey=?", login.lower())}


@endpoint("POST", "/users")
async def register(c, d):
    limit(c.s, ("register", c.ip), 10, 3600)
    name, login, address = text(d.get("name"), 40), nick(d.get("nick")), email(d.get("email"))
    require(not system.is_reserved_nick(login), "Este nick é reservado.", 409)
    require(address != system.EMAIL, "Este e-mail é reservado.", 409)
    require(d.get("accepted") is True and email(d.get("confirmEmail")) == address)
    hashed = await c.s.passwords.hash(password(d))
    avatar = None
    if d.get("avatar"):
        require(isinstance(d["avatar"], str))
        avatar = await asyncio.to_thread(image, base64.b64decode(d["avatar"], validate=True))
    def create(db):
        stamp = now()
        uid = db.execute("INSERT INTO principals(kind,nick,nickKey,createdAt) VALUES('user',?,?,?)",
                         (login, login.lower(), stamp)).lastrowid
        db.execute("""INSERT INTO users(id,name,email,emailKey,passwordHash,role,status,acceptedAt,
                   policyVersion,revision,avatar,verifiedAt) VALUES(?,?,?,?,?,'user','active',?,'1',1,?,?)""",
                   (uid, name, address, address, hashed, stamp, avatar, stamp))
        db.execute("""INSERT INTO user_privacy(user,showOnline,showRoom,friendRequests,directMessages,
                   showActivity,showPosts,updatedAt) VALUES(?,1,1,'everyone','everyone',1,1,?)""",
                   (uid, stamp))

    await c.db.write(create)
    return {"active": True}


@endpoint("POST", "/resets")
@endpoint("POST", "/confirmations/resend")
async def request_link(c, d):
    address = email(d.get("email"))
    reset = c.request.path.endswith("resets")
    limit(c.s, ("links", c.ip), 12, 3600)
    limit(c.s, ("link", address), 3, 3600)
    purpose = "reset" if reset else "verify"
    users = await c.rows("""SELECT u.id FROM users u JOIN principals p ON p.id=u.id
        WHERE u.emailKey=? AND u.status=? AND p.nickKey!=?""", address,
                         "active" if reset else "pending", system.NICK_KEY)
    delivery = "email" if c.s.settings.email_enabled else "local"
    if users:
        uid = users[0]["id"]
        raw, expires = token(), now() + (HOUR//2 if reset else 24*HOUR)
        if delivery == "email":
            await c.db.write(lambda db: issue(db, uid, purpose, raw, expires))
            try:
                await asyncio.to_thread(mailer.send_link, c.s.settings, address,
                                        purpose, raw, expires)
            except Exception as exc:
                await c.db.write(lambda db: db.execute(
                    "UPDATE account_tokens SET consumedAt=? WHERE digest=? AND purpose=? "
                    "AND consumedAt IS NULL", (now(), digest(raw), purpose)).rowcount)
                log("email_failed", kind=type(exc).__name__)
                raise Invalid("Envio de e-mail indisponível. Tente novamente.", 503) from exc
        else:
            def send(db):
                issue(db, uid, purpose, raw, expires)
                deliver(c.s, address, purpose, raw, expires)
            await c.db.write(send)
    return {"delivery": delivery}


@endpoint("POST", "/confirmations")
@endpoint("POST", "/resets/confirm")
async def confirm(c, d):
    limit(c.s, ("confirm", c.ip), 20, 600)
    raw = text(d.get("token"), 43, 43)
    reset = c.request.path.endswith("/confirm")
    hashed = await c.s.passwords.hash(password(d)) if reset else None

    def consume(db):
        record = db.execute("""UPDATE account_tokens SET consumedAt=? WHERE digest=? AND purpose=?
            AND consumedAt IS NULL AND expiresAt>? RETURNING user,expiresAt""",
                            (now(), digest(raw), "reset" if reset else "verify", now())).fetchone()
        require(record, "Link inválido ou expirado")
        uid, expires = record
        if reset:
            db.execute("UPDATE users SET passwordHash=?,revision=revision+1 WHERE id=?", (hashed, uid))
            db.execute("UPDATE user_sessions SET revokedAt=? WHERE principal=?", (now(), uid))
        else:
            db.execute("UPDATE users SET status='active',verifiedAt=? WHERE id=? AND status='pending'", (now(), uid))
        return uid, expires

    uid, expires = await c.db.write(consume)
    if reset:
        await c.s.revoke_connections(uid)
    (mailbox(c.s) / f"{expires}-{digest(raw).hex()}.txt").unlink(missing_ok=True)


@endpoint("POST", "/sessions")
async def login(c, d):
    login = nick(d.get("nick")).lower()
    text(d.get("password"), 128)
    require(login != system.NICK_KEY, "Credenciais inválidas", 401)
    limit(c.s, ("login", c.ip), 30, 600)
    key = ("loginNick", login)
    limit(c.s, key, 5, 600)
    rows = await c.rows("""SELECT u.id,passwordHash,status,until FROM users u
        JOIN principals p ON p.id=u.id WHERE nickKey=?""", login)
    require(rows and await c.s.passwords.verify(rows[0]["passwordHash"], d['password']), "Credenciais inválidas", 401)
    status = rows[0]["status"]
    if status == "suspended" and rows[0]["until"] is not None and rows[0]["until"] <= now():
        await c.db.write(lambda db: db.execute(
            "UPDATE users SET status='active',until=NULL WHERE id=? AND status='suspended'",
            (rows[0]["id"],)).rowcount)
        status = "active"
    require(status in ("active", "pending"), "Conta desativada ou suspensa.", 403)
    c.s.limits.pop(key, None)
    if status == "pending":
        # Contas antigas pendentes passam a ser ativadas no primeiro login,
        # sem depender de confirmação por e-mail.
        stamp = now()
        await c.db.write(lambda db: (
            db.execute("UPDATE users SET status='active',verifiedAt=coalesce(verifiedAt,?) "
                       "WHERE id=? AND status='pending'", (stamp, rows[0]["id"])),
            db.execute("UPDATE account_tokens SET consumedAt=? WHERE user=? AND purpose='verify' "
                       "AND consumedAt IS NULL", (stamp, rows[0]["id"]))))
    await c.s.sessions.revoke(c.session)
    await c.s.disconnect(c.session.id)
    new = await c.s.sessions.create(rows[0]["id"], rows[0]["passwordHash"])
    return session_response(c.s, new)


def image(raw):
    require(0 < len(raw) <= 2097152)
    try:
        with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "GIF"]) as im:
            require(im.width * im.height <= 4000000)
            im.thumbnail((256, 256))
            cleaned = im.convert("RGBA")
            cleaned.info.clear()
            buf = io.BytesIO()
            cleaned.save(buf, "PNG")
            return buf.getvalue()
    except (OSError, Image.DecompressionBombError, SyntaxError, EOFError) as exc:
        raise Invalid("Imagem inválida") from exc


@endpoint("POST", "/me/avatar", "user")
async def avatar(c, raw):
    limit(c.s, ("avatar", c.uid), 5, 60)
    png = await asyncio.to_thread(image, raw)
    await c.execute("UPDATE users SET avatar=?,revision=revision+1 WHERE id=?", png, c.uid)


@endpoint("GET", "/users/{login}/avatar")
async def picture(c, d, login):
    row = await c.one("""SELECT avatar FROM users JOIN principals USING(id)
        WHERE nickKey=? AND status='active' AND avatar IS NOT NULL""", nick(login).lower())
    return web.Response(body=row["avatar"], content_type="image/png")


@endpoint("PATCH", "/me", "user")
async def edit(c, d):
    limit(c.s, ("edit", c.uid), 5, 600)
    row = await c.one("SELECT passwordHash FROM users WHERE id=?", c.uid)
    text(d.get("current"), 128)
    require(await c.s.passwords.verify(row["passwordHash"], d["current"]), "Senha inválida", 403)
    hashed = await c.s.passwords.hash(password(d)) if d.get("password") else None
    name = text(d.get("name"), 40)

    def update(db):
        require(db.execute("""UPDATE users SET name=?,passwordHash=coalesce(?,passwordHash),
            revision=revision+1 WHERE id=? AND passwordHash=?""", (name, hashed, c.uid, row["passwordHash"])).rowcount)
        if hashed:
            db.execute("UPDATE user_sessions SET revokedAt=? WHERE principal=?", (now(), c.uid))
            db.execute("UPDATE account_tokens SET consumedAt=? WHERE user=?", (now(), c.uid))
    await c.db.write(update)
    if hashed:
        await c.s.revoke_connections(c.uid)
