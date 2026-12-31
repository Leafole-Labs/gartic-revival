"""Captura imutável e análise contextual de evidências de denúncias."""
import json

from .util import Invalid

CONTEXT_LIMIT = 2
TYPE_LABELS = {
    "directMessage": "Mensagem privada",
    "comment": "Comentário",
    "post": "Publicação",
    "roomMessage": "Mensagem de sala",
    "user": "Usuário",
    "room": "Sala",
    "unknown": "Conteúdo desconhecido",
}
STATUS_LABELS = {
    "available": "Disponível",
    "edited": "Editado",
    "deleted": "Excluído",
    "unavailable": "Indisponível",
}
KIND_FROM_FIELD = {
    "directMessage": "directMessage", "comment": "comment", "post": "post",
    "message": "roomMessage", "targetUser": "user", "room": "room",
}


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _parse(value):
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return None


def _nick(db, uid):
    if not uid:
        return None
    row = db.execute("SELECT nick FROM principals WHERE id=?", (uid,)).fetchone()
    return row[0] if row else None


def _dm_context(db, target_id, sender, recipient, sender_nick, recipient_nick, created):
    def query(condition, order, params):
        rows = db.execute(f"""SELECT dm.id,dm.sender,dm.recipient,dm.body,dm.createdAt,
                sp.nick,rp.nick FROM direct_messages dm
            JOIN principals sp ON sp.id=dm.sender JOIN principals rp ON rp.id=dm.recipient
            WHERE ((dm.sender=? AND dm.recipient=?) OR (dm.sender=? AND dm.recipient=?))
              AND {condition}
            ORDER BY dm.createdAt {order},dm.id {order} LIMIT ?""",
            (sender, recipient, recipient, sender, *params, CONTEXT_LIMIT)).fetchall()
        return rows
    previous = query("(dm.createdAt<? OR (dm.createdAt=? AND dm.id<?))", "DESC",
                     (created, created, target_id))
    following = query("(dm.createdAt>? OR (dm.createdAt=? AND dm.id>?))", "ASC",
                      (created, created, target_id))
    items = []
    for row in [*previous, (target_id, sender, recipient, None, created, sender_nick, recipient_nick), *following]:
        mid, s, r, body, at, sn, rn = row
        if mid == target_id:
            continue
        items.append({"id": mid, "body": body, "createdAt": at, "kind": "directMessage",
                      "senderId": s, "senderNick": sn, "recipientId": r, "recipientNick": rn,
                      "reported": False})
    return items


def _room_context(db, target_id, room, game, created, target_item):
    def query(condition, order, params):
        rows = db.execute(f"""SELECT m.id,m.principal,m.body,m.createdAt,p.nick
            FROM messages m JOIN principals p ON p.id=m.principal
            WHERE m.room=? AND m.game IS ? AND m.removedAt IS NULL AND {condition}
            ORDER BY m.createdAt {order},m.id {order} LIMIT ?""",
            (room, game, *params, CONTEXT_LIMIT)).fetchall()
        return rows
    previous = query("(m.createdAt<? OR (m.createdAt=? AND m.id<?))", "DESC",
                     (created, created, target_id))
    following = query("(m.createdAt>? OR (m.createdAt=? AND m.id>?))", "ASC",
                      (created, created, target_id))
    items = []
    for mid, principal, body, at, nick in [*previous, *following]:
        if mid == target_id:
            continue
        items.append({"id": mid, "body": body, "createdAt": at, "kind": "roomMessage",
                      "authorId": principal, "authorNick": nick, "reported": False})
    items.append(target_item)
    return sorted(items, key=lambda item: (item["createdAt"], item["id"]))


def _context_payload(kind, target_id, target_item, neighbors):
    items = [item for item in neighbors if item["id"] != target_id]
    items.append(dict(target_item, reported=True))
    items.sort(key=lambda item: (item["createdAt"], item["id"]))
    return {"version": 1, "subjectType": kind, "reportedId": target_id,
            "limit": CONTEXT_LIMIT, "items": items}


