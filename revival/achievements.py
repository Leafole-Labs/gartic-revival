"""Conquistas persistentes, catálogo extensível por métricas e avaliação idempotente."""
from . import system
from .api import endpoint, require
from .util import now, log

METRICS = {
    "games_finished": lambda db, uid: db.execute("""SELECT count(*) FROM game_players gp
        JOIN games g ON g.id=gp.game WHERE gp.principal=? AND gp.abandonedAt IS NULL
        AND g.state='finished'""", (uid,)).fetchone()[0],
    "drawings_created": lambda db, uid: db.execute(
        "SELECT count(*) FROM drawings WHERE author=?", (uid,)).fetchone()[0],
    "correct_guesses": lambda db, uid: db.execute(
        "SELECT count(*) FROM guesses WHERE principal=? AND correct=1", (uid,)).fetchone()[0],
    "published_drawings": lambda db, uid: db.execute("""SELECT count(*) FROM mural_posts p
        JOIN drawings d ON d.id=p.drawing WHERE d.author=?""", (uid,)).fetchone()[0],
    "comments_created": lambda db, uid: db.execute(
        "SELECT count(*) FROM comments WHERE author=?", (uid,)).fetchone()[0],
    "friends_accepted": lambda db, uid: db.execute("""SELECT count(*) FROM friendships
        WHERE (lowUser=? OR highUser=?) AND state='accepted'""", (uid, uid)).fetchone()[0],
}


def _evaluate_sync(db, uids):
    catalog = db.execute("""SELECT id,code,category,title,description,metric,threshold
        FROM achievements WHERE active=1 ORDER BY sortOrder,id""").fetchall()
    stamp = now()
    results = {}
    for uid in sorted(set(uids)):
        if not uid or system.is_system_db(db, uid):
            continue
        if not db.execute("SELECT 1 FROM users WHERE id=? AND status='active'", (uid,)).fetchone():
            continue
        counts = {}
        for aid, code, category, title, description, metric, threshold in catalog:
            if metric not in METRICS:
                continue
            if metric not in counts:
                counts[metric] = METRICS[metric](db, uid)
            if counts[metric] >= threshold:
                inserted = db.execute("""INSERT OR IGNORE INTO user_achievements(user,achievement,unlockedAt)
                    VALUES(?,?,?)""", (uid, aid, stamp)).rowcount
                if inserted:
                    results.setdefault(uid, []).append({
                        "id": aid, "code": code, "category": category, "title": title,
                        "description": description, "metric": metric, "threshold": threshold,
                        "unlockedAt": stamp,
                    })
    return results


async def evaluate(service, uids, notify=True):
    clean = [uid for uid in set(uids) if isinstance(uid, int)]
    if not clean:
        return {}
    results = await service.db.write(lambda db: _evaluate_sync(db, clean))
    if notify:
        for uid, items in results.items():
            for item in items:
                await service.notify_social(uid, "achievement", achievement=item)
    return results


async def backfill(service):
    try:
        rows = await service.db.query("""SELECT u.id FROM users u JOIN principals p ON p.id=u.id
            WHERE u.status='active' AND p.nickKey<>?""", (system.NICK_KEY,))
        uids = [row[0] for row in rows]
        if not uids:
            return {}
        return await evaluate(service, uids, notify=False)
    except Exception as exc:
        log("achievement_backfill_failed", kind=type(exc).__name__)
        return {}


async def public_achievements(c, uid):
    return await c.rows("""SELECT a.code,a.category,a.title,a.description,a.metric,a.threshold,
        ua.unlockedAt FROM user_achievements ua JOIN achievements a ON a.id=ua.achievement
        WHERE ua.user=? AND a.active=1 ORDER BY ua.unlockedAt DESC,a.sortOrder,a.id""", uid)


@endpoint("GET", "/achievements")
async def catalog(c, d):
    rows = await c.rows("""SELECT a.id,a.code,a.category,a.title,a.description,a.metric,a.threshold,
        ua.unlockedAt FROM achievements a LEFT JOIN user_achievements ua
        ON ua.achievement=a.id AND ua.user=? WHERE a.active=1 ORDER BY a.sortOrder,a.id""", c.uid)
    for row in rows:
        row["unlocked"] = row["unlockedAt"] is not None
    return {"rows": rows, "unlockedCount": sum(1 for row in rows if row["unlocked"]),
            "total": len(rows)}


@endpoint("GET", "/users/{login}/achievements")
async def user_achievements(c, d, login):
    from .api import nick
    target = await c.rows("""SELECT u.id FROM users u JOIN principals p ON p.id=u.id
        WHERE p.nickKey=? AND u.status='active' AND p.nickKey!=?""",
        nick(login).lower(), system.NICK_KEY)
    require(target, "Usuário indisponível.", 404)
    return {"rows": await public_achievements(c, target[0]["id"])}
