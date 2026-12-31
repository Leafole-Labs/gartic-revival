import json
import secrets
from datetime import datetime, timedelta, timezone

from . import achievements, evidence as evidence_store, system
from .accounts import email
from .api import Invalid, endpoint, integer, limit, nick, require, text
from .drawing import validate
from .engine import normalize
from .migrate import key
from .social import active_rooms, blocked_between, pair, privacy_for
from .util import now

TOTALS = """WITH points AS (
    SELECT game,principal,sum(points) amount FROM scores GROUP BY game,principal
), totals AS (
    SELECT gp.principal,sum(coalesce(points.amount,0)) points,
        sum(CASE WHEN g.winner=gp.principal THEN 1 ELSE 0 END) wins,count(*) games
    FROM game_players gp JOIN games g ON gp.game=g.id
    LEFT JOIN points ON points.game=g.id AND points.principal=gp.principal
    WHERE g.state='finished' AND g.rankedCategory IS NOT NULL AND gp.abandonedAt IS NULL
    AND g.endedAt>=? AND (?=0 OR g.rankedCategory=?) GROUP BY gp.principal
) """


def page_result(rows, **extra):
    return {"rows": rows[:20], "hasMore": len(rows) > 20, **extra}


def offset(d):
    return 20 * (integer(d.get("page", 1), 1, 100000) - 1)


@endpoint("GET", "/me")
async def me(c, d):
    code = next((code for code, match in c.s.games.items() if match.admitted(c.session)), None)
    unread = await c.one("SELECT count(*) n FROM direct_messages WHERE recipient=? AND readAt IS NULL", c.uid)
    incoming = await c.one("""SELECT count(*) n FROM friendships WHERE (lowUser=? OR highUser=?)
        AND state='pending' AND requester!=?""", c.uid, c.uid, c.uid)
    return dict(c.me, room=code, unreadMessages=unread["n"], incomingRequests=incoming["n"])


@endpoint("GET", "/users/{login}")
async def profile(c, d, login):
    row = await c.one(TOTALS + """SELECT p.id,p.nick,u.name,u.avatar IS NOT NULL avatar,p.createdAt,
        COALESCE(pr.showOnline,1) showOnline,COALESCE(pr.showRoom,1) showRoom,
        COALESCE(pr.showActivity,1) showActivity,COALESCE(pr.showPosts,1) showPosts,
        coalesce(points,0) points,coalesce(wins,0) wins,coalesce(games,0) games
        FROM users u JOIN principals p USING(id) LEFT JOIN user_privacy pr ON pr.user=u.id
        LEFT JOIN totals t ON t.principal=u.id
        WHERE p.nickKey=? AND u.status='active'""", 0, 0, 0, nick(login).lower())
    target = row["id"]
    own = target == c.uid
    system_account = nick(login).lower() == system.NICK_KEY
    if not own:
        row.pop("name")
    relationship = "system" if system_account else ("self" if own else "none")
    blocked = False
    if not own and not system_account:
        block_rows = await c.rows("""SELECT blocker,blocked FROM blocks
            WHERE (blocker=? AND blocked=?) OR (blocker=? AND blocked=?)""", c.uid, target, target, c.uid)
        blocked = bool(block_rows)
        own_block = any(item["blocker"] == c.uid for item in block_rows)
        if own_block:
            relationship = "blocked"
        elif not blocked:
            low, high = pair(c.uid, target)
            friends = await c.rows("""SELECT state,requester FROM friendships
                WHERE lowUser=? AND highUser=?""", low, high)
            if friends:
                state, requester = friends[0]["state"], friends[0]["requester"]
                if state == "accepted":
                    relationship = "friend"
                elif state == "pending":
                    relationship = "outgoing" if requester == c.uid else "incoming"
    show_online = row["showOnline"]
    show_room = row["showRoom"]
    show_activity = row["showActivity"]
    show_posts = row["showPosts"]
    for key in ("showOnline", "showRoom", "showActivity", "showPosts"):
        row.pop(key)
    online = False
    room = None
    if not system_account and (own or (show_online and not blocked)):
        online = target in await c.s.online_users()
    if online and show_room and (own or relationship == "friend"):
        room = (await active_rooms(c, [target])).get(target)
    history = []
    if not system_account and (own or (show_activity and not blocked)):
        history = await c.rows("""SELECT g.endedAt,g.winner=gp.principal victory,
            coalesce(json_extract(g.config,'$.name'),r.name) name,
            g.rankedCategory IS NOT NULL AND gp.abandonedAt IS NULL ranked,
            coalesce(sum(s.points),0) points FROM game_players gp JOIN games g ON g.id=gp.game
            JOIN rooms r ON r.id=g.room LEFT JOIN scores s ON s.game=g.id AND s.principal=gp.principal
            WHERE gp.principal=? AND g.state='finished' AND (? OR (r.visibility='public'
            AND json_extract(g.config,'$.visibility')='public'))
            GROUP BY g.id ORDER BY g.endedAt DESC,g.id DESC LIMIT 10""", target, int(own))
    row.update(history=history, relationship=relationship, online=online, room=room,
               postsVisible=bool(not system_account and (own or (show_posts and not blocked))),
               achievements=[] if system_account else await achievements.public_achievements(c, target))
    return row