def capture_report(db, field, target, reporter, stamp):
    """Captura a cópia no instante da denúncia dentro da transação do caso."""
    if field == "directMessage":
        row = db.execute("""SELECT dm.id,dm.sender,dm.recipient,dm.body,dm.createdAt,
                sp.nick,rp.nick FROM direct_messages dm
            JOIN principals sp ON sp.id=dm.sender JOIN principals rp ON rp.id=dm.recipient
            WHERE dm.id=? AND (dm.sender=? OR dm.recipient=?)""",
            (target, reporter, reporter)).fetchone()
        if not row:
            raise Invalid("Mensagem privada não encontrada.", 404)
        mid, sender, recipient, body, created, snick, rnick = row
        other = recipient if sender == reporter else sender
        other_nick = rnick if sender == reporter else snick
        snapshot = {
            "version": 2, "subjectType": "directMessage", "subjectId": mid,
            "id": mid, "body": body, "sender": sender, "recipient": recipient,
            "senderId": sender, "recipientId": recipient, "senderNick": snick,
            "recipientNick": rnick, "createdAt": created, "publishedAt": created,
            "author": {"id": sender, "nick": snick}, "authorId": sender,
            "authorNick": snick, "capturedAt": stamp,
            "conversation": {"otherId": other, "otherNick": other_nick,
                             "participants": [
                                 {"id": sender, "nick": snick},
                                 {"id": recipient, "nick": rnick}]},
        }
        items = _dm_context(db, mid, sender, recipient, snick, rnick, created)
        items.append({"id": mid, "body": body, "createdAt": created, "kind": "directMessage",
                      "senderId": sender, "senderNick": snick, "recipientId": recipient,
                      "recipientNick": rnick, "reported": True})
        context = _context_payload("directMessage", mid, items[-1], items[:-1])
        return {"targetUser": other}, "directMessage", target, snapshot, sender, created, context

    if field == "comment":
        row = db.execute("""SELECT cm.id,cm.post,cm.author,cm.body,cm.createdAt,cm.removedAt,
                cp.nick,p.title,p.publishedAt,p.state,d.author,dp.nick
            FROM comments cm
            JOIN mural_posts p ON p.id=cm.post JOIN drawings d ON d.id=p.drawing
            JOIN users u ON u.id=cm.author JOIN principals cp ON cp.id=cm.author
            LEFT JOIN principals dp ON dp.id=d.author
            WHERE cm.id=? AND cm.removedAt IS NULL AND p.state='visible'
              AND d.removedAt IS NULL AND u.status='active'""", (target,)).fetchone()
        if not row:
            raise Invalid("Comentário não encontrado.", 404)
        (cid, pid, author, body, created, removed, nick, title, ppublished,
         pstate, pauthor, pnick) = row
        snapshot = {
            "version": 2, "subjectType": "comment", "subjectId": cid, "id": cid,
            "post": pid, "author": author, "authorId": author, "authorNick": nick,
            "body": body, "createdAt": created, "publishedAt": created,
            "postTitle": title, "postPublishedAt": ppublished, "postState": pstate,
            "postAuthor": pauthor, "postAuthorNick": pnick, "capturedAt": stamp,
        }
        return {"comment": target}, "comment", target, snapshot, author, created, None

    if field == "post":
        row = db.execute("""SELECT p.id,p.drawing,p.title,p.state,p.publishedAt,p.updatedAt,
                d.author,d.operations,d.removedAt,dp.nick
            FROM mural_posts p JOIN drawings d ON d.id=p.drawing
            JOIN principals dp ON dp.id=d.author
            WHERE p.id=? AND p.state='visible'""", (target,)).fetchone()
        if not row:
            raise Invalid("Publicação não encontrada.", 404)
        (pid, drawing, title, state, published, updated, author, raw_ops,
         drawing_removed, nick) = row
        try:
            operations = json.loads(raw_ops)
        except (ValueError, TypeError):
            operations = []
        snapshot = {
            "version": 2, "subjectType": "post", "subjectId": pid, "id": pid,
            "title": title, "author": author, "authorId": author, "authorNick": nick,
            "publishedAt": published, "createdAt": published, "postState": state,
            "drawing": drawing, "operations": operations, "capturedAt": stamp,
        }
        return {"post": target}, "post", target, snapshot, author, published, None

    if field == "message":
        row = db.execute("""SELECT m.id,m.room,m.game,m.principal,m.body,m.createdAt,m.removedAt,
                mp.nick,r.name,r.publicKey,r.visibility
            FROM messages m JOIN principals mp ON mp.id=m.principal
            JOIN rooms r ON r.id=m.room
            WHERE m.id=? AND EXISTS(SELECT 1 FROM room_members rm
                WHERE rm.room=m.room AND rm.principal=? AND rm.joinedAt<=m.createdAt
                  AND (rm.leftAt IS NULL OR rm.leftAt>=m.createdAt))""",
            (target, reporter)).fetchone()
        if not row:
            raise Invalid("Mensagem não encontrada.", 404)
        (mid, room, game, principal, body, created, removed, nick, room_name,
         room_key, visibility) = row
        snapshot = {
            "version": 2, "subjectType": "roomMessage", "subjectId": mid, "id": mid,
            "room": room, "game": game, "roomName": room_name, "roomPublicKey": room_key,
            "roomVisibility": visibility, "author": principal, "authorId": principal,
            "authorNick": nick, "body": body, "createdAt": created, "publishedAt": created,
            "capturedAt": stamp,
        }
        target_item = {"id": mid, "body": body, "createdAt": created, "kind": "roomMessage",
                       "authorId": principal, "authorNick": nick, "reported": True}
        items = _room_context(db, mid, room, game, created, target_item)
        context = _context_payload("roomMessage", mid, target_item, items)
        return {"message": target}, "roomMessage", target, snapshot, principal, created, context

    if field == "targetUser":
        row = db.execute("""SELECT u.id,p.nick,u.status,u.role,p.createdAt,u.avatar IS NOT NULL
            FROM users u JOIN principals p ON p.id=u.id
            WHERE u.id=? AND u.status='active' AND p.nickKey!='sistema'""", (target,)).fetchone()
        if not row:
            raise Invalid("Usuário indisponível.", 404)
        uid, nick, status, role, created, avatar = row
        snapshot = {
            "version": 2, "subjectType": "user", "subjectId": uid, "id": uid,
            "nick": nick, "author": uid, "authorId": uid, "authorNick": nick,
            "status": status, "role": role, "createdAt": created, "publishedAt": created,
            "avatar": bool(avatar), "capturedAt": stamp,
        }
        return {"targetUser": target}, "user", target, snapshot, uid, created, None

    if field == "room":
        row = db.execute("""SELECT r.id,r.publicKey,r.name,r.kind,r.visibility,r.owner,
                r.createdAt,r.archivedAt,r.capacity,r.target,r.drawSec,r.intervalSec,
                r.difficulty,r.toolkit,r.passwordHash IS NOT NULL,p.nick
            FROM rooms r LEFT JOIN principals p ON p.id=r.owner
            WHERE r.id=? AND (r.visibility='public' OR r.owner=?
                OR EXISTS(SELECT 1 FROM room_members rm WHERE rm.room=r.id AND rm.principal=?))""",
            (target, reporter, reporter)).fetchone()
        if not row:
            raise Invalid("Sala não encontrada.", 404)
        (rid, public_key, name, kind, visibility, owner, created, archived, capacity,
         goal, draw_sec, interval_sec, difficulty, toolkit, protected, owner_nick) = row
        snapshot = {
            "version": 2, "subjectType": "room", "subjectId": rid, "id": rid,
            "publicKey": public_key, "name": name, "kind": kind, "visibility": visibility,
            "owner": owner, "ownerNick": owner_nick, "author": owner, "authorId": owner,
            "authorNick": owner_nick, "createdAt": created, "publishedAt": created,
            "archivedAt": archived, "capacity": capacity, "target": goal,
            "drawSec": draw_sec, "intervalSec": interval_sec, "difficulty": difficulty,
            "toolkit": toolkit, "protected": bool(protected), "capturedAt": stamp,
        }
        return {"room": target}, "room", target, snapshot, owner, created, None

    raise Invalid("Tipo de denúncia inválido.")


