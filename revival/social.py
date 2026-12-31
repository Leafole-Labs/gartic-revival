"""Amizades, presença, bloqueios, privacidade e mensagens privadas do Re:Art."""
from . import achievements, system
from .api import Invalid, endpoint, integer, limit, nick, require, text
from .util import now

PRIVACY_DEFAULTS = {
    "showOnline": True, "showRoom": True, "friendRequests": "everyone",
    "directMessages": "everyone", "showActivity": True, "showPosts": True,
}
PRIVACY_OPTIONS = {
    "friendRequests": ("everyone", "friendsOfFriends", "nobody"),
    "directMessages": ("everyone", "friends", "nobody"),
}
PRIVACY_DESCRIPTIONS = {
    "showOnline": "Mostra seu status online/offline para outros usuários. Desligado, você aparece como offline.",
    "showRoom": "Permite que amigos vejam que você está em uma sala e usem Seguir / Entrar na sala. Salas privadas nunca expõem código ou nome.",
    "friendRequests": "Quem pode enviar solicitações de amizade: todos, apenas amigos em comum ou ninguém.",
    "directMessages": "Quem pode iniciar conversas privadas com você: todos, apenas amigos ou ninguém.",
    "showActivity": "Exibe ou oculta seu histórico recente de partidas no perfil para outras pessoas.",
    "showPosts": "Exibe ou oculta suas publicações no mural e no perfil para outras pessoas. Você sempre vê os seus próprios desenhos.",
}


def normalize_privacy(values=None):
    if values is None:
        return dict(PRIVACY_DEFAULTS)
    if isinstance(values, dict) or hasattr(values, "keys"):
        get = lambda key: values.get(key) if isinstance(values, dict) else values[key]
    else:
        # Linhas do escritor sqlite3 chegam como tupla na ordem da consulta.
        order = ("showOnline", "showRoom", "friendRequests", "directMessages", "showActivity", "showPosts")
        get = lambda key: values[order.index(key)]
    def flag(key, default=1):
        value = get(key)
        return bool(default if value is None else value)
    return {
        "showOnline": flag("showOnline"),
        "showRoom": flag("showRoom"),
        "friendRequests": get("friendRequests") or "everyone",
        "directMessages": get("directMessages") or "everyone",
        "showActivity": flag("showActivity"),
        "showPosts": flag("showPosts"),
    }


def privacy_from_conn(db, uid):
    row = db.execute("""SELECT showOnline,showRoom,friendRequests,directMessages,showActivity,showPosts
        FROM user_privacy WHERE user=?""", (uid,)).fetchone()
    return normalize_privacy(row if row is not None else None)


def blocked_between(db, a, b):
    return bool(db.execute("""SELECT 1 FROM blocks WHERE (blocker=? AND blocked=?) OR (blocker=? AND blocked=?)""",
                           (a, b, b, a)).fetchone())


def accepted_friends(db, uid):
    return {row[0] for row in db.execute("""SELECT CASE WHEN lowUser=? THEN highUser ELSE lowUser END
        FROM friendships WHERE (lowUser=? OR highUser=?) AND state='accepted'""", (uid, uid, uid))}


def pair(a, b):
    return (a, b) if a < b else (b, a)


async def privacy_for(c, uid):
    rows = await c.rows("""SELECT showOnline,showRoom,friendRequests,directMessages,showActivity,showPosts
        FROM user_privacy WHERE user=?""", uid)
    return normalize_privacy(rows[0] if rows else None)


async def active_rooms(c, uids):
    if not uids:
        return {}
    marks = ",".join("?" for _ in uids)
    rows = await c.rows(f"""SELECT rm.principal, r.id, r.publicKey, r.name, r.visibility, r.capacity,
        r.passwordHash IS NOT NULL protected,
        (SELECT count(*) FROM room_members x WHERE x.room=r.id AND x.leftAt IS NULL) occupied
        FROM room_members rm JOIN rooms r ON r.id=rm.room
        WHERE rm.principal IN ({marks}) AND rm.leftAt IS NULL AND r.archivedAt IS NULL
        ORDER BY rm.id DESC""", *uids)
    result = {}
    for row in rows:
        if row["principal"] in result:
            continue
        if row["visibility"] == "public":
            result[row["principal"]] = {
                "private": False, "code": row["publicKey"], "name": row["name"],
                "occupied": row["occupied"], "capacity": row["capacity"],
                "protected": bool(row["protected"]),
            }
        else:
            result[row["principal"]] = {"private": True}
    return result