@endpoint("GET", "/ranking")
async def ranking(c, d):
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    dates = dict(day=today, week=today - timedelta(days=today.weekday()),
                 month=today.replace(day=1), year=today.replace(month=1, day=1))
    period = d.get("period", "day")
    require(period in dates or period == "all")
    start = int(dates[period].timestamp() * 1000) if period in dates else 0
    category = integer(d.get('category', 0), 0)
    order = "wins" if d.get("metric") == "wins" else "points"
    rows = await c.rows(TOTALS + """SELECT nick,points,wins,games FROM totals JOIN users u ON u.id=principal
        JOIN principals p ON p.id=u.id WHERE status='active' AND instr(nickKey,?)
        ORDER BY """ + order + " DESC,nickKey LIMIT 21 OFFSET ?", start, category, category,
        d.get("q", "").lower(), offset(d))
    last = await c.rows("""SELECT nick FROM games g JOIN users u ON u.id=g.winner JOIN principals p ON p.id=u.id
        WHERE g.state='finished' AND g.rankedCategory IS NOT NULL AND u.status='active'
        AND g.endedAt>=? AND (?=0 OR g.rankedCategory=?)
        ORDER BY g.endedAt DESC,g.id DESC LIMIT 1""", start, category, category)
    return page_result(rows, winner=last[0]["nick"] if last else None)


@endpoint("POST", "/drawings", "user")
async def save(c, d):
    limit(c.s, ("save", c.uid), 10, 60)
    data = validate(d.get("operations"))

    def store(db):
        count, size = db.execute("""SELECT count(*),coalesce(sum(length(operations)),0)
            FROM drawings WHERE author=? AND round IS NULL AND removedAt IS NULL""", (c.uid,)).fetchone()
        require(count < 100 and size + len(data) <= 16777216, "Limite de 100 desenhos ou 16 MiB")
        return db.execute("""INSERT INTO drawings(author,operations,revision,createdAt,updatedAt)
            VALUES(?,?,1,?,?)""", (c.uid, data, now(), now())).lastrowid

    drawing_id = await c.db.write(store)
    await achievements.evaluate(c.s, [c.uid])
    return {"id": drawing_id}


@endpoint("GET", "/drawings", "user")
async def mine(c, d):
    return page_result(await c.rows("""SELECT d.id,d.createdAt,d.round,p.id post,gr.termSnapshot title
        FROM drawings d LEFT JOIN mural_posts p ON p.drawing=d.id AND p.state='visible'
        LEFT JOIN game_rounds gr ON gr.id=d.round LEFT JOIN games g ON g.id=gr.game
        WHERE d.author=? AND d.removedAt IS NULL AND (d.round IS NULL OR
        (g.state='finished' AND json_extract(g.config,'$.visibility')='public'))
        ORDER BY d.id DESC LIMIT 21 OFFSET ?""", c.uid, offset(d)))