def evidence_values(kind, reference, snapshot, author, original_created, context, stamp):
    return (kind, reference, _json(snapshot), stamp, author, original_created,
            _json(context) if context is not None else None)


def _author_from_snapshot(kind, snap):
    if not isinstance(snap, dict):
        return None
    for key in ("author", "authorId"):
        value = snap.get(key)
        if isinstance(value, dict) and value.get("id"):
            return value["id"]
        if isinstance(value, int) and value:
            return value
    if kind == "directMessage":
        return snap.get("sender")
    if kind == "comment":
        return snap.get("author")
    if kind == "roomMessage":
        return snap.get("principal")
    return snap.get("id") if kind == "user" else None


def _nick_from_snapshot(kind, snap):
    if not isinstance(snap, dict):
        return None
    for key in ("authorNick", "senderNick", "ownerNick", "nick"):
        value = snap.get(key)
        if isinstance(value, str) and value:
            return value
    author = snap.get("author")
    if isinstance(author, dict) and isinstance(author.get("nick"), str) and author["nick"]:
        return author["nick"]
    return None


def _created_from_snapshot(snap):
    if not isinstance(snap, dict):
        return None
    for key in ("publishedAt", "createdAt"):
        value = snap.get(key)
        if isinstance(value, int):
            return value
    return None