async def get_target(c, d):
    if "id" in d:
        return integer(d.get("id"))
    if "nick" in d:
        rows = await c.rows("""SELECT u.id FROM users u JOIN principals p ON p.id=u.id
            WHERE p.nickKey=?""", nick(d.get("nick")).lower())
        require(rows, "Usuário indisponível.", 404)
        return rows[0]["id"]
    raise Invalid("Informe o usuário")


@endpoint("GET", "/social/counts", "user")
async def counts(c, d):
    unread = await c.one("SELECT count(*) n FROM direct_messages WHERE recipient=? AND readAt IS NULL", c.uid)
    incoming = await c.one("""SELECT count(*) n FROM friendships WHERE (lowUser=? OR highUser=?)
        AND state='pending' AND requester!=?""", c.uid, c.uid, c.uid)
    return {"unreadMessages": unread["n"], "incomingRequests": incoming["n"]}


@endpoint("GET", "/friends", "user")
async def friends(c, d):
    rows = await c.rows("""SELECT * FROM friendships WHERE (lowUser=? OR highUser=?)
        AND state IN ('pending','accepted')""", c.uid, c.uid)
    ids = {row["highUser"] if row["lowUser"] == c.uid else row["lowUser"] for row in rows}
    block_rows = await c.rows("SELECT blocker,blocked FROM blocks WHERE blocker=? OR blocked=?", c.uid, c.uid)
    blocked_any = set()
    for row in block_rows:
        blocked_any.add(row["blocked"] if row["blocker"] == c.uid else row["blocker"])
    users = {}
    if ids:
        marks = ",".join("?" for _ in ids)
        for row in await c.rows(f"""SELECT u.id,p.nick,u.avatar IS NOT NULL avatar,u.status,
            pr.showOnline,pr.showRoom,pr.friendRequests,pr.directMessages,pr.showActivity,pr.showPosts
            FROM users u JOIN principals p ON p.id=u.id LEFT JOIN user_privacy pr ON pr.user=u.id
            WHERE u.id IN ({marks})""", *ids):
            users[row["id"]] = row
    online = await c.s.online_users()
    rooms = await active_rooms(c, ids)
    result = {"friends": [], "incoming": [], "outgoing": [], "blocked": []}
    for relation in rows:
        other = relation["highUser"] if relation["lowUser"] == c.uid else relation["lowUser"]
        if other in blocked_any:
            continue
        user = users.get(other)
        if not user or user["status"] != "active":
            continue
        if relation["state"] == "pending":
            item = {"id": other, "nick": user["nick"], "createdAt": relation["createdAt"]}
            if relation["requester"] == c.uid:
                result["outgoing"].append(item)
            else:
                result["incoming"].append(item)
            continue
        privacy = normalize_privacy(user)
        is_online = privacy["showOnline"] and other in online
        room = rooms.get(other) if is_online and privacy["showRoom"] else None
        result["friends"].append({
            "id": other, "nick": user["nick"], "avatar": bool(user["avatar"]), "online": is_online,
            "room": room, "since": relation["updatedAt"],
        })
    result["friends"].sort(key=lambda item: item["nick"].lower())
    result["blocked"] = await c.rows("""SELECT b.blocked id,b.createdAt,p.nick
        FROM blocks b JOIN users u ON u.id=b.blocked JOIN principals p ON p.id=u.id
        WHERE b.blocker=? ORDER BY b.createdAt DESC""", c.uid)
    return result


@endpoint("GET", "/friends/search", "user")
async def search(c, d):
    q = d.get("q", "")
    require(isinstance(q, str) and 2 <= len(q.strip()) <= 30, "Digite ao menos dois caracteres.")
    rows = await c.rows("""SELECT u.id,p.nick FROM users u JOIN principals p ON p.id=u.id
        WHERE u.status='active' AND u.id!=? AND p.nickKey!=? AND instr(p.nickKey,?)>0
        AND NOT EXISTS(SELECT 1 FROM blocks b WHERE
            (b.blocker=? AND b.blocked=u.id) OR (b.blocker=u.id AND b.blocked=?))
        ORDER BY p.nickKey LIMIT 20""", c.uid, system.NICK_KEY, q.strip().lower(), c.uid, c.uid)
    relations = {}
    for row in await c.rows("""SELECT * FROM friendships WHERE (lowUser=? OR highUser=?)
        AND state IN ('pending','accepted')""", c.uid, c.uid):
        other = row["highUser"] if row["lowUser"] == c.uid else row["lowUser"]
        if row["state"] == "accepted":
            relations[other] = "friend"
        elif row["requester"] == c.uid:
            relations[other] = "outgoing"
        else:
            relations[other] = "incoming"
    for row in rows:
        row["relation"] = relations.get(row["id"], "none")
    return {"rows": rows, "hasMore": False}


