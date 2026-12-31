import json
import secrets
from datetime import datetime, timedelta, timezone

from .accounts import email
from .api import Invalid, endpoint, integer, limit, nick, require, text
from .drawing import validate
from .engine import normalize
from .migrate import key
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
    return {"rows": rows[:20], "hasMore": len(rows)>20, **extra}


def offset(d):
    return 20*(integer(d.get("page",1),1,100000)-1)


@endpoint("GET","/me")
async def me(c,d):
    code = next((code for code,match in c.s.games.items() if match.admitted(c.session)),None)
    return dict(c.me,room=code)


@endpoint("GET","/users/{login}")
async def profile(c,d,login):
    row = await c.one(TOTALS+"""SELECT p.id,p.nick,u.name,u.avatar IS NOT NULL avatar,p.createdAt,
        coalesce(points,0) points,coalesce(wins,0) wins,coalesce(games,0) games
        FROM users u JOIN principals p USING(id) LEFT JOIN totals t ON t.principal=u.id
        WHERE p.nickKey=? AND u.status='active'""",0,0,0,nick(login).lower())
    if row["id"] != c.uid:
        row.pop("name")
    row["history"] = await c.rows("""SELECT g.endedAt,g.winner=gp.principal victory,
        coalesce(json_extract(g.config,'$.name'),r.name) name,
        g.rankedCategory IS NOT NULL AND gp.abandonedAt IS NULL ranked,
        coalesce(sum(s.points),0) points FROM game_players gp JOIN games g ON g.id=gp.game
        JOIN rooms r ON r.id=g.room LEFT JOIN scores s ON s.game=g.id AND s.principal=gp.principal
        WHERE gp.principal=? AND g.state='finished' AND (? OR (r.visibility='public'
        AND json_extract(g.config,'$.visibility')='public'))
        GROUP BY g.id ORDER BY g.endedAt DESC,g.id DESC LIMIT 10""",row["id"],int(row["id"]==c.uid))
    return row


@endpoint("GET","/ranking")
async def ranking(c,d):
    today = datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
    dates = dict(day=today,week=today-timedelta(days=today.weekday()),
                 month=today.replace(day=1),year=today.replace(month=1,day=1))
    period = d.get("period","day")
    require(period in dates or period=="all")
    start = int(dates[period].timestamp()*1000) if period in dates else 0
    category = integer(d.get('category',0),0)
    order = "wins" if d.get("metric")=="wins" else "points"
    rows = await c.rows(TOTALS+"""SELECT nick,points,wins,games FROM totals JOIN users u ON u.id=principal
        JOIN principals p ON p.id=u.id WHERE status='active' AND instr(nickKey,?)
        ORDER BY """ + order + " DESC,nickKey LIMIT 21 OFFSET ?",start,category,category,
        d.get("q","").lower(),offset(d))
    last = await c.rows("""SELECT nick FROM games g JOIN users u ON u.id=g.winner JOIN principals p ON p.id=u.id
        WHERE g.state='finished' AND g.rankedCategory IS NOT NULL AND u.status='active'
        AND g.endedAt>=? AND (?=0 OR g.rankedCategory=?)
        ORDER BY g.endedAt DESC,g.id DESC LIMIT 1""",start,category,category)
    return page_result(rows,winner=last[0]["nick"] if last else None)


@endpoint("POST","/drawings","user")
async def save(c,d):
    limit(c.s,("save",c.uid),10,60)
    data = validate(d.get("operations"))

    def store(db):
        count,size = db.execute("""SELECT count(*),coalesce(sum(length(operations)),0)
            FROM drawings WHERE author=? AND round IS NULL""",(c.uid,)).fetchone()
        require(count<100 and size+len(data)<=16777216,"Limite de 100 desenhos ou 16 MiB")
        return db.execute("""INSERT INTO drawings(author,operations,revision,createdAt,updatedAt)
            VALUES(?,?,1,?,?)""",(c.uid,data,now(),now())).lastrowid

    return {"id":await c.db.write(store)}


@endpoint("GET","/drawings","user")
async def mine(c,d):
    return page_result(await c.rows("""SELECT d.id,d.createdAt,d.round,p.id post,gr.termSnapshot title
        FROM drawings d LEFT JOIN mural_posts p ON p.drawing=d.id AND p.state='visible'
        LEFT JOIN game_rounds gr ON gr.id=d.round LEFT JOIN games g ON g.id=gr.game
        WHERE d.author=? AND d.removedAt IS NULL AND (d.round IS NULL OR
        (g.state='finished' AND json_extract(g.config,'$.visibility')='public'))
        ORDER BY d.id DESC LIMIT 21 OFFSET ?""",c.uid,offset(d)))