def _text(obj):
    if not isinstance(obj, dict):
        return None
    if isinstance(obj.get("body"), str):
        return obj["body"]
    if isinstance(obj.get("title"), str):
        return obj["title"]
    if isinstance(obj.get("name"), str):
        return obj["name"]
    if isinstance(obj.get("nick"), str):
        return obj["nick"]
    return None


async def _current_source(c, kind, reference, original):
    """Retorna (current, deleted, differs, link) sem confundir justificativa com conteúdo."""
    if kind == "directMessage":
        rows = await c.rows("""SELECT dm.id,dm.sender,dm.recipient,dm.body,dm.createdAt,
                sp.nick senderNick,rp.nick recipientNick FROM direct_messages dm
            JOIN principals sp ON sp.id=dm.sender JOIN principals rp ON rp.id=dm.recipient
            WHERE dm.id=?""", reference)
        if not rows:
            return None, True, False, None
        row = rows[0]
        current = {"exists": True, "available": True, "state": "available",
                   "stateLabel": "Mensagem disponível", "id": row["id"],
                   "body": row["body"], "sender": row["sender"], "recipient": row["recipient"],
                   "senderNick": row["senderNick"], "recipientNick": row["recipientNick"],
                   "createdAt": row["createdAt"]}
        differs = isinstance(original, dict) and any(
            row[key] != original.get(key) for key in ("body", "sender", "recipient")
            if original.get(key) is not None)
        return current, False, differs, None

    if kind == "comment":
        rows = await c.rows("""SELECT cm.id,cm.post,cm.author,cm.body,cm.createdAt,cm.removedAt,
                cp.nick authorNick,p.title postTitle,p.state postState,p.publishedAt postPublishedAt,
                d.removedAt drawingRemoved
            FROM comments cm LEFT JOIN mural_posts p ON p.id=cm.post
            LEFT JOIN drawings d ON d.id=p.drawing LEFT JOIN principals cp ON cp.id=cm.author
            WHERE cm.id=?""", reference)
        if not rows:
            return None, True, False, None
        row = rows[0]
        if row["removedAt"] is not None:
            current = {"exists": True, "available": False, "state": "removed",
                       "stateLabel": "Comentário removido", "id": row["id"],
                       "removedAt": row["removedAt"]}
            return current, True, False, None
        visible = row["postState"] == "visible" and row["drawingRemoved"] is None
        current = {"exists": True, "available": True, "state": "available",
                   "stateLabel": "Comentário disponível" if visible else "Comentário em publicação indisponível",
                   "id": row["id"], "post": row["post"], "postTitle": row["postTitle"],
                   "postState": row["postState"], "author": row["author"],
                   "authorNick": row["authorNick"], "body": row["body"],
                   "createdAt": row["createdAt"]}
        differs = isinstance(original, dict) and row["body"] != original.get("body")
        link = {"url": "/destaques/", "label": "Abrir Destaques"} if visible else None
        return current, False, differs, link

    if kind == "post":
        rows = await c.rows("""SELECT p.id,p.drawing,p.title,p.state,p.publishedAt,p.updatedAt,
                d.author,d.operations,d.removedAt drawingRemoved,dp.nick authorNick
            FROM mural_posts p LEFT JOIN drawings d ON d.id=p.drawing
            LEFT JOIN principals dp ON dp.id=d.author WHERE p.id=?""", reference)
        if not rows:
            return None, True, False, None
        row = rows[0]
        available = row["state"] == "visible" and row["drawingRemoved"] is None and row["operations"] is not None
        if not available:
            state = row["state"] if row["state"] != "visible" else "drawing_removed"
            label = "Publicação oculta" if state == "hidden" else (
                "Publicação retirada" if state == "withdrawn" else "Desenho removido")
            current = {"exists": True, "available": False, "state": state,
                       "stateLabel": label, "id": row["id"]}
            return current, True, False, None
        try:
            operations = json.loads(row["operations"])
        except (ValueError, TypeError):
            operations = []
        current = {"exists": True, "available": True, "state": "visible",
                   "stateLabel": "Publicação visível", "id": row["id"],
                   "title": row["title"], "author": row["author"],
                   "authorNick": row["authorNick"], "publishedAt": row["publishedAt"],
                   "drawing": row["drawing"], "operations": operations,
                   "createdAt": row["publishedAt"]}
        differs = isinstance(original, dict) and (
            row["title"] != original.get("title")
            or operations != original.get("operations"))
        link = {"url": "/destaques/", "label": "Abrir Destaques"}
        return current, False, differs, link

    if kind == "roomMessage":
        rows = await c.rows("""SELECT m.id,m.room,m.game,m.principal,m.body,m.createdAt,m.removedAt,
                p.nick authorNick,r.name roomName,r.publicKey roomPublicKey,
                r.visibility roomVisibility,r.archivedAt roomArchivedAt
            FROM messages m LEFT JOIN principals p ON p.id=m.principal
            LEFT JOIN rooms r ON r.id=m.room WHERE m.id=?""", reference)
        if not rows:
            return None, True, False, None
        row = rows[0]
        if row["removedAt"] is not None:
            current = {"exists": True, "available": False, "state": "removed",
                       "stateLabel": "Mensagem removida", "id": row["id"],
                       "removedAt": row["removedAt"]}
            return current, True, False, None
        current = {"exists": True, "available": True, "state": "available",
                   "stateLabel": "Mensagem disponível", "id": row["id"],
                   "room": row["room"], "game": row["game"], "roomName": row["roomName"],
                   "author": row["principal"], "authorNick": row["authorNick"],
                   "body": row["body"], "createdAt": row["createdAt"]}
        differs = isinstance(original, dict) and row["body"] != original.get("body")
        link = ({"url": "/sala/" + row["roomPublicKey"], "label": "Abrir sala"}
                if row["roomVisibility"] == "public" and row["roomArchivedAt"] is None else None)
        return current, False, differs, link

    if kind == "user":
        rows = await c.rows("""SELECT u.id,p.nick,u.status,u.role,p.createdAt,
                u.avatar IS NOT NULL avatar FROM users u JOIN principals p ON p.id=u.id
            WHERE u.id=?""", reference)
        if not rows:
            return None, True, False, None
        row = rows[0]
        status_labels = {"active": "Conta ativa", "suspended": "Conta suspensa",
                         "disabled": "Conta desativada", "pending": "Conta pendente"}
        current = {"exists": True, "available": True, "state": row["status"],
                   "stateLabel": status_labels.get(row["status"], row["status"]),
                   "id": row["id"], "nick": row["nick"], "status": row["status"],
                   "role": row["role"], "createdAt": row["createdAt"],
                   "avatar": bool(row["avatar"])}
        differs = isinstance(original, dict) and row["nick"] != original.get("nick")
        link = ({"url": "/perfil/" + row["nick"], "label": "Abrir perfil"}
                if row["status"] == "active" else None)
        return current, False, differs, link

    if kind == "room":
        rows = await c.rows("""SELECT r.id,r.publicKey,r.name,r.kind,r.visibility,r.owner,
                r.createdAt,r.archivedAt,r.capacity,r.target,r.drawSec,r.intervalSec,
                r.difficulty,r.toolkit,r.passwordHash IS NOT NULL protected, p.nick ownerNick
            FROM rooms r LEFT JOIN principals p ON p.id=r.owner WHERE r.id=?""", reference)
        if not rows:
            return None, True, False, None
        row = rows[0]
        if row["archivedAt"] is not None:
            current = {"exists": True, "available": False, "state": "archived",
                       "stateLabel": "Sala arquivada", "id": row["id"],
                       "name": row["name"], "publicKey": row["publicKey"]}
            return current, True, False, None
        current = {"exists": True, "available": True, "state": "available",
                   "stateLabel": "Sala disponível", "id": row["id"],
                   "publicKey": row["publicKey"], "name": row["name"], "kind": row["kind"],
                   "visibility": row["visibility"], "owner": row["owner"],
                   "ownerNick": row["ownerNick"], "createdAt": row["createdAt"],
                   "capacity": row["capacity"], "target": row["target"],
                   "drawSec": row["drawSec"], "intervalSec": row["intervalSec"],
                   "difficulty": row["difficulty"], "toolkit": row["toolkit"],
                   "protected": bool(row["protected"])}
        differs = isinstance(original, dict) and any(
            row[key] != original.get(key) for key in (
                "name", "visibility", "capacity", "target", "drawSec", "intervalSec",
                "difficulty", "toolkit", "protected") if original.get(key) is not None)
        link = ({"url": "/sala/" + row["publicKey"], "label": "Abrir sala"}
                if row["visibility"] == "public" else None)
        return current, False, differs, link

    return None, False, False, None