@endpoint("POST", "/friends/requests", "user")
async def send_request(c, d):
    limit(c.s, ("friend-request", c.uid), 20, 3600)
    other = await get_target(c, d)
    require(other != c.uid, "Não é possível adicionar a si próprio.")
    low, high = pair(c.uid, other)

    def create(db):
        target = db.execute("SELECT status FROM users WHERE id=?", (other,)).fetchone()
        require(target and target[0] == "active", "Usuário indisponível.", 404)
        require(not system.is_system_db(db, other), "Esta conta é reservada do sistema.", 403)
        require(not blocked_between(db, c.uid, other), "Solicitação indisponível.", 403)
        privacy = privacy_from_conn(db, other)
        if privacy["friendRequests"] == "nobody":
            raise Invalid("Este usuário não aceita solicitações de amizade.", 403)
        if privacy["friendRequests"] == "friendsOfFriends":
            require(bool(accepted_friends(db, c.uid) & accepted_friends(db, other)),
                    "Este usuário só aceita solicitações de amigos em comum.", 403)
        row = db.execute("""SELECT id,state,requester FROM friendships WHERE lowUser=? AND highUser=?""",
                         (low, high)).fetchone()
        stamp = now()
        if row:
            fid, state, requester = row
            if state == "accepted":
                raise Invalid("Vocês já são amigos.", 409)
            if state == "pending":
                if requester == c.uid:
                    raise Invalid("Solicitação já enviada.", 409)
                raise Invalid("Há uma solicitação pendente para você responder.", 409)
            db.execute("UPDATE friendships SET state='pending',requester=?,updatedAt=? WHERE id=?",
                       (c.uid, stamp, fid))
        else:
            db.execute("""INSERT INTO friendships(lowUser,highUser,requester,state,createdAt,updatedAt)
                VALUES(?,?,?,'pending',?,?)""", (low, high, c.uid, stamp, stamp))
    await c.db.write(create)
    await c.s.notify_social(other, "friends")
    return {"state": "pending", "user": other}


@endpoint("POST", "/friends/requests/{number}/accept", "user")
async def accept(c, d, number):
    other = integer(number)
    low, high = pair(c.uid, other)

    def update(db):
        require(not blocked_between(db, c.uid, other), "Solicitação indisponível.", 403)
        row = db.execute("SELECT state,requester FROM friendships WHERE lowUser=? AND highUser=?",
                         (low, high)).fetchone()
        require(row and row[0] == "pending" and row[1] == other, "Solicitação não encontrada.", 404)
        db.execute("UPDATE friendships SET state='accepted',updatedAt=? WHERE lowUser=? AND highUser=?",
                   (now(), low, high))
    await c.db.write(update)
    await achievements.evaluate(c.s, [c.uid, other])
    await c.s.notify_social(other, "friends")
    await c.s.notify_social(c.uid, "friends")
    await c.s.notify_presence(c.uid)
    return {"state": "accepted", "user": other}


@endpoint("POST", "/friends/requests/{number}/decline", "user")
async def decline(c, d, number):
    other = integer(number)
    low, high = pair(c.uid, other)

    def update(db):
        row = db.execute("SELECT state,requester FROM friendships WHERE lowUser=? AND highUser=?",
                         (low, high)).fetchone()
        require(row and row[0] == "pending" and row[1] == other, "Solicitação não encontrada.", 404)
        db.execute("UPDATE friendships SET state='declined',updatedAt=? WHERE lowUser=? AND highUser=?",
                   (now(), low, high))
    await c.db.write(update)
    return {"state": "declined", "user": other}


@endpoint("DELETE", "/friends/requests/{number}", "user")
async def cancel_request(c, d, number):
    other = integer(number)
    low, high = pair(c.uid, other)
    changed = await c.execute("""UPDATE friendships SET state='declined',updatedAt=?
        WHERE lowUser=? AND highUser=? AND requester=? AND state='pending'""", now(), low, high, c.uid)
    require(changed, "Solicitação não encontrada.", 404)
    return {"cancelled": True}