@endpoint("GET", "/games/{number}/drawings")
async def game_drawings(c, d, number):
    game_id = integer(number)
    await c.one("SELECT id FROM games WHERE id=? AND state='finished'", game_id)
    rows = await c.rows("""SELECT d.round,gr.ordinal,gr.termSnapshot word,d.operations,
        (SELECT r.id FROM replays r WHERE r.round=d.round AND r.author=?) replay
        FROM drawings d JOIN game_rounds gr ON gr.id=d.round
        WHERE gr.game=? AND d.author=? AND d.removedAt IS NULL
        ORDER BY gr.ordinal""", c.uid, game_id, c.uid)
    return {"game": game_id, "drawings": [
        {"round": row["round"], "ordinal": row["ordinal"], "word": row["word"],
         "replay": row["replay"], "operations": json.loads(row["operations"])} for row in rows]}


@endpoint("DELETE", "/drawings/{number}", "user")
async def delete_drawing(c, d, number):
    limit(c.s, ("drawing-delete", c.uid), 60, 60)
    did = integer(number)
    stamp = now()

    def remove(db):
        row = db.execute("""SELECT d.id,p.id,p.state FROM drawings d
            LEFT JOIN mural_posts p ON p.drawing=d.id
            WHERE d.id=? AND d.author=? AND d.removedAt IS NULL AND d.purgedAt IS NULL""",
            (did, c.uid)).fetchone()
        require(row, "Desenho não encontrado.", 404)
        previous_post_state = row[2] if row[1] is not None else None
        db.execute("""UPDATE drawings SET removedAt=?,trashPostState=?,updatedAt=?
            WHERE id=? AND removedAt IS NULL""", (stamp, previous_post_state, stamp, did))
        db.execute("""UPDATE mural_posts SET state='withdrawn',updatedAt=?
            WHERE drawing=? AND state='visible'""", (stamp, did))

    await c.db.write(remove)
    return {"deleted": True, "id": did, "trashed": True}


@endpoint("GET", "/trash/drawings", "user")
async def trash_drawings(c, d):
    rows = await c.rows("""SELECT d.id,d.createdAt,d.removedAt deletedAt,d.round,
        coalesce(p.title,gr.termSnapshot,'Desenho livre') title,
        p.id post,p.state postState,d.trashPostState previousPostState
        FROM drawings d LEFT JOIN mural_posts p ON p.drawing=d.id
        LEFT JOIN game_rounds gr ON gr.id=d.round
        WHERE d.author=? AND d.removedAt IS NOT NULL AND d.purgedAt IS NULL
        ORDER BY d.removedAt DESC,d.id DESC LIMIT 21 OFFSET ?""", c.uid, offset(d))
    return page_result(rows)


@endpoint("GET", "/trash/drawings/{number}", "user")
async def trash_drawing(c, d, number):
    did = integer(number)
    row = await c.one("""SELECT d.operations,d.removedAt deletedAt,d.round,
        coalesce(p.title,gr.termSnapshot,'Desenho livre') title,
        p.id post,p.state postState,d.trashPostState previousPostState
        FROM drawings d LEFT JOIN mural_posts p ON p.drawing=d.id
        LEFT JOIN game_rounds gr ON gr.id=d.round
        WHERE d.id=? AND d.author=? AND d.removedAt IS NOT NULL AND d.purgedAt IS NULL""",
        did, c.uid)
    return dict(row, operations=json.loads(row["operations"]))


@endpoint("POST", "/trash/drawings/{number}/restore", "user")
async def restore_drawing(c, d, number):
    limit(c.s, ("drawing-trash", c.uid), 60, 60)
    did = integer(number)
    stamp = now()

    def restore(db):
        row = db.execute("""SELECT d.trashPostState,p.id,p.state FROM drawings d
            LEFT JOIN mural_posts p ON p.drawing=d.id
            WHERE d.id=? AND d.author=? AND d.removedAt IS NOT NULL AND d.purgedAt IS NULL""",
            (did, c.uid)).fetchone()
        require(row, "Desenho não encontrado na lixeira.", 404)
        previous_post_state, post_id, post_state = row
        db.execute("""UPDATE drawings SET removedAt=NULL,trashPostState=NULL,updatedAt=?,
            revision=revision+1 WHERE id=? AND removedAt IS NOT NULL AND purgedAt IS NULL""",
            (stamp, did))
        if post_id is not None and previous_post_state == "visible" and post_state == "withdrawn":
            db.execute("UPDATE mural_posts SET state='visible',updatedAt=? WHERE id=?",
                       (stamp, post_id))
        return did

    await c.db.write(restore)
    return {"restored": True, "id": did}


