import json
import secrets

from . import system
from .api import endpoint, integer, limit, nick, require, text
from .engine import Match, Player
from .auth import digest
from .migrate import key
from .util import now

ROOMS = """SELECT r.id,r.publicKey,r.name,r.owner,coalesce(p.nick,'Sistema') creator,r.kind,r.visibility,
r.passwordHash IS NOT NULL protected,r.capacity,r.target,r.drawSec,r.intervalSec,r.difficulty,r.toolkit,r.revision,
(SELECT json_group_array(c.name) FROM room_categories rc JOIN categories c ON c.id=rc.category WHERE rc.room=r.id) themes,
(SELECT json_group_array(category) FROM room_categories WHERE room=r.id) categories,
(SELECT count(*) FROM room_members WHERE room=r.id AND leftAt IS NULL) occupied
FROM rooms r LEFT JOIN principals p ON p.id=r.owner WHERE r.archivedAt IS NULL"""


def describe(c, row):
    match = c.s.games.get(row["publicKey"])
    row.update(themes=json.loads(row["themes"]), categories=json.loads(row["categories"]),
               editable=c.mod or row["owner"]==c.uid, phase=match.phase if match else "waiting",
               joined=bool(match and match.admitted(c.session)))
    return row


@endpoint("GET", "/categories")
async def categories(c, d):
    return {"categories": await c.rows("SELECT id,name FROM categories WHERE active ORDER BY nameKey")}


@endpoint("GET", "/rooms")
async def rooms(c, d):
    category = integer(d.get("category",0),0)
    q = key(d.get("q","").strip())
    result = await c.rows(ROOMS + """ AND (visibility='public' OR owner=? OR ?)
        AND instr(nameKey,?) AND (?=0 OR r.id IN (SELECT room FROM room_categories WHERE category=?))
        ORDER BY r.kind DESC,r.id""", c.uid, int(c.mod), q, category,category)
    current = next((code for code,m in c.s.games.items() if m.admitted(c.session)), None)
    return {"rooms":[describe(c,r) for r in result],"current":current}


@endpoint("GET", "/rooms/{code}")
async def detail(c, d, code):
    return describe(c, await c.one(ROOMS+" AND r.publicKey=?",code))


@endpoint("POST", "/rooms", "user")
@endpoint("PATCH", "/rooms/{code}", "user")
async def save(c, d, code=None):
    limit(c.s, ("configure",c.uid), 12, 60)
    name = text(d.get('name'),40,3)
    cats = d.get("categories")
    require(isinstance(cats,list) and 1<=len(cats)<=5)
    cats = [integer(v) for v in cats]
    require(len(set(cats))==len(cats))
    capacity, target = integer(d.get('capacity'),2,12),integer(d.get('target'),50,500)
    draw, interval = integer(d.get('drawSec'),30,180),integer(d.get('intervalSec'),5,30)
    level = integer(d.get('difficulty'),0,3)
    visibility, toolkit = d.get('visibility'), d.get('toolkit')
    require(visibility in ('public','private') and toolkit in ('basic','full'))
    hashed = await c.s.passwords.hash(text(d['password'],128,8)) if d.get('password') else None
    public = code or secrets.token_urlsafe(16)
    require(type(d.get("clearPassword",False)) is bool or d.get("clearPassword")=="on")

    def persist(db):
        for category in cats:
            count = db.execute("""SELECT count(*) FROM words w JOIN categories t ON t.id=w.category
                WHERE category=? AND w.active AND t.active AND (?=0 OR difficulty=?)""", (category,level,level)).fetchone()
            require(count[0]>=10, "Cada tema precisa de dez palavras nesse nível")
        values = (name,key(name),visibility,hashed,capacity,target,draw,interval,level,toolkit)
        if code:
            row = db.execute("SELECT id,owner,kind,passwordHash FROM rooms WHERE publicKey=? AND archivedAt IS NULL",
                             (code,)).fetchone()
            require(row and (c.mod or row[1]==c.uid), "Sem permissão",403)
            rid = row[0]
            require(not db.execute("SELECT 1 FROM room_members WHERE room=? AND leftAt IS NULL",(rid,)).fetchone(),
                    "Esvazie a sala antes de editar",409)
            if row[2]=="standard":
                require(len(cats)==1 and not hashed and visibility=="public")
            if hashed is None and not d.get("clearPassword"):
                values = values[:3]+(row[3],)+values[4:]
            require(visibility=='public' or values[3],"Defina uma senha privada")
            require(db.execute("""UPDATE rooms SET name=?,nameKey=?,visibility=?,passwordHash=?,capacity=?,
                target=?,drawSec=?,intervalSec=?,difficulty=?,toolkit=?,revision=revision+1
                WHERE id=? AND revision=?""", (*values,rid,integer(d.get('revision')))).rowcount,"Sala alterada",409)
            db.execute("DELETE FROM room_categories WHERE room=?", (rid,))
        else:
            require(visibility=='public' or hashed, "Defina uma senha privada")
            rid = db.execute("""INSERT INTO rooms(name,nameKey,visibility,passwordHash,capacity,target,drawSec,
                intervalSec,difficulty,toolkit,kind,publicKey,owner,revision,createdAt)
                VALUES(?,?,?,?,?,?,?,?,?,?,'created',?,?,1,?)""",(*values,public,c.uid,now())).lastrowid
        db.executemany("INSERT INTO room_categories VALUES(?,?)",[(rid,n) for n in cats])

    async with c.s.admission:
        await c.db.write(persist)
        c.s.games.pop(public,None)
    return {"publicKey":public}