@endpoint("DELETE", "/friends/{number}", "user")
async def remove_friend(c, d, number):
    other = integer(number)
    low, high = pair(c.uid, other)
    changed = await c.execute("""DELETE FROM friendships WHERE lowUser=? AND highUser=? AND state='accepted'""",
                              low, high)
    require(changed, "Amizade não encontrada.", 404)
    await c.s.notify_social(other, "friends")
    return {"removed": True}


@endpoint("GET", "/blocks", "user")
async def blocks(c, d):
    return {"rows": await c.rows("""SELECT b.blocked id,b.createdAt,p.nick
        FROM blocks b JOIN users u ON u.id=b.blocked JOIN principals p ON p.id=u.id
        WHERE b.blocker=? ORDER BY b.createdAt DESC""", c.uid)}


@endpoint("POST", "/blocks", "user")
async def block(c, d):
    limit(c.s, ("block", c.uid), 40, 3600)
    other = await get_target(c, d)
    require(other != c.uid, "Não é possível bloquear a si próprio.")
    low, high = pair(c.uid, other)

    def store(db):
        require(db.execute("SELECT 1 FROM users WHERE id=?", (other,)).fetchone(),
                "Usuário indisponível.", 404)
        require(not system.is_system_db(db, other), "Esta conta é reservada do sistema.", 403)
        db.execute("INSERT OR IGNORE INTO blocks(blocker,blocked,createdAt) VALUES(?,?,?)",
                   (c.uid, other, now()))
        db.execute("DELETE FROM friendships WHERE lowUser=? AND highUser=?", (low, high))
        db.execute("""DELETE FROM post_likes WHERE
            (user=? AND post IN (SELECT p.id FROM mural_posts p JOIN drawings d ON d.id=p.drawing WHERE d.author=?))
            OR (user=? AND post IN (SELECT p.id FROM mural_posts p JOIN drawings d ON d.id=p.drawing WHERE d.author=?))""",
                   (other, c.uid, c.uid, other))
    await c.db.write(store)
    return {"blocked": True, "user": other}


@endpoint("DELETE", "/blocks/{number}", "user")
async def unblock(c, d, number):
    other = integer(number)
    changed = await c.execute("DELETE FROM blocks WHERE blocker=? AND blocked=?", c.uid, other)
    require(changed, "Bloqueio não encontrado.", 404)
    return {"blocked": False, "user": other}


@endpoint("GET", "/privacy", "user")
async def get_privacy(c, d):
    return await privacy_for(c, c.uid)


@endpoint("GET", "/privacy/options", "user")
async def privacy_options(c, d):
    return {"defaults": PRIVACY_DEFAULTS, "descriptions": PRIVACY_DESCRIPTIONS,
            "options": {key: list(values) for key, values in PRIVACY_OPTIONS.items()}}


@endpoint("PATCH", "/privacy", "user")
async def set_privacy(c, d):
    current = await privacy_for(c, c.uid)
    updates = {}
    for key, value in d.items():
        require(key in PRIVACY_DEFAULTS, "Campo de privacidade inválido.")
        if key in ("showOnline", "showRoom", "showActivity", "showPosts"):
            require(type(value) is bool, "Valor de privacidade inválido.")
            updates[key] = value
        else:
            require(isinstance(value, str) and value in PRIVACY_OPTIONS[key], "Valor de privacidade inválido.")
            updates[key] = value
    merged = {**current, **updates}
    def store(db):
        db.execute("""INSERT INTO user_privacy(user,showOnline,showRoom,friendRequests,directMessages,
            showActivity,showPosts,updatedAt) VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(user) DO UPDATE SET showOnline=excluded.showOnline,showRoom=excluded.showRoom,
            friendRequests=excluded.friendRequests,directMessages=excluded.directMessages,
            showActivity=excluded.showActivity,showPosts=excluded.showPosts,updatedAt=excluded.updatedAt""",
            (c.uid, int(merged["showOnline"]), int(merged["showRoom"]), merged["friendRequests"],
             merged["directMessages"], int(merged["showActivity"]), int(merged["showPosts"]), now()))
    await c.db.write(store)
    return merged