@endpoint("DELETE", "/trash/drawings/{number}", "user")
async def purge_drawing(c, d, number):
    limit(c.s, ("drawing-trash", c.uid), 60, 60)
    did = integer(number)
    stamp = now()

    def purge(db):
        row = db.execute("""SELECT p.id FROM drawings d
            LEFT JOIN mural_posts p ON p.drawing=d.id
            WHERE d.id=? AND d.author=? AND d.removedAt IS NOT NULL AND d.purgedAt IS NULL""",
            (did, c.uid)).fetchone()
        require(row, "Desenho não encontrado na lixeira.", 404)
        if row[0] is None:
            db.execute("""DELETE FROM drawings WHERE id=? AND author=?
                AND removedAt IS NOT NULL AND purgedAt IS NULL""", (did, c.uid))
        else:
            db.execute("""UPDATE drawings SET operations=?,preview=NULL,purgedAt=?,
                updatedAt=?,revision=revision+1 WHERE id=?""", (b"[]", stamp, stamp, did))
            db.execute("""UPDATE mural_posts SET state='withdrawn',updatedAt=?
                WHERE id=? AND state='visible'""", (stamp, row[0]))
        return did

    await c.db.write(purge)
    return {"deleted": True, "id": did}


@endpoint("GET", "/drawings/{number}")
async def drawing(c, d, number):
    row = await c.one("""SELECT d.operations,d.author FROM drawings d
        LEFT JOIN mural_posts p ON p.drawing=d.id
        JOIN users u ON u.id=d.author LEFT JOIN user_privacy pr ON pr.user=u.id
        WHERE d.id=? AND d.removedAt IS NULL AND (
          d.author=? OR ?=1 OR (p.state='visible' AND u.status='active'
            AND COALESCE(pr.showPosts,1)=1
            AND NOT EXISTS(SELECT 1 FROM blocks b WHERE
              (b.blocker=? AND b.blocked=d.author) OR (b.blocker=d.author AND b.blocked=?))))""",
        integer(number), c.uid, int(c.mod), c.uid, c.uid)
    return {"operations": json.loads(row["operations"])}


@endpoint("POST", "/posts", "user")
async def publish(c, d):
    limit(c.s, ("post", c.uid), 10, 60)
    drawing_id = integer(d.get("drawing"))

    def post(db):
        row = db.execute("""SELECT d.round,gr.termSnapshot FROM drawings d
            LEFT JOIN game_rounds gr ON gr.id=d.round LEFT JOIN games g ON gr.game=g.id
            WHERE d.id=? AND author=? AND removedAt IS NULL AND (d.round IS NULL OR
            (g.state='finished' AND gr.state='closed' AND json_extract(g.config,'$.visibility')='public'))""",
            (drawing_id, c.uid)).fetchone()
        require(row, "Publicação não permitida", 403)
        title = row[1] if row[0] else text(d.get("title"), 100)
        result = db.execute("""INSERT INTO mural_posts(drawing,title,titleKey,state,publishedAt,updatedAt)
            VALUES(?,?,?,'visible',?,?) ON CONFLICT(drawing) DO UPDATE SET title=excluded.title,
            titleKey=excluded.titleKey,state='visible',publishedAt=excluded.publishedAt,updatedAt=excluded.updatedAt
            WHERE state='withdrawn' RETURNING id""", (drawing_id, title, key(title), now(), now())).fetchone()
        require(result, "Publicação já realizada ou moderada", 409)
        return result[0]
    post_id = await c.db.write(post)
    await achievements.evaluate(c.s, [c.uid])
    return {"id": post_id}


@endpoint("DELETE", "/posts/{number}", "user")
async def withdraw(c, d, number):
    require(await c.execute("""UPDATE mural_posts SET state='withdrawn',updatedAt=? WHERE id=?
        AND state='visible' AND drawing IN (SELECT id FROM drawings WHERE author=?)""",
        now(), integer(number), c.uid), "Acesso negado", 403)


