import asyncio
import json
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass

from .api import limit, require, text
from .auth import digest
from .drawing import points, validate
from .migrate import key
from .util import now, log


def normalize(value):
    return ' '.join(re.sub(r'[\W_]+', ' ', key(value)).split())


@dataclass
class Player:
    uid: int
    member: int
    nick: str
    account: bool
    expires: float
    session_key: bytes
    ws: object = None
    ready: bool = False
    score: int = 0
    hits: int = 0
    guessed: bool = False
    sequence: int = 0


class Match:
    def __init__(self, service, config):
        self.service = service
        self.db = service.db
        self.cfg = config
        self.id = config["id"]
        self.lock = asyncio.Lock()
        self.players = {}
        self.chat = []
        self.clock = time.monotonic
        self.version = 0
        self.reset()

    def reset(self):
        self.pending = None
        self.phase = "waiting"
        self.game = self.round = self.artist = self.winner = None
        self.deadline = 0
        self.done = False
        self.roster = []
        self.board = []
        self.redo_stack = []
        self.used = set()
        self.turn = 0
        self.word = None
        for p in self.players.values():
            p.ready = p.guessed = False
            p.score = p.hits = 0

    def active(self):
        return [p for p in self.roster if self.players.get(p.uid) is p]

    def connected(self):
        return [p for p in self.active() if p.ws]

    def admitted(self, session):
        player = self.players.get(session.principal)
        return bool(player and player.session_key == digest(session.secret))

    async def send(self, p, event):
        if not p.ws:
            return
        try:
            await asyncio.wait_for(p.ws.send_json(event), .5)
        except (ConnectionError, TimeoutError, RuntimeError):
            asyncio.create_task(p.ws.close(code=1013))
            p.ws = None
            p.expires = self.clock() + 30

    async def broadcast(self, event):
        self.version += 1
        await asyncio.gather(*(self.send(p, dict(event, version=self.version)) for p in self.players.values()))

    async def state(self):
        self.version += 1
        event = dict(type="state", version=self.version, phase=self.phase,
                     game=self.game, round=self.round, artist=self.artist,
                     winner=self.winner if self.phase=="result" else None,
                     winnerName=next((p.nick for p in self.roster if p.uid==self.winner),None)
                     if self.phase=="result" else None,
                     remaining=max(0, self.deadline-self.clock()), theme=self.word[3] if self.word else None,
                     players=[dict(nick=p.nick, id=p.uid, online=bool(p.ws), ready=p.ready,
                                   playing=p in self.active(), score=p.score, guessed=p.guessed)
                              for p in self.players.values()])
        await asyncio.gather(*(self.send(p, dict(event, you=p.uid,
            word=self.word[1] if self.word and (p.uid == self.artist or self.phase in ("interval","result")) else None))
            for p in self.players.values()))

    async def attach(self, session, ws):
        async with self.lock:
            await self.advance()
            require(self.admitted(session), "Entre na sala novamente", 403)
            uid = session.principal
            p = self.players.get(uid)
            require(p, "Entre na sala novamente")
            if p.ws:
                asyncio.create_task(p.ws.close(code=1008))
            p.ws, p.sequence = ws, 0
            self.redo_stack = []
            await self.send(p, dict(type="snapshot", messages=[]))
            for message in self.chat[-30:]:
                await self.send(p,message)
            payload = json.dumps(self.board, separators=(',', ':'))
            for start in range(0, len(payload), 24000):
                await self.send(p, {"type":"board", "part":payload[start:start+24000]})
            await self.state()

    async def detach(self, uid, ws):
        async with self.lock:
            p = self.players.get(uid)
            if p and p.ws is ws:
                p.ws = None
                p.expires = self.clock()+30
                if uid == self.artist:
                    self.pen = False
                await self.advance()
                await self.state()

    async def remove(self, uid, reason):
        require(not self.pending, "Resultado aguardando gravação",503)
        p = self.players.get(uid)
        if not p:
            return

        def leave(db):
            db.execute("UPDATE room_members SET leftAt=?,reason=? WHERE id=?", (now(), reason, p.member))
            if self.game and not self.done:
                db.execute("UPDATE game_players SET abandonedAt=? WHERE member=? AND game=?", (now(), p.member,self.game))
            if not p.account:
                db.execute("UPDATE principals SET nick=NULL,nickKey=NULL,kind='anon' WHERE id=?", (uid,))

        await self.db.write(leave)
        del self.players[uid]
        await self.service.notify_presence(uid)
        if p.ws:
            asyncio.create_task(p.ws.close(code=1000))
        if not self.players:
            self.chat.clear()
            if self.done or self.game is None:
                self.reset()
        if self.game and not self.done:
            if len(self.active()) < 2:
                await self.abort()
            elif self.phase == "drawing" and (uid == self.artist or self.complete()):
                await self.finish("departure")
        if self.phase == "countdown" and sum(bool(m.ready and m.ws) for m in self.players.values()) < 2:
            self.phase, self.deadline = "waiting", 0
        await self.state()

    async def abort(self):
        def cancel(db):
            db.execute("UPDATE game_rounds SET endedAt=?,reason='abort',state='cancelled' WHERE game=? AND state='open'",
                       (now(), self.game))
            db.execute("UPDATE games SET endedAt=?,state='interrupted' WHERE id=? AND state='running'",
                       (now(), self.game))
        await self.db.write(cancel)
        self.reset()
        await self.broadcast({"type":"clear"})

    async def start(self, ready):
        level = self.cfg["difficulty"]
        self.pool = await self.db.query("""SELECT w.id,w.term,w.answerKey,c.name FROM words w
            JOIN categories c ON c.id=w.category JOIN room_categories rc ON rc.category=c.id
            WHERE rc.room=? AND w.active AND c.active AND (?=0 OR w.difficulty=?)""", (self.id, level, level))
        if any(sum(w[3] == t for w in self.pool)<10 for t in self.cfg["themes"]):
            self.reset()
            await self.broadcast({"type":"error","code":"Tema com menos de dez palavras"})
            return
        self.roster = ready
        ranked = self.cfg["kind"] == "standard" and sum(p.account for p in ready)>=2

        def create(db):
            game = db.execute("""INSERT INTO games(room,config,rankedCategory,state,startedAt)
                VALUES(?,?,?,'running',?)""", (self.id, json.dumps(self.cfg),
                self.cfg["categories"][0] if ranked else None, now())).lastrowid
            db.executemany("""INSERT INTO game_players(game,principal,room,member,position,nickSnapshot)
                VALUES(?,?,?,?,?,?)""", [(game,p.uid,self.id,p.member,i,p.nick) for i,p in enumerate(ready,1)])
            return game

        self.game = await self.db.write(create)
        await self.next_turn()

    async def next_turn(self):
        size = len(self.roster)
        while self.turn < size*5 and self.roster[self.turn % size] not in self.connected():
            self.turn += 1
        if self.turn >= size*5:
            await self.end_game()
            return
        artist = self.roster[self.turn % size].uid
        available = [w for w in self.pool if w[2] not in self.used]
        if not available:
            self.used.clear()
            available = [w for w in self.pool if w != self.word]
        theme = secrets.choice(list({w[3] for w in available}))
        word = secrets.choice([w for w in available if w[3] == theme])
        duration = self.cfg["drawSec"]
        stamp = now()
        self.round = await self.db.write(lambda db: db.execute("""INSERT INTO game_rounds
            (game,ordinal,cycle,artist,word,termSnapshot,answerKey,startedAt,deadline,state)
            VALUES(?,?,?,?,?,?,?,?,?,'open')""", (self.game,self.turn+1,1+self.turn//size,
            artist,*word[:3],stamp,stamp+duration*1000)).lastrowid)
        self.artist, self.word = artist, word
        self.used.add(word[2])
        self.turn += 1
        self.phase = "drawing"
        self.started = self.clock()
        self.deadline = self.started + duration
        self.board, self.answers = [], []
        self.redo_stack = []
        self.strokes = self.point_count = self.bytes = 0
        self.pen = False
        for p in self.players.values():
            p.guessed = False
        await self.broadcast({"type":"clear"})

    def complete(self):
        return all(p.guessed or p.uid == self.artist for p in self.active())

    def best(self):
        ordered = sorted(self.active(), key=lambda p:(-p.score,-p.hits))
        return ordered[0].uid if ordered and any(p.hits for p in ordered) else None

    async def end_game(self):
        self.winner = self.best()
        await self.db.write(lambda db: db.execute(
            "UPDATE games SET endedAt=?,state='finished',winner=? WHERE id=? AND state='running'",
            (now(), self.winner,self.game)).rowcount)
        self.done = True
        self.phase, self.deadline = "result", self.clock()+10

    async def finish(self, reason):
        final = self.turn >= 5*len(self.roster) or any(p.score>=self.cfg["target"] for p in self.active())
        winner = self.best() if final else None
        data = validate(self.board) if self.board else None

        def commit(db):
            require(db.execute("""UPDATE game_rounds SET state='closed',reason=?,endedAt=?
                WHERE id=? AND state='open'""", (reason,now(),self.round)).rowcount)
            for uid, seq, body, stamp, elapsed, score in self.answers:
                guess = db.execute("""INSERT INTO guesses(round,game,principal,commandKey,body,
                    receivedAt,elapsedMs,correct) VALUES(?,?,?,?,?,?,?,?)""",
                    (self.round,self.game,uid,str(seq),body,stamp,elapsed,int(bool(score)))).lastrowid
                if score:
                    for target, kind, amount in [(uid,'guess',score),(self.artist,'artist',5)]:
                        db.execute("INSERT INTO scores(round,game,principal,guess,kind,points) VALUES(?,?,?,?,?,?)",
                                   (self.round,self.game,target,guess,kind,amount))
            if data:
                db.execute("""INSERT INTO drawings(author,round,operations,revision,createdAt,updatedAt)
                    VALUES(?,?,?,1,?,?)""", (self.artist,self.round,data,now(),now()))
            if final:
                db.execute("UPDATE games SET state='finished',winner=?,endedAt=? WHERE id=?",
                           (winner,now(),self.game))

        self.pending = (commit, winner, final)
        await self.flush_result()

    async def flush_result(self):
        commit, winner, final = self.pending
        until = time.monotonic()+5
        while True:
            try:
                await self.db.write(commit)
                break
            except sqlite3.OperationalError as exc:
                transient = getattr(exc,"sqlite_errorcode",None) in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED)
                if transient and time.monotonic()+3.1 < until:
                    await asyncio.sleep(.1)
                    continue
                self.phase, self.deadline = "saving", self.clock()+5
                await self.broadcast({"type":"error","code":"Gravação indisponível. A partida está pausada."})
                await self.state()
                return
        self.pending = None
        self.winner, self.done = winner, final
        self.phase, self.deadline = "interval", self.clock()+self.cfg["intervalSec"]
        await self.state()

    async def advance(self):
        stamp = self.clock()
        if self.pending:
            if stamp >= self.deadline:
                await self.flush_result()
            return
        for p in list(self.players.values()):
            if not p.ws and stamp >= p.expires:
                await self.remove(p.uid, "timeout")
        ready = [p for p in self.players.values() if p.ready and p.ws]
        if self.phase == 'waiting' and len(ready)>=2:
            self.phase, self.deadline = "countdown", stamp+5
        elif self.phase == 'countdown' and len(ready)<2:
            self.phase, self.deadline = "waiting", 0
        elif not self.deadline or stamp < self.deadline:
            return
        elif self.phase == "countdown":
            await self.start(ready)
        elif self.phase == "drawing":
            return await self.finish("time")
        elif self.phase == "interval":
            if self.done:
                self.phase, self.deadline = "result", stamp+10
            elif len(self.connected())>=2:
                await self.next_turn()
            else:
                return
        elif self.phase == "result":
            self.reset()
            await self.broadcast({"type":"clear"})
        await self.state()

    async def draw(self, p, action, event):
        require(self.phase == "drawing" and p.uid == self.artist, "Não é sua vez")
        expected = {"begin":{"color","width","points"},"points":{"points"},
                    "fill":{"color","points"}}.get(action,set())
        require(set(event)==expected|{"v","type","seq","round"})
        limit(self.service, ("pen",p.uid), 40, 1)
        size = len(json.dumps(event))
        require(self.bytes+size<=524288, "Limite do quadro")
        if action == "fill":
            batch = event.get("points")
            require(isinstance(batch, list) and len(batch) == 1)
            require(self.strokes < 500)
            require(self.point_count + 1 <= 20000)
            stroke = [event.get("color"), 0, batch]
            validate([stroke])
            self.board.append(stroke)
            self.redo_stack.clear()
            self.strokes += 1
            self.point_count += 1
            self.pen = False
        elif action in ("begin","points"):
            batch = event.get("points")
            points(batch,32)
            require(self.point_count+len(batch)<=20000)
            if action=="begin":
                require(self.strokes<500)
                stroke = [event.get("color"),event.get("width"),batch]
                validate([stroke])
                self.board.append(stroke)
                self.redo_stack.clear()
                self.strokes += 1
                self.pen = True
            else:
                require(self.pen)
                self.board[-1][2].extend(batch)
            self.point_count += len(batch)
        elif action=="end":
            self.pen = False
        else:
            require(self.cfg["toolkit"]=="full")
            self.pen = False
            if action=="clear":
                self.board.clear()
                self.redo_stack.clear()
            elif action=="undo":
                if self.board:
                    self.redo_stack.append(self.board.pop())
            elif action=="redo":
                require(self.redo_stack, "Nada para refazer")
                self.board.append(self.redo_stack.pop())
        self.bytes += size
        if action == "redo":
            await self.broadcast({"type": "redo", "stroke": self.board[-1]})
        else:
            await self.broadcast({k:event[k] for k in ('type','points','color','width') if k in event})

    async def command(self, uid, ws, msg):
        async with self.lock:
            await self.advance()
            p = self.players.get(uid)
            require(p and p.ws is ws)
            require(not self.pending, "Partida pausada")
            seq, action = msg.get("seq"), msg.get("type")
            require(type(seq) is int and p.sequence < seq < 2**53 and type(action) is str)
            require(set(msg) <= {"v","seq","type","round"} |
                    ({"text"} if action in ("chat","guess") else
                     {"color","width","points"} if action in ("begin","points") else
                     {"color","points"} if action == "fill" else set()))
            p.sequence = seq
            if action not in ("begin","points","end","undo","clear"):
                limit(self.service,("control",uid),10,1)
            if action == "ready":
                require(self.phase in ("waiting","countdown"))
                p.ready = not p.ready
                await self.advance()
                await self.state()
            elif action == "chat":
                limit(self.service, ("chat",uid), 5, 10)
                body = text(msg.get("text"),240)
                if self.phase=="drawing":
                    require(uid!=self.artist and not p.guessed and
                            f" {self.word[2]} " not in f" {normalize(body)} ", "Mensagem bloqueada neste turno")
                mid = await self.db.write(lambda db: db.execute("""INSERT INTO messages
                    (room,game,member,principal,commandKey,body,createdAt) VALUES(?,?,?,?,?,?,?)""",
                    (self.id,self.game,p.member,uid,secrets.token_hex(12),body,now())).lastrowid)
                item = dict(type="chat",id=mid,nick=p.nick,text=body)
                self.chat = self.chat[-29:]+[item]
                await self.broadcast(item)
            else:
                require(self.phase=="drawing" and type(msg.get("round")) is int
                        and msg["round"]==self.round, "Turno inválido")
                if action=="guess":
                    limit(self.service, ("guess",uid), 3, 1)
                    require(p in self.active() and uid!=self.artist and not p.guessed, "Resposta não permitida")
                    body = text(msg.get('text'))
                    require(normalize(body))
                    duration = self.cfg['drawSec']*1000
                    elapsed = int((self.clock()-self.started)*1000)
                    require(elapsed<duration)
                    score = 10+10*(duration-elapsed)//duration if normalize(body)==self.word[2] else 0
                    self.answers.append((uid,len(self.answers),body,now(),elapsed,score))
                    if score:
                        p.guessed = True
                        p.score += score
                        p.hits += 1
                        self.players[self.artist].score += 5
                        if self.complete():
                            await self.finish("all")
                        else:
                            await self.state()
                    await self.send(p,dict(type="answer",correct=bool(score)))
                else:
                    require(action in ("begin","points","fill","end","clear","undo","redo"))
                    await self.draw(p,action,msg)


async def tick(match):
    async with match.lock:
        try:
            await match.advance()
        except Exception as e:
            log("match_error", kind=type(e).__name__)


async def timers(service):
    while True:
        await asyncio.sleep(.2)
        await asyncio.gather(*(tick(m) for m in list(service.games.values()) if m.players))