async def message_permission(c, other):
    rows = await c.rows("""SELECT u.status,pr.directMessages FROM users u
        LEFT JOIN user_privacy pr ON pr.user=u.id WHERE u.id=?""", other)
    if not rows or rows[0]["status"] != "active":
        return False, "Usuário indisponível."
    blocked = await c.rows("""SELECT 1 FROM blocks WHERE (blocker=? AND blocked=?) OR (blocker=? AND blocked=?)""",
                           c.uid, other, other, c.uid)
    if blocked:
        return False, "Não é possível enviar mensagem para este usuário."
    setting = rows[0]["directMessages"] or "everyone"
    if setting == "nobody":
        return False, "Este usuário não está recebendo mensagens."
    if setting == "friends":
        low, high = pair(c.uid, other)
        friends = await c.rows("""SELECT 1 FROM friendships WHERE lowUser=? AND highUser=? AND state='accepted'""",
                               low, high)
        if not friends:
            return False, "Este usuário só recebe mensagens de amigos."
    return True, None


@endpoint("GET", "/messages", "user")
async def conversations(c, d):
    rows = await c.rows("""WITH pairs AS (
            SELECT recipient AS other FROM direct_messages WHERE sender=?
            UNION SELECT sender AS other FROM direct_messages WHERE recipient=?
        ), latest AS (
            SELECT p.other, (SELECT dm.id FROM direct_messages dm
                WHERE (dm.sender=? AND dm.recipient=p.other) OR (dm.sender=p.other AND dm.recipient=?)
                ORDER BY dm.createdAt DESC, dm.id DESC LIMIT 1) last_id
            FROM pairs p
        )
        SELECT l.other user_id,p.nick,dm.id lastId,dm.body lastBody,dm.createdAt lastAt,
            CASE WHEN dm.sender=? THEN 1 ELSE 0 END lastSent,
            (SELECT count(*) FROM direct_messages un WHERE un.recipient=? AND un.sender=l.other
                AND un.readAt IS NULL) unread
        FROM latest l JOIN direct_messages dm ON dm.id=l.last_id
        JOIN users u ON u.id=l.other JOIN principals p ON p.id=u.id
        ORDER BY dm.createdAt DESC,dm.id DESC LIMIT 21 OFFSET ?""",
        c.uid, c.uid, c.uid, c.uid, c.uid, c.uid, 20 * (integer(d.get("page", 1), 1, 100000) - 1))
    for row in rows:
        row["lastSent"] = bool(row["lastSent"])
    unread = await c.one("SELECT count(*) n FROM direct_messages WHERE recipient=? AND readAt IS NULL", c.uid)
    return {"rows": rows[:20], "hasMore": len(rows) > 20, "unreadTotal": unread["n"]}


@endpoint("GET", "/messages/{number}", "user")
async def conversation(c, d, number):
    other = integer(number)
    require(other != c.uid, "Não é possível conversar consigo mesmo.")
    target = await c.rows("""SELECT u.id,p.nick FROM users u JOIN principals p ON p.id=u.id WHERE u.id=?""", other)
    require(target, "Conversa não encontrada.", 404)
    await c.execute("""UPDATE direct_messages SET readAt=? WHERE sender=? AND recipient=? AND readAt IS NULL""",
                    now(), other, c.uid)
    rows = await c.rows("""SELECT id,sender,recipient,body,createdAt,readAt FROM direct_messages
        WHERE (sender=? AND recipient=?) OR (sender=? AND recipient=?)
        ORDER BY createdAt DESC,id DESC LIMIT 21 OFFSET ?""",
        c.uid, other, other, c.uid, 20 * (integer(d.get("page", 1), 1, 100000) - 1))
    has_more = len(rows) > 20
    messages = [{
        "id": row["id"], "sender": row["sender"], "recipient": row["recipient"],
        "fromMe": row["sender"] == c.uid, "body": row["body"], "createdAt": row["createdAt"],
        "readAt": row["readAt"],
    } for row in reversed(rows[:20])]
    can_send, reason = await message_permission(c, other)
    unread = await c.one("SELECT count(*) n FROM direct_messages WHERE recipient=? AND readAt IS NULL", c.uid)
    return {"user": {"id": other, "nick": target[0]["nick"]}, "messages": messages,
            "hasMore": has_more, "page": integer(d.get("page", 1), 1, 100000),
            "canSend": can_send, "reason": reason, "unreadTotal": unread["n"]}