@endpoint("GET","/games/{number}/drawings")
async def game_drawings(c,d,number):
    game_id = integer(number)
    await c.one("SELECT id FROM games WHERE id=? AND state='finished'", game_id)
    rows = await c.rows("""SELECT d.round,gr.ordinal,gr.termSnapshot word,d.operations
        FROM drawings d JOIN game_rounds gr ON gr.id=d.round
        WHERE gr.game=? AND d.author=? AND d.removedAt IS NULL
        ORDER BY gr.ordinal""", game_id, c.uid)
    return {"game": game_id, "drawings": [
        {"round": row["round"], "ordinal": row["ordinal"], "word": row["word"],
         "operations": json.loads(row["operations"])} for row in rows]}


@endpoint("GET","/drawings/{number}")
async def drawing(c,d,number):
    row = await c.one("""SELECT d.operations FROM drawings d LEFT JOIN mural_posts p ON p.drawing=d.id
        JOIN users u ON u.id=d.author WHERE d.id=? AND d.removedAt IS NULL
        AND ((p.state='visible' AND u.status='active') OR d.author=? OR ?)""",integer(number),c.uid,int(c.mod))
    return {"operations":json.loads(row["operations"])}


@endpoint("POST","/posts","user")
async def publish(c,d):
    limit(c.s,("post",c.uid),10,60)
    drawing_id = integer(d.get("drawing"))

    def post(db):
        row = db.execute("""SELECT d.round,gr.termSnapshot FROM drawings d
            LEFT JOIN game_rounds gr ON gr.id=d.round LEFT JOIN games g ON gr.game=g.id
            WHERE d.id=? AND author=? AND removedAt IS NULL AND (d.round IS NULL OR
            (g.state='finished' AND gr.state='closed' AND json_extract(g.config,'$.visibility')='public'))""",
            (drawing_id,c.uid)).fetchone()
        require(row, "Publicação não permitida",403)
        title = row[1] if row[0] else text(d.get("title"),100)
        result = db.execute("""INSERT INTO mural_posts(drawing,title,titleKey,state,publishedAt,updatedAt)
            VALUES(?,?,?,'visible',?,?) ON CONFLICT(drawing) DO UPDATE SET title=excluded.title,
            titleKey=excluded.titleKey,state='visible',publishedAt=excluded.publishedAt,updatedAt=excluded.updatedAt
            WHERE state='withdrawn' RETURNING id""",(drawing_id,title,key(title),now(),now())).fetchone()
        require(result,"Publicação já realizada ou moderada",409)
        return result[0]
    return {"id":await c.db.write(post)}


@endpoint("DELETE","/posts/{number}","user")
async def withdraw(c,d,number):
    require(await c.execute("""UPDATE mural_posts SET state='withdrawn',updatedAt=? WHERE id=?
        AND state='visible' AND drawing IN (SELECT id FROM drawings WHERE author=?)""",
        now(),integer(number),c.uid),"Acesso negado",403)


@endpoint("GET","/posts")
async def posts(c,d):
    kind = d.get("kind","all")
    require(kind in ("free","game","all"))
    return page_result(await c.rows("""SELECT p.id,p.title,p.publishedAt,p.drawing,a.nick,d.round
        FROM mural_posts p JOIN drawings d ON p.drawing=d.id JOIN users u ON u.id=d.author
        JOIN principals a ON a.id=u.id WHERE p.state='visible' AND u.status='active' AND d.removedAt IS NULL
        AND (?='all' OR (d.round IS NULL)=?) AND instr(p.titleKey,?) AND (?='' OR a.nickKey=?)
        ORDER BY p.publishedAt DESC,p.id DESC LIMIT 21 OFFSET ?""",
        kind,int(kind=="free"),key(d.get("q","")),d.get('nick',''),d.get('nick','').lower(),offset(d)))


@endpoint("GET","/search")
async def search(c,d):
    q = text(d.get("q"),60,2)
    return page_result(await c.rows("""SELECT nick FROM principals JOIN users USING(id)
        WHERE status='active' AND instr(nickKey,?) ORDER BY nickKey LIMIT 21 OFFSET ?""",q.lower(),offset(d)))