async def interaction_post(c, pid):
    rows = await c.rows("""SELECT p.id,p.state,d.author,p.title,d.removedAt drawingRemoved,u.status,
        COALESCE(pr.showPosts,1) showPosts
        FROM mural_posts p JOIN drawings d ON d.id=p.drawing
        JOIN users u ON u.id=d.author LEFT JOIN user_privacy pr ON pr.user=u.id
        WHERE p.id=?""", pid)
    require(rows and rows[0]["state"] == "visible" and rows[0]["drawingRemoved"] is None
            and rows[0]["status"] == "active", "Publicação indisponível", 404)
    row = rows[0]
    require(row["showPosts"] or c.uid == row["author"] or c.mod, "Publicação indisponível", 404)
    if not c.mod and row["author"] != c.uid:
        blocked = await c.rows("""SELECT 1 FROM blocks WHERE (blocker=? AND blocked=?) OR (blocker=? AND blocked=?)""",
                               c.uid, row["author"], row["author"], c.uid)
        require(not blocked, "Publicação indisponível", 404)
    return row


@endpoint("GET", "/posts")
async def posts(c, d):
    kind = d.get("kind", "all")
    require(kind in ("free", "game", "all"))
    rows = await c.rows("""SELECT p.id,p.title,p.publishedAt,p.drawing,a.nick,a.id authorId,d.round,
        (SELECT count(*) FROM post_likes l WHERE l.post=p.id) likes,
        (SELECT count(*) FROM comments cm WHERE cm.post=p.id AND cm.removedAt IS NULL) comments,
        EXISTS(SELECT 1 FROM post_likes l WHERE l.post=p.id AND l.user=?) liked
        FROM mural_posts p JOIN drawings d ON p.drawing=d.id JOIN users u ON u.id=d.author
        JOIN principals a ON a.id=u.id LEFT JOIN user_privacy pr ON pr.user=u.id
        WHERE p.state='visible' AND u.status='active' AND d.removedAt IS NULL
        AND (COALESCE(pr.showPosts,1)=1 OR u.id=? OR ?=1)
        AND (?='all' OR (d.round IS NULL)=?) AND instr(p.titleKey,?) AND (?='' OR a.nickKey=?)
        AND NOT EXISTS(SELECT 1 FROM blocks b WHERE
            (b.blocker=? AND b.blocked=u.id) OR (b.blocker=u.id AND b.blocked=?))
        ORDER BY p.publishedAt DESC,p.id DESC LIMIT 21 OFFSET ?""",
        c.uid, c.uid, int(c.mod), kind, int(kind == "free"), key(d.get("q", "")),
        d.get('nick', ''), d.get('nick', '').lower(), c.uid, c.uid, offset(d))
    for row in rows:
        row["liked"] = bool(row["liked"])
        row["stars"] = row["likes"]
    return page_result(rows)


@endpoint("GET", "/highlights")
async def highlights(c, d):
    stamp = now()
    since = stamp - 7 * 86400000
    recent = stamp - 2 * 86400000
    rows = await c.rows("""WITH scored AS (
        SELECT p.id,p.title,p.publishedAt,p.drawing,a.nick,a.id authorId,d.round,
          (SELECT count(*) FROM post_likes l WHERE l.post=p.id) likes,
          (SELECT count(*) FROM comments cm WHERE cm.post=p.id AND cm.removedAt IS NULL) comments,
          (SELECT count(*) FROM post_likes l WHERE l.post=p.id AND l.user<>d.author) valid_likes,
          (SELECT count(*) FROM post_likes l WHERE l.post=p.id AND l.user<>d.author
              AND l.createdAt>=?) recent_likes,
          EXISTS(SELECT 1 FROM post_likes l WHERE l.post=p.id AND l.user=?) liked
        FROM mural_posts p JOIN drawings d ON d.id=p.drawing JOIN users u ON u.id=d.author
        JOIN principals a ON a.id=u.id LEFT JOIN user_privacy pr ON pr.user=u.id
        WHERE p.state='visible' AND d.removedAt IS NULL AND u.status='active'
          AND p.publishedAt>=? AND p.publishedAt<=? AND COALESCE(pr.showPosts,1)=1
          AND NOT EXISTS(SELECT 1 FROM blocks b WHERE
              (b.blocker=? AND b.blocked=d.author) OR (b.blocker=d.author AND b.blocked=?))
    )
    SELECT *, (valid_likes*100 + recent_likes*10) score FROM scored
    WHERE valid_likes>=1 ORDER BY score DESC,publishedAt DESC,id DESC LIMIT 6""",
        recent, c.uid, since, stamp, c.uid, c.uid)
    for row in rows:
        row["stars"] = row["likes"]
        row["liked"] = bool(row["liked"])
        row["validLikes"] = row.pop("valid_likes")
        row["recentLikes"] = row["recent_likes"]
    return {"rows": rows, "criteria": "Curtidas únicas de outras contas nos últimos 7 dias; curtidas nas últimas 48h e publicações mais recentes desempatam. Curtidas da própria conta não pontuam."}