@endpoint("POST","/rooms/{code}/join")
async def join(c, d, code):
    limit(c.s, ("join",c.ip), 30,60)
    room = await detail(c,d,code)
    if room["joined"]:
        return {"publicKey":code}
    if room['protected']:
        limit(c.s, ("password",c.uid),10,60)
        hashed = await c.one("SELECT passwordHash FROM rooms WHERE id=?",room["id"])
        require(await c.s.passwords.verify(hashed["passwordHash"],text(d.get("password"),128)),
                "Senha da sala inválida",403)
    login = c.me["nick"] if c.user else nick(d.get('nick'))
    require(not (not c.user and system.is_reserved_nick(login)), "Este nick é reservado.", 409)
    require(c.user or c.me["kind"] in ("guest","anon"))
    rid = room["id"]

    def admit(db):
        require(db.execute("""SELECT 1 FROM user_sessions WHERE digest=? AND principal=?
            AND revokedAt IS NULL AND expiresAt>?""",(digest(c.session.secret),c.uid,now())).fetchone(),
            "Sessão encerrada",401)
        require(not db.execute("SELECT 1 FROM room_members WHERE principal=? AND leftAt IS NULL",
                               (c.uid,)).fetchone(),"Saia da sala anterior antes de entrar.",409)
        require(db.execute("SELECT 1 FROM rooms WHERE id=? AND revision=? AND archivedAt IS NULL",
                           (rid,room["revision"])).fetchone(),"Recarregue a sala",409)
        require(not db.execute("SELECT 1 FROM room_blocks WHERE room=? AND principal=? AND until>?",
                              (rid,c.uid,now())).fetchone(),"Entrada bloqueada",403)
        require(db.execute("SELECT count(*) FROM room_members WHERE room=? AND leftAt IS NULL",
                           (rid,)).fetchone()[0]<room["capacity"],"Sala cheia",409)
        if not c.user:
            db.execute("UPDATE principals SET kind='guest',nick=?,nickKey=? WHERE id=? AND kind!='user'",
                       (login,login.lower(),c.uid))
        return db.execute("INSERT INTO room_members(room,principal,joinedAt) VALUES(?,?,?)",
                          (rid,c.uid,now())).lastrowid

    async with c.s.admission:
        match = c.s.games.get(code) or Match(c.s,room)
        async with match.lock:
            require(c.uid not in match.players or match.admitted(c.session),
                    "Esta conta está na sala em outra sessão.",409)
            if c.uid not in match.players:
                member = await c.db.write(admit)
                match.players[c.uid] = Player(c.uid,member,login,c.user,match.clock()+10,digest(c.session.secret))
                c.s.games[code] = match
    if c.user:
        await c.s.notify_presence(c.uid)
    return {"publicKey":code}


@endpoint("POST","/rooms/{code}/leave")
@endpoint("POST","/rooms/{code}/kick","user")
async def leave(c, d, code):
    match = c.s.games.get(code)
    require(match,"Sala inativa",404)
    kick = c.request.path.endswith("/kick")
    async with match.lock:
        await match.advance()
        uid = c.uid
        require(kick or match.admitted(c.session),"Sem acesso ao assento",403)
        if kick:
            require(c.mod or match.cfg["owner"]==uid,"Sem permissão",403)
            uid = integer(d.get("id"))
            require(uid in match.players and uid != c.uid)
            await c.execute("INSERT OR REPLACE INTO room_blocks VALUES(?,?,?,?,?,?)",
                            match.id,uid,c.uid,text(d.get("reason"),500),now(),now()+600000)
        await match.remove(uid,"kick" if kick else "leave")


@endpoint("DELETE","/rooms/{code}","user")
async def archive(c,d,code):
    async with c.s.admission:
        room = await detail(c,d,code)
        require(room["editable"],"Sem permissão",403)
        match = c.s.games.get(code)
        if match:
            async with match.lock:
                require(not match.pending,"Resultado aguardando gravação",503)
                await c.execute("UPDATE rooms SET archivedAt=? WHERE id=?",now(),room["id"])
                c.s.games.pop(code,None)
                if match.game and not match.done:
                    await match.abort()
                for uid in list(match.players):
                    await match.remove(uid,"closed")
        else:
            await c.execute("UPDATE rooms SET archivedAt=? WHERE id=?",now(),room["id"])