@endpoint("POST","/cases")
async def report(c,d):
    kind = d.get("kind")
    body = text(d.get("body"),2000)
    public = secrets.token_hex(12)
    limit(c.s,("case",c.ip),10,3600)
    columns = {}
    if kind=="contact":
        limit(c.s,("contact",c.ip),5,3600)
        columns = dict(contactName=text(d.get("name"),80),contactEmail=email(d.get("email")))
    else:
        require(c.user,"Faça login para continuar",403)
        if kind=="report":
            target = integer(d.get("id"))
            field = d.get("target")
            require(field in ("targetUser","message","post","room"))
            if field=="message":
                await c.one("""SELECT 1 FROM messages m JOIN room_members rm ON m.room=rm.room
                    WHERE m.id=? AND rm.principal=? AND rm.joinedAt<=m.createdAt AND
                    (rm.leftAt IS NULL OR rm.leftAt>=m.createdAt)""",target,c.uid)
            if field=="post":
                await c.one("SELECT 1 FROM mural_posts WHERE id=? AND state='visible'",target)
            if field=="room":
                await c.one("""SELECT id FROM rooms WHERE id=? AND (visibility='public' OR owner=?
                    OR EXISTS(SELECT 1 FROM room_members WHERE room=? AND principal=?))""",
                    target,c.uid,target,c.uid)
            if field=="targetUser":
                await c.one("SELECT 1 FROM users WHERE id=? AND status='active'",target)
            columns[field] = target
        elif kind=="suggest":
            columns = dict(category=integer(d.get("category")), proposedTerm=text(d.get("term")))
            require(normalize(columns["proposedTerm"]))
        elif kind=="dispute":
            row = await c.one("SELECT id FROM words WHERE category=? AND answerKey=? AND active",
                              integer(d.get("category")),normalize(text(d.get("term"))))
            columns["word"] = row["id"]
        else:
            raise Invalid("Tipo inválido")
    columns.update(kind=kind,body=body,author=c.uid if c.user else None,state='open',createdAt=now(),publicKey=public)
    await c.execute(f"INSERT INTO cases({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",*columns.values())
    return {"protocol":public}


@endpoint("GET","/cases","mod")
async def queue(c,d):
    return page_result(await c.rows("""SELECT c.*,m.body evidence,p.title,p.drawing,w.term,
        r.name roomName,a.nick targetName FROM cases c
        LEFT JOIN messages m ON m.id=c.message LEFT JOIN mural_posts p ON p.id=c.post
        LEFT JOIN rooms r ON r.id=c.room LEFT JOIN principals a ON a.id=c.targetUser
        LEFT JOIN words w ON w.id=c.word WHERE c.state='open' ORDER BY c.id LIMIT 21 OFFSET ?""",offset(d)))


@endpoint("POST","/cases/{number}/resolve","mod")
async def resolve(c,d,number):
    cid,action,reason = integer(number),d.get("action"),text(d.get("reason"),2000)

    def decide(db):
        row = db.execute("""SELECT post,message,targetUser,category,proposedTerm,word FROM cases
            WHERE id=? AND state='open'""",(cid,)).fetchone()
        require(row,"Caso encerrado",409)
        post,message,user,category,term,word = row
        if action=="hide" and post:
            db.execute("UPDATE mural_posts SET state='hidden',updatedAt=? WHERE id=?",(now(),post))
        elif action=="hide" and message:
            db.execute("UPDATE messages SET removedAt=? WHERE id=?",(now(),message))
        elif action=="disable" and user and user!=c.uid:
            require(db.execute("UPDATE users SET status='disabled' WHERE id=? AND role='user'",(user,)).rowcount)
            db.execute("UPDATE user_sessions SET revokedAt=? WHERE principal=?",(now(),user))
        elif action=="addWord" and category:
            db.execute("INSERT INTO words(category,term,answerKey,difficulty,active) VALUES(?,?,?,1,1)",
                       (category,term,normalize(term)))
        elif action=="disableWord" and word:
            db.execute("UPDATE words SET active=0 WHERE id=?",(word,))
        else:
            require(action in ("reject","resolve"))
        db.execute("UPDATE cases SET state=?,assignee=?,closedAt=? WHERE id=?",
                   ("rejected" if action=="reject" else "resolved",c.uid,now(),cid))
        db.execute("INSERT INTO case_actions(caseId,actor,action,reason,createdAt) VALUES(?,?,?,?,?)",
                   (cid,c.uid,action,reason,now()))
        return user,message
    user,message = await c.db.write(decide)
    if action=="disable":
        await c.s.revoke_connections(user)
    if message and action=="hide":
        for match in list(c.s.games.values()):
            async with match.lock:
                if not any(m["id"]==message for m in match.chat):
                    continue
                match.chat = [m for m in match.chat if m["id"]!=message]
                await match.broadcast({"type":"hide","id":message})