async def _normalize_context(c, kind, reference, original, stored):
    parsed = _parse(stored)
    if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
        items = []
        for item in parsed["items"][: CONTEXT_LIMIT * 2 + 1]:
            if not isinstance(item, dict):
                continue
            items.append(dict(item, reported=bool(item.get("reported"))))
        return {"available": bool(items), "source": "snapshot", "limited": True,
                "limit": CONTEXT_LIMIT, "items": items,
                "note": "Até 2 mensagens anteriores e 2 posteriores foram preservadas no instante da denúncia."}
    if kind == "directMessage" and reference and isinstance(original, dict):
        sender, recipient = original.get("sender"), original.get("recipient")
        created = original.get("createdAt")
        if isinstance(sender, int) and isinstance(recipient, int) and isinstance(created, int):
            rows = await c.rows("""SELECT dm.id,dm.sender,dm.recipient,dm.body,dm.createdAt,
                    sp.nick senderNick,rp.nick recipientNick FROM direct_messages dm
                JOIN principals sp ON sp.id=dm.sender JOIN principals rp ON rp.id=dm.recipient
                WHERE ((dm.sender=? AND dm.recipient=?) OR (dm.sender=? AND dm.recipient=?))
                  AND (dm.createdAt<? OR (dm.createdAt=? AND dm.id<?))
                ORDER BY dm.createdAt DESC,dm.id DESC LIMIT ?""",
                sender, recipient, recipient, sender, created, created, reference, CONTEXT_LIMIT)
            rows = list(reversed(rows))
            after = await c.rows("""SELECT dm.id,dm.sender,dm.recipient,dm.body,dm.createdAt,
                    sp.nick senderNick,rp.nick recipientNick FROM direct_messages dm
                JOIN principals sp ON sp.id=dm.sender JOIN principals rp ON rp.id=dm.recipient
                WHERE ((dm.sender=? AND dm.recipient=?) OR (dm.sender=? AND dm.recipient=?))
                  AND (dm.createdAt>? OR (dm.createdAt=? AND dm.id>?))
                ORDER BY dm.createdAt ASC,dm.id ASC LIMIT ?""",
                sender, recipient, recipient, sender, created, created, reference, CONTEXT_LIMIT)
            items = [{"id": row["id"], "body": row["body"], "createdAt": row["createdAt"],
                      "kind": "directMessage", "senderId": row["sender"],
                      "senderNick": row["senderNick"], "recipientId": row["recipient"],
                      "recipientNick": row["recipientNick"], "reported": False}
                     for row in [*rows, *after]]
            target_nick = original.get("senderNick")
            recipient_nick = original.get("recipientNick")
            items.append({"id": reference, "body": original.get("body"), "createdAt": created,
                          "kind": "directMessage", "senderId": sender, "senderNick": target_nick,
                          "recipientId": recipient, "recipientNick": recipient_nick,
                          "reported": True})
            items.sort(key=lambda item: (item["createdAt"], item["id"]))
            return {"available": True, "source": "current", "limited": True,
                    "limit": CONTEXT_LIMIT, "items": items,
                    "note": "Contexto recuperado da tabela atual; não havia cópia de contexto no instante da denúncia."}
    if kind == "roomMessage" and reference and isinstance(original, dict):
        room, game, created = original.get("room"), original.get("game"), original.get("createdAt")
        if isinstance(room, int) and isinstance(created, int):
            before = await c.rows("""SELECT m.id,m.principal,m.body,m.createdAt,p.nick
                FROM messages m JOIN principals p ON p.id=m.principal
                WHERE m.room=? AND m.game IS ? AND m.removedAt IS NULL
                  AND (m.createdAt<? OR (m.createdAt=? AND m.id<?))
                ORDER BY m.createdAt DESC,m.id DESC LIMIT ?""",
                room, game, created, created, reference, CONTEXT_LIMIT)
            before = list(reversed(before))
            after = await c.rows("""SELECT m.id,m.principal,m.body,m.createdAt,p.nick
                FROM messages m JOIN principals p ON p.id=m.principal
                WHERE m.room=? AND m.game IS ? AND m.removedAt IS NULL
                  AND (m.createdAt>? OR (m.createdAt=? AND m.id>?))
                ORDER BY m.createdAt ASC,m.id ASC LIMIT ?""",
                room, game, created, created, reference, CONTEXT_LIMIT)
            items = [{"id": row["id"], "body": row["body"], "createdAt": row["createdAt"],
                      "kind": "roomMessage", "authorId": row["principal"],
                      "authorNick": row["nick"], "reported": False}
                     for row in [*before, *after]]
            items.append({"id": reference, "body": original.get("body"), "createdAt": created,
                          "kind": "roomMessage", "authorId": original.get("authorId"),
                          "authorNick": original.get("authorNick"), "reported": True})
            items.sort(key=lambda item: (item["createdAt"], item["id"]))
            return {"available": True, "source": "current", "limited": True,
                    "limit": CONTEXT_LIMIT, "items": items,
                    "note": "Contexto recuperado da tabela atual; não havia cópia de contexto no instante da denúncia."}
    return {"available": False, "source": "none", "limited": True, "limit": CONTEXT_LIMIT,
            "items": [], "note": "Contexto de conversa não disponível para este tipo de conteúdo."}