@endpoint("POST", "/messages/{number}", "user")
async def send_message(c, d, number):
    other = integer(number)
    require(other != c.uid, "Não é possível enviar mensagem para si próprio.")
    limit(c.s, ("dm", c.uid), 40, 10)
    body = text(d.get("body"), 1000)
    low, high = pair(c.uid, other)

    def store(db):
        target = db.execute("SELECT status FROM users WHERE id=?", (other,)).fetchone()
        require(target and target[0] == "active", "Usuário indisponível.", 404)
        require(not blocked_between(db, c.uid, other), "Não é possível enviar mensagem para este usuário.", 403)
        privacy = privacy_from_conn(db, other)
        if privacy["directMessages"] == "nobody":
            raise Invalid("Este usuário não está recebendo mensagens.", 403)
        if privacy["directMessages"] == "friends":
            friend = db.execute("""SELECT 1 FROM friendships WHERE lowUser=? AND highUser=? AND state='accepted'""",
                                (low, high)).fetchone()
            require(friend, "Este usuário só recebe mensagens de amigos.", 403)
        stamp = now()
        mid = db.execute("""INSERT INTO direct_messages(sender,recipient,body,createdAt)
            VALUES(?,?,?,?)""", (c.uid, other, body, stamp)).lastrowid
        return mid, stamp
    mid, stamp = await c.db.write(store)
    message = {"id": mid, "sender": c.uid, "senderNick": c.me["nick"], "recipient": other,
               "body": body, "createdAt": stamp}
    await c.s.notify_social(other, "message", message=message)
    return dict(message, fromMe=True)


@endpoint("POST", "/friends/{number}/follow", "user")
async def follow(c, d, number):
    other = integer(number)
    require(other != c.uid, "Não é possível seguir a si próprio.")
    limit(c.s, ("follow", c.uid), 60, 60)
    rows = await c.rows("""SELECT u.id,u.status,pr.showOnline,pr.showRoom FROM users u
        LEFT JOIN user_privacy pr ON pr.user=u.id WHERE u.id=?""", other)
    require(rows and rows[0]["status"] == "active", "Localização indisponível.", 404)
    privacy = normalize_privacy(rows[0])
    low, high = pair(c.uid, other)
    friend = await c.rows("""SELECT 1 FROM friendships WHERE lowUser=? AND highUser=? AND state='accepted'""",
                          low, high)
    require(friend, "Você só pode seguir amigos.", 403)
    blocked = await c.rows("""SELECT 1 FROM blocks WHERE (blocker=? AND blocked=?) OR (blocker=? AND blocked=?)""",
                           c.uid, other, other, c.uid)
    require(not blocked, "Localização indisponível.", 403)
    require(privacy["showOnline"] and privacy["showRoom"], "Localização indisponível.", 404)
    require(other in await c.s.online_users(), "Seu amigo está offline no momento.", 409)
    room_rows = await c.rows("""SELECT r.id,r.publicKey,r.visibility,r.passwordHash,r.capacity,r.archivedAt,
        (SELECT count(*) FROM room_members x WHERE x.room=r.id AND x.leftAt IS NULL) occupied
        FROM room_members rm JOIN rooms r ON r.id=rm.room
        WHERE rm.principal=? AND rm.leftAt IS NULL ORDER BY rm.id DESC LIMIT 1""", other)
    require(room_rows and room_rows[0]["archivedAt"] is None, "Seu amigo não está em uma sala.", 404)
    room = room_rows[0]
    require(room["occupied"] < room["capacity"], "A sala está cheia.", 409)
    banned = await c.rows("""SELECT 1 FROM room_blocks WHERE room=? AND principal=? AND until>?""",
                          room["id"], c.uid, now())
    require(not banned, "Entrada bloqueada nesta sala.", 403)
    already = await c.rows("""SELECT 1 FROM room_members WHERE principal=? AND leftAt IS NULL""", c.uid)
    require(not already, "Saia da sala anterior antes de entrar.", 409)
    if room["visibility"] != "public" or room["passwordHash"] is not None:
        password = d.get("password")
        require(isinstance(password, str) and 1 <= len(password) <= 128,
                "Esta sala é privada ou protegida por senha. Informe a senha para entrar.", 403)
        require(await c.s.passwords.verify(room["passwordHash"], password), "Senha da sala inválida.", 403)
    return {"publicKey": room["publicKey"], "protected": room["passwordHash"] is not None}