@endpoint("POST", "/posts/{number}/like", "user")
async def like(c, d, number):
    pid = integer(number)
    limit(c.s, ("like", c.uid), 120, 60)
    await interaction_post(c, pid)

    def add(db):
        db.execute("INSERT OR IGNORE INTO post_likes(post,user,createdAt) VALUES(?,?,?)", (pid, c.uid, now()))
        return db.execute("SELECT count(*) FROM post_likes WHERE post=?", (pid,)).fetchone()[0]
    count = await c.db.write(add)
    return {"post": pid, "likes": count, "stars": count, "liked": True}


@endpoint("DELETE", "/posts/{number}/like", "user")
async def unlike(c, d, number):
    pid = integer(number)
    await c.one("SELECT id FROM mural_posts WHERE id=?", pid)

    def remove(db):
        db.execute("DELETE FROM post_likes WHERE post=? AND user=?", (pid, c.uid))
        return db.execute("SELECT count(*) FROM post_likes WHERE post=?", (pid,)).fetchone()[0]
    count = await c.db.write(remove)
    return {"post": pid, "likes": count, "stars": count, "liked": False}


@endpoint("GET", "/posts/{number}/comments")
async def comments(c, d, number):
    pid = integer(number)
    await interaction_post(c, pid)
    rows = await c.rows("""SELECT cm.id,cm.author,cm.body,cm.createdAt,a.nick
        FROM comments cm JOIN users u ON u.id=cm.author JOIN principals a ON a.id=u.id
        WHERE cm.post=? AND cm.removedAt IS NULL AND u.status='active'
          AND NOT EXISTS(SELECT 1 FROM blocks b WHERE
            (b.blocker=? AND b.blocked=cm.author) OR (b.blocker=cm.author AND b.blocked=?))
        ORDER BY cm.createdAt ASC,cm.id ASC LIMIT 21 OFFSET ?""",
        pid, c.uid, c.uid, offset(d))
    rows = [dict(row, own=row["author"] == c.uid) for row in rows]
    return {"rows": rows[:20], "hasMore": len(rows) > 20}


@endpoint("POST", "/posts/{number}/comments", "user")
async def comment(c, d, number):
    pid = integer(number)
    limit(c.s, ("comment", c.uid), 30, 60)
    body = text(d.get("body"), 500)
    post = await interaction_post(c, pid)
    stamp = now()

    def store(db):
        mid = db.execute("""INSERT INTO comments(post,author,body,createdAt) VALUES(?,?,?,?)""",
                         (pid, c.uid, body, stamp)).lastrowid
        return mid
    mid = await c.db.write(store)
    if post["author"] != c.uid:
        await c.s.notify_social(post["author"], "comments", post=pid)
    await achievements.evaluate(c.s, [c.uid])
    return {"id": mid, "post": pid, "author": c.uid, "nick": c.me["nick"],
            "body": body, "createdAt": stamp, "own": True}