async def _reporter(c, uid):
    if not uid:
        return None
    rows = await c.rows("""SELECT u.id,p.nick,p.createdAt FROM users u
        JOIN principals p ON p.id=u.id WHERE u.id=?""", uid)
    if not rows:
        return {"id": uid, "nick": None}
    row = rows[0]
    return {"id": row["id"], "nick": row["nick"], "accountCreatedAt": row["createdAt"]}


async def build_analysis(c, case):
    """Monta a seção CONTEÚDO DENUNCIADO separada da justificativa do denunciante."""
    cid = case["id"]
    rows = await c.rows("""SELECT id,kind,reference,snapshot,createdAt,author,originalCreatedAt,context
        FROM report_evidence WHERE caseId=? ORDER BY id""", cid)
    evidence = rows[0] if rows else None
    snapshot = _parse(evidence["snapshot"]) if evidence else None
    if not isinstance(snapshot, dict):
        snapshot = None
    kind = evidence["kind"] if evidence else None
    if not kind:
        for field, candidate in (("post", "post"), ("comment", "comment"),
                                 ("message", "roomMessage"), ("targetUser", "user"),
                                 ("room", "room")):
            if case.get(field) is not None:
                kind = candidate
                break
    reference = evidence["reference"] if evidence else None
    if reference is None:
        for field in ("comment", "post", "message", "targetUser", "room"):
            if case.get(field) is not None:
                reference = case[field]
                break
    kind = kind or "unknown"

    author_id = (evidence["author"] if evidence and evidence.get("author") is not None
                 else _author_from_snapshot(kind, snapshot))
    author_nick = _nick_from_snapshot(kind, snapshot)
    if author_id is not None and not author_nick:
        found = await c.rows("SELECT nick FROM principals WHERE id=?", author_id)
        author_nick = found[0]["nick"] if found else None
    if kind == "user" and not author_nick and snapshot:
        author_nick = snapshot.get("nick")
    author = {"id": author_id, "nick": author_nick} if author_id is not None or author_nick else None

    current, deleted, differs, link = (None, False, False, None)
    if reference is not None and kind in ("directMessage", "comment", "post", "roomMessage", "user", "room"):
        current, deleted, differs, link = await _current_source(c, kind, reference, snapshot)

    published_at = (evidence["originalCreatedAt"] if evidence and evidence.get("originalCreatedAt") is not None
                    else _created_from_snapshot(snapshot))
    if published_at is None and isinstance(current, dict):
        published_at = current.get("createdAt") or current.get("publishedAt")

    if evidence and snapshot is not None:
        status = "deleted" if (deleted or not current) else ("edited" if differs else "available")
    else:
        status = "unavailable"
    evidence_preserved = bool(evidence and snapshot is not None)

    note = None
    if not evidence:
        note = "Não existe evidência histórica preservada para esta denúncia antiga."
        if current:
            note += " O conteúdo atual recuperado da fonte original é exibido apenas como referência, não como cópia da época."
    elif snapshot is None:
        note = "A evidência preservada não pôde ser interpretada."
    elif status == "edited":
        note = "O conteúdo atual difere da cópia preservada no instante da denúncia."
    elif status == "deleted":
        note = "O conteúdo original não está mais disponível; a evidência preservada permanece íntegra."

    context = await _normalize_context(c, kind, reference, snapshot, evidence["context"] if evidence else None)
    original = snapshot
    recipient = None
    conversation = None
    source = {"type": kind, "id": reference}
    if snapshot:
        for key in ("post", "postTitle", "drawing", "room", "roomName", "game"):
            if key in snapshot and snapshot.get(key) is not None:
                source[key] = snapshot[key]
        if kind == "directMessage":
            sender, recipient_id = snapshot.get("sender"), snapshot.get("recipient")
            sender_nick, recipient_nick = snapshot.get("senderNick"), snapshot.get("recipientNick")
            target_id = author_id or sender
            other_id = recipient_id if target_id == sender else sender
            other_nick = recipient_nick if target_id == sender else sender_nick
            if other_id is not None and not other_nick:
                found = await c.rows("SELECT nick FROM principals WHERE id=?", other_id)
                other_nick = found[0]["nick"] if found else None
            if other_id is not None:
                recipient = {"id": other_id, "nick": other_nick}
            participants = []
            for pid, pnick in ((sender, sender_nick), (recipient_id, recipient_nick)):
                if pid is not None:
                    participants.append({"id": pid, "nick": pnick})
            conversation = {"kind": "directMessage", "participants": participants,
                            "recipient": recipient}
    if isinstance(current, dict) and current.get("postTitle") and "postTitle" not in source:
        source["postTitle"] = current["postTitle"]
        source["post"] = current.get("post")

    current_out = current
    current_text = _text(current) if isinstance(current, dict) and current.get("available") else None
    original_text = _text(original)
    return {
        "available": status != "unavailable",
        "evidencePreserved": evidence_preserved,
        "legacyEvidence": bool(evidence and snapshot is not None and snapshot.get("version") != 2),
        "status": status,
        "statusLabel": STATUS_LABELS[status],
        "contentType": kind,
        "contentTypeLabel": TYPE_LABELS.get(kind, TYPE_LABELS["unknown"]),
        "subjectType": kind,
        "subjectId": reference,
        "evidenceId": evidence["id"] if evidence else None,
        "capturedAt": evidence["createdAt"] if evidence else None,
        "authorId": author_id,
        "authorNick": author_nick,
        "author": author,
        "publishedAt": published_at,
        "originalCreatedAt": published_at,
        "recipient": recipient,
        "conversation": conversation,
        "source": source,
        "original": original,
        "originalText": original_text,
        "originalBody": original.get("body") if isinstance(original, dict) else None,
        "current": current_out,
        "currentText": current_text,
        "currentState": (current.get("stateLabel") if isinstance(current, dict) else "Conteúdo atual indisponível"),
        "link": link,
        "contextUrl": link["url"] if link else None,
        "note": note,
        "evidenceCount": len(rows),
    }, context, await _reporter(c, case.get("author"))
