"""Conta reservada SISTEMA e mensagens automáticas de decisão de denúncias."""
from .util import now

NICK = "SISTEMA"
NICK_KEY = "sistema"
EMAIL = "sistema@revival.invalid"
RESERVED_HASH = "$argon2id$reserved"


def is_reserved_nick(value):
    return isinstance(value, str) and value.strip().lower() == NICK_KEY


def is_system_db(db, uid):
    if uid is None:
        return False
    return bool(db.execute("SELECT 1 FROM principals WHERE id=? AND nickKey=?", (uid, NICK_KEY)).fetchone())


async def is_system(c, uid):
    if uid is None:
        return False
    return bool(await c.rows("SELECT 1 FROM principals WHERE id=? AND nickKey=?", uid, NICK_KEY))


def system_id(db):
    row = db.execute("SELECT id FROM principals WHERE nickKey=?", (NICK_KEY,)).fetchone()
    return row[0] if row else None


def _limit(text, maximum=1000):
    text = text.strip()
    if len(text) <= maximum:
        return text
    return text[:maximum - 3].rstrip() + "..."


OUTCOMES = {
    "reject": "recusada. A administração não confirmou a denúncia.",
    "reject_case": "recusada. A administração não confirmou a denúncia.",
    "resolve": "aceita e resolvida pela administração.",
    "resolve_case": "aceita e resolvida pela administração.",
    "hide": "aceita: o conteúdo denunciado foi ocultado.",
    "hide_post": "aceita: a publicação denunciada foi ocultada.",
    "restore_post": "atualizada: a publicação denunciada foi restaurada pela administração.",
    "remove_comment": "aceita: o comentário denunciado foi removido.",
    "restore_comment": "atualizada: o comentário denunciado foi restaurado pela administração.",
    "suspend_user": "aceita: a conta denunciada foi suspensa.",
    "suspend": "aceita: a conta denunciada foi suspensa.",
    "reactivate_user": "atualizada: a conta denunciada foi reativada pela administração.",
    "disable": "aceita: a conta denunciada foi desativada.",
    "disable_user": "aceita: a conta denunciada foi desativada.",
}


def format_decision(public_key, action, reason, days=None):
    outcome = OUTCOMES.get(action, "atualizada pela administração.")
    if action in ("suspend_user", "suspend") and days:
        outcome = f"aceita: a conta denunciada foi suspensa por {days} dia(s)."
    body = f"Sua denúncia (protocolo {public_key}) foi {outcome}"
    if reason and reason.strip():
        body += f" Justificativa: {reason.strip()}"
    return _limit(body, 1000)


def send_system_message(db, recipient, body, stamp=None):
    sid = system_id(db)
    if not sid or not recipient or recipient == sid:
        return None
    body = _limit(body, 1000)
    if not body:
        return None
    stamp = stamp or now()
    mid = db.execute("""INSERT INTO direct_messages(sender,recipient,body,createdAt)
        VALUES(?,?,?,?)""", (sid, recipient, body, stamp)).lastrowid
    return {"id": mid, "sender": sid, "senderNick": NICK, "recipient": recipient,
            "body": body, "createdAt": stamp}