async def remove_comment(c, comment_id):
    rows = await c.rows("SELECT id,author,post,removedAt FROM comments WHERE id=?", comment_id)
    require(rows, "Comentário não encontrado", 404)
    row = rows[0]
    require(c.uid == row["author"] or c.mod, "Acesso negado", 403)
    if row["removedAt"] is not None:
        return {"removed": True}
    stamp = now()

    def store(db):
        db.execute("UPDATE comments SET removedAt=? WHERE id=? AND removedAt IS NULL", (stamp, comment_id))
        if c.mod and row["author"] != c.uid:
            db.execute("""INSERT INTO admin_audit(admin,action,targetType,targetId,reason,metadata,createdAt)
                VALUES(?,?,?,?,?,?,?)""", (c.uid, "remove_comment", "comment", comment_id,
                "Remoção de comentário pela moderação", "{}", stamp))
    await c.db.write(store)
    return {"removed": True}


@endpoint("DELETE", "/comments/{number}", "user")
async def delete_comment(c, d, number):
    return await remove_comment(c, integer(number))


@endpoint("DELETE", "/posts/{post}/comments/{number}", "user")
async def delete_post_comment(c, d, post, number):
    comment_id = integer(number)
    rows = await c.rows("SELECT post FROM comments WHERE id=?", comment_id)
    require(rows and rows[0]["post"] == integer(post), "Comentário não encontrado", 404)
    return await remove_comment(c, comment_id)


@endpoint("GET", "/search")
async def search(c, d):
    q = text(d.get("q"), 60, 2)
    return page_result(await c.rows("""SELECT nick FROM principals JOIN users USING(id)
        WHERE status='active' AND nickKey!=? AND instr(nickKey,?) ORDER BY nickKey LIMIT 21 OFFSET ?""",
        system.NICK_KEY, q.lower(), offset(d)))


@endpoint("POST", "/cases")
async def report(c, d):
    kind = d.get("kind")
    body = text(d.get("body"), 2000)
    public = secrets.token_hex(12)
    limit(c.s, ("case", c.ip), 10, 3600)
    if kind == "contact":
        limit(c.s, ("contact", c.ip), 5, 3600)
        columns = dict(contactName=text(d.get("name"), 80), contactEmail=email(d.get("email")))
        columns.update(kind=kind, body=body, author=None, state='open', createdAt=now(), publicKey=public)

        def create(db):
            keys = list(columns)
            db.execute(f"INSERT INTO cases({','.join(keys)}) VALUES({','.join('?' for _ in keys)})",
                       tuple(columns[key] for key in keys))
        await c.db.write(create)
        return {"protocol": public}
    require(c.user, "Faça login para continuar", 403)
    if kind == "report":
        target = integer(d.get("id"))
        field = d.get("target")
        if field == "user":
            field = "targetUser"
        require(field in ("targetUser", "message", "post", "room", "comment", "directMessage"),
                "Tipo de denúncia inválido.")

        def create(db):
            # A captura da cópia imutável e a criação do caso ocorrem na mesma transação.
            stamp = now()
            case_columns, ev_kind, reference, snapshot, author, original_created, context = \
                evidence_store.capture_report(db, field, target, c.uid, stamp)
            case_columns.update(kind="report", body=body, author=c.uid, state='open',
                                createdAt=stamp, publicKey=public)
            keys = list(case_columns)
            cid = db.execute(
                f"INSERT INTO cases({','.join(keys)}) VALUES({','.join('?' for _ in keys)})",
                tuple(case_columns[key] for key in keys)).lastrowid
            values = evidence_store.evidence_values(
                ev_kind, reference, snapshot, author, original_created, context, stamp)
            db.execute("""INSERT INTO report_evidence(caseId,kind,reference,snapshot,createdAt,
                author,originalCreatedAt,context) VALUES(?,?,?,?,?,?,?,?)""", (cid, *values))
        await c.db.write(create)
        return {"protocol": public}
    if kind == "suggest":
        columns = dict(category=integer(d.get("category")), proposedTerm=text(d.get("term")))
        require(normalize(columns["proposedTerm"]))
    elif kind == "dispute":
        row = await c.one("SELECT id FROM words WHERE category=? AND answerKey=? AND active",
                          integer(d.get("category")), normalize(text(d.get("term"))))
        columns = {"word": row["id"]}
    else:
        raise Invalid("Tipo inválido")
    columns.update(kind=kind, body=body, author=c.uid, state='open',
                   createdAt=now(), publicKey=public)

    def create(db):
        keys = list(columns)
        db.execute(f"INSERT INTO cases({','.join(keys)}) VALUES({','.join('?' for _ in keys)})",
                   tuple(columns[key] for key in keys))
    await c.db.write(create)
    return {"protocol": public}


