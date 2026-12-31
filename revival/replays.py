"""Replays de rodadas: listagem do autor, visualização privada e links compartilhados."""
import json
import re
import secrets

from .api import endpoint, integer, limit, require, text
from .util import now

TOKEN = re.compile(r'^[A-Za-z0-9_-]{24,64}$')


def share_url(row):
    if row["visibility"] == "shared" and row["shareKey"]:
        return "/replay/" + row["shareKey"]
    return None


def metadata(row):
    return {
        "id": row["id"], "round": row["round"], "game": row["game"],
        "ordinal": row["ordinal"], "word": row["word"], "roomName": row["roomName"],
        "visibility": row["visibility"], "state": row["state"], "durationMs": row["durationMs"],
        "eventCount": row["eventCount"], "createdAt": row["createdAt"],
        "updatedAt": row["updatedAt"], "shareUrl": share_url(row),
        "shared": row["visibility"] == "shared" and bool(row["shareKey"]),
    }


BASE = """SELECT r.id,r.round,r.game,r.author,r.visibility,r.state,r.durationMs,
    r.eventCount,r.createdAt,r.updatedAt,r.shareKey,gr.ordinal,gr.termSnapshot word,
    coalesce(json_extract(g.config,'$.name'),rooms.name) roomName,gp.nickSnapshot artistNick
    FROM replays r JOIN game_rounds gr ON gr.id=r.round
    JOIN games g ON g.id=r.game JOIN rooms ON rooms.id=g.room
    JOIN game_players gp ON gp.game=r.game AND gp.principal=r.author"""


async def events_for(c, replay_id):
    rows = await c.rows("""SELECT seq,atMs,kind,payload FROM replay_events
        WHERE replay=? ORDER BY seq""", replay_id)
    for row in rows:
        try:
            row["payload"] = json.loads(row["payload"])
        except (ValueError, TypeError):
            row["payload"] = {}
    return rows


@endpoint("GET", "/replays")
async def list_replays(c, d):
    page = integer(d.get("page", 1), 1, 100000)
    rows = await c.rows(BASE + """ WHERE r.author=?
        ORDER BY r.createdAt DESC,r.id DESC LIMIT 21 OFFSET ?""", c.uid, 20 * (page - 1))
    return {"rows": [metadata(row) for row in rows[:20]], "hasMore": len(rows) > 20}


@endpoint("GET", "/replays/public/{token}")
async def public_replay(c, d, token):
    require(isinstance(token, str) and TOKEN.fullmatch(token), "Replay indisponível ou link revogado.", 404)
    rows = await c.rows(BASE + """ WHERE r.shareKey=? AND r.visibility='shared'""", token)
    require(rows, "Replay indisponível ou link revogado.", 404)
    row = rows[0]
    events = await events_for(c, row["id"])
    # Não expor IDs internos, dados de sessão, mensagens privadas ou administração.
    return {"replay": {
        "ordinal": row["ordinal"], "word": row["word"], "roomName": row["roomName"],
        "artistNick": row["artistNick"],
        "state": row["state"], "durationMs": row["durationMs"], "eventCount": row["eventCount"],
        "createdAt": row["createdAt"], "events": events,
    }}


@endpoint("GET", "/replays/{number}", "user")
async def private_replay(c, d, number):
    row = await c.rows(BASE + """ WHERE r.id=? AND r.author=?""", integer(number), c.uid)
    require(row, "Replay não encontrado.", 404)
    row = row[0]
    events = await events_for(c, row["id"])
    return {"replay": dict(metadata(row), events=events)}


@endpoint("POST", "/replays/{number}/share", "user")
async def share_replay(c, d, number):
    limit(c.s, ("replay-share", c.uid), 60, 60)
    rid = integer(number)
    def store(db):
        row = db.execute("SELECT id,visibility,shareKey,state FROM replays WHERE id=? AND author=?",
                         (rid, c.uid)).fetchone()
        require(row, "Replay não encontrado.", 404)
        require(row[3] == "complete", "Somente replays concluídos podem ser compartilhados.", 409)
        if row[1] == "shared" and row[2]:
            return row[2]
        for _ in range(5):
            token = secrets.token_urlsafe(18)
            if len(token) >= 24 and not db.execute("SELECT 1 FROM replays WHERE shareKey=?", (token,)).fetchone():
                db.execute("""UPDATE replays SET visibility='shared',shareKey=?,updatedAt=? WHERE id=?""",
                           (token, now(), rid))
                return token
        raise RuntimeError("Não foi possível gerar token de replay")
    token = await c.db.write(store)
    return {"id": rid, "visibility": "shared", "shared": True, "shareUrl": "/replay/" + token}


@endpoint("DELETE", "/replays/{number}/share", "user")
async def revoke_replay(c, d, number):
    limit(c.s, ("replay-share", c.uid), 60, 60)
    rid = integer(number)
    def store(db):
        row = db.execute("SELECT id FROM replays WHERE id=? AND author=?", (rid, c.uid)).fetchone()
        require(row, "Replay não encontrado.", 404)
        db.execute("""UPDATE replays SET visibility='private',shareKey=NULL,updatedAt=? WHERE id=?""",
                   (now(), rid))
    await c.db.write(store)
    return {"id": rid, "visibility": "private", "shared": False, "shareUrl": None}
