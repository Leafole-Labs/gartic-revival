"""Temporadas sazonais semanais/mensais e ranking derivado dos resultados do jogo."""
from datetime import datetime, timedelta, timezone

from .api import endpoint, integer, require
from .util import now

KINDS = ("weekly", "monthly")
TOTALS = """WITH totals AS (
    SELECT gp.principal,
        COALESCE(SUM(s.points),0) points,
        SUM(CASE WHEN g.winner=gp.principal THEN 1 ELSE 0 END) wins,
        COUNT(DISTINCT g.id) games
    FROM game_players gp
    JOIN games g ON g.id=gp.game
    JOIN users u ON u.id=gp.principal
    LEFT JOIN scores s ON s.game=g.id AND s.principal=gp.principal
    WHERE g.state='finished' AND g.rankedCategory IS NOT NULL
      AND g.endedAt>=? AND g.endedAt<? AND gp.abandonedAt IS NULL
      AND u.status='active'
    GROUP BY gp.principal
), ranked AS (
    SELECT t.principal,t.points,t.wins,t.games,p.nick,
        RANK() OVER (ORDER BY t.points DESC) position
    FROM totals t JOIN principals p ON p.id=t.principal
) """


def bounds(kind, stamp):
    moment = datetime.fromtimestamp(stamp / 1000, timezone.utc)
    if kind == "weekly":
        start = (moment - timedelta(days=moment.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=7)
        iso = start.isocalendar()
        key = f"w:{iso.year}-W{iso.week:02d}"
    elif kind == "monthly":
        start = moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        key = f"m:{start.year}-{start.month:02d}"
    else:
        raise ValueError("Temporada inválida")
    return key, int(start.timestamp() * 1000), int(end.timestamp() * 1000)


async def ensure_seasons(service, stamp=None):
    stamp = now() if stamp is None else stamp
    current = {kind: bounds(kind, stamp) for kind in KINDS}

    def sync(db):
        periods = {kind: {} for kind in KINDS}
        for kind in KINDS:
            key, start, end = current[kind]
            periods[kind][key] = (start, end)
        for (ended,) in db.execute("SELECT endedAt FROM games WHERE state='finished' AND endedAt IS NOT NULL").fetchall():
            for kind in KINDS:
                key, start, end = bounds(kind, ended)
                periods[kind].setdefault(key, (start, end))
        db.execute("""UPDATE seasons SET state='closed',
            closedAt=CASE WHEN endsAt<=? THEN endsAt ELSE ? END
            WHERE state='active' AND endsAt<=?""", (stamp, stamp, stamp))
        for kind in KINDS:
            key, start, end = current[kind]
            existing = db.execute("SELECT id,state FROM seasons WHERE key=?", (key,)).fetchone()
            if existing and existing[1] == "active":
                pass
            else:
                db.execute("""UPDATE seasons SET state='closed',
                    closedAt=CASE WHEN endsAt<=? THEN endsAt ELSE ? END
                    WHERE kind=? AND state='active'""", (stamp, stamp, kind))
                if existing:
                    db.execute("UPDATE seasons SET state='active',closedAt=NULL WHERE id=?", (existing[0],))
                else:
                    db.execute("""INSERT INTO seasons(kind,key,startsAt,endsAt,state,closedAt,createdAt)
                        VALUES(?,?,?,?,'active',NULL,?)""", (kind, key, start, end, stamp))
        for kind in KINDS:
            current_key = current[kind][0]
            for key, (start, end) in periods[kind].items():
                if key == current_key:
                    continue
                db.execute("""INSERT OR IGNORE INTO seasons(kind,key,startsAt,endsAt,state,closedAt,createdAt)
                    VALUES(?,?,?,?,'closed',?,?)""", (kind, key, start, end, end, stamp))
    await service.db.write(sync)


def clean_season(row):
    return {"id": row["id"], "kind": row["kind"], "key": row["key"],
            "startsAt": row["startsAt"], "endsAt": row["endsAt"], "state": row["state"],
            "closedAt": row["closedAt"], "current": row["state"] == "active"}


async def ensure_and_current(c, kind):
    await ensure_seasons(c.s)
    row = await c.one("""SELECT id,kind,key,startsAt,endsAt,state,closedAt FROM seasons
        WHERE kind=? AND state='active' ORDER BY startsAt DESC LIMIT 1""", kind)
    return clean_season(row)


async def ranking_for(c, season, page=1, q=""):
    start, end = season["startsAt"], season["endsAt"]
    term = q.strip().lower()
    offset = 20 * (page - 1)
    rows = await c.rows(TOTALS + """SELECT position,nick,points,wins,games,principal FROM ranked
        WHERE (?='' OR instr(lower(nick),?)>0)
        ORDER BY points DESC,wins DESC,games DESC,lower(nick),principal
        LIMIT 21 OFFSET ?""", start, end, term, term, offset)
    for row in rows:
        row.pop("principal", None)
    result = {"season": season, "rows": rows[:20], "hasMore": len(rows) > 20}
    if c.user:
        mine = await c.rows(TOTALS + """SELECT position,points,wins,games FROM ranked
            WHERE principal=?""", start, end, c.uid)
        result["me"] = mine[0] if mine else {"position": None, "points": 0, "wins": 0, "games": 0}
    else:
        result["me"] = None
    return result


def parse_kind(value, default="weekly"):
    kind = value or default
    require(kind in KINDS, "Temporada inválida.")
    return kind


@endpoint("GET", "/seasons")
async def list_seasons(c, d):
    await ensure_seasons(c.s)
    kind = d.get("kind", "all")
    require(kind in KINDS + ("all",), "Temporada inválida.")
    page = integer(d.get("page", 1), 1, 100000)
    rows = await c.rows("""SELECT id,kind,key,startsAt,endsAt,state,closedAt FROM seasons
        WHERE (?='all' OR kind=?) ORDER BY startsAt DESC,id DESC LIMIT 21 OFFSET ?""",
        kind, kind, 20 * (page - 1))
    return {"rows": [clean_season(row) for row in rows[:20]], "hasMore": len(rows) > 20}


@endpoint("GET", "/seasons/current")
async def current_season(c, d):
    kind = parse_kind(d.get("kind"))
    return {"season": await ensure_and_current(c, kind)}


@endpoint("GET", "/seasons/current/ranking")
async def current_ranking(c, d):
    kind = parse_kind(d.get("kind"))
    season = await ensure_and_current(c, kind)
    page = integer(d.get("page", 1), 1, 100000)
    q = d.get("q", "")
    require(isinstance(q, str) and len(q) <= 60, "Busca inválida.")
    return await ranking_for(c, season, page, q)


@endpoint("GET", "/seasons/{number}/ranking")
async def season_ranking(c, d, number):
    await ensure_seasons(c.s)
    row = await c.one("""SELECT id,kind,key,startsAt,endsAt,state,closedAt FROM seasons WHERE id=?""",
                      integer(number))
    page = integer(d.get("page", 1), 1, 100000)
    q = d.get("q", "")
    require(isinstance(q, str) and len(q) <= 60, "Busca inválida.")
    return await ranking_for(c, clean_season(row), page, q)