@endpoint("GET", "/cases", "mod")
async def queue(c, d):
    return page_result(await c.rows("""SELECT c.*,m.body evidence,p.title,p.drawing,
        cm.body commentBody,cm.removedAt commentRemovedAt,
        w.term,r.name roomName,a.nick targetName,
        (SELECT count(*) FROM report_evidence e WHERE e.caseId=c.id) evidenceCount
        FROM cases c
        LEFT JOIN messages m ON m.id=c.message LEFT JOIN mural_posts p ON p.id=c.post
        LEFT JOIN comments cm ON cm.id=c.comment
        LEFT JOIN rooms r ON r.id=c.room LEFT JOIN principals a ON a.id=c.targetUser
        LEFT JOIN words w ON w.id=c.word WHERE c.state='open' ORDER BY c.id DESC LIMIT 21 OFFSET ?""", offset(d)))


@endpoint("POST", "/cases/{number}/resolve", "mod")
async def resolve(c, d, number):
    cid, action, reason = integer(number), d.get("action"), text(d.get("reason"), 2000)

    def decide(db):
        row = db.execute("""SELECT post,message,targetUser,category,proposedTerm,word,comment,
            author,kind,publicKey FROM cases WHERE id=? AND state='open'""", (cid,)).fetchone()
        require(row, "Caso encerrado", 409)
        post, message, user, category, term, word, comment_id, author, kind, public_key = row
        if action == "hide" and post:
            db.execute("UPDATE mural_posts SET state='hidden',updatedAt=? WHERE id=?", (now(), post))
        elif action == "hide" and message:
            db.execute("UPDATE messages SET removedAt=? WHERE id=?", (now(), message))
        elif action == "hide" and comment_id:
            db.execute("UPDATE comments SET removedAt=? WHERE id=? AND removedAt IS NULL", (now(), comment_id))
        elif action == "disable" and user and user != c.uid:
            require(db.execute("UPDATE users SET status='disabled' WHERE id=? AND role='user'", (user,)).rowcount)
            db.execute("UPDATE user_sessions SET revokedAt=? WHERE principal=?", (now(), user))
        elif action == "addWord" and category:
            db.execute("INSERT INTO words(category,term,answerKey,difficulty,active) VALUES(?,?,?,1,1)",
                       (category, term, normalize(term)))
        elif action == "disableWord" and word:
            db.execute("UPDATE words SET active=0 WHERE id=?", (word,))
        else:
            require(action in ("reject", "resolve"))
        db.execute("UPDATE cases SET state=?,assignee=?,closedAt=? WHERE id=?",
                   ("rejected" if action == "reject" else "resolved", c.uid, now(), cid))
        db.execute("INSERT INTO case_actions(caseId,actor,action,reason,createdAt) VALUES(?,?,?,?,?)",
                   (cid, c.uid, action, reason, now()))
        stamp = now()
        db.execute("""INSERT INTO admin_audit(admin,action,targetType,targetId,reason,metadata,createdAt)
            VALUES(?,?,?,?,?,?,?)""", (c.uid, f"case_{action}", "case", cid, reason, "{}", stamp))
        notification = None
        if kind == "report" and author:
            body = system.format_decision(public_key, action, reason)
            notification = system.send_system_message(db, author, body, stamp)
        return user, message, comment_id, notification
    user, message, comment_id, notification = await c.db.write(decide)
    if notification:
        await c.s.notify_social(notification["recipient"], "message", message=notification)
    if action == "disable":
        await c.s.revoke_connections(user)
    if message and action == "hide":
        for match in list(c.s.games.values()):
            async with match.lock:
                if not any(m["id"] == message for m in match.chat):
                    continue
                match.chat = [m for m in match.chat if m["id"] != message]
                await match.broadcast({"type": "hide", "id": message})
