import asyncio
import json
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass

from . import achievements
from .api import Invalid, limit, require, text
from .auth import digest
from .drawing import SHAPES, WIDTHS, points, valid_color, valid_layer, valid_name, validate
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


@dataclass
class Spectator:
    uid: int
    nick: str
    session_key: bytes
    ws: object = None
    expires: float = 0.0


class Match:
    def __init__(self, service, config):
        self.service = service
        self.db = service.db
        self.cfg = config
        self.id = config["id"]
        self.lock = asyncio.Lock()
        self.players = {}
        self.spectators = {}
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
        self.replay_events = []
        self.replay_bytes = 0
        self.round_started = 0
        self.layer_commands = 0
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

    def spectating(self, session):
        spectator = self.spectators.get(session.principal)
        return bool(spectator and spectator.session_key == digest(session.secret))

    def can_attach(self, session):
        return self.admitted(session) or self.spectating(session)

    def recipients(self):
        return list(self.players.values()) + list(self.spectators.values())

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
        await asyncio.gather(*(self.send(p, dict(event, version=self.version)) for p in self.recipients()))

    def record_event(self, kind, payload):
        if not self.round or not self.round_started:
            return
        serialized = json.dumps(payload, separators=(',', ':'))
        if (len(serialized) > 8192 or len(self.replay_events) >= 2000
                or self.replay_bytes + len(serialized) > 1048576):
            return
        self.replay_events.append({
            "atMs": max(0, int(now() - self.round_started)),
            "kind": kind, "payload": serialized})
        self.replay_bytes += len(serialized)

    def replay_snapshot(self):
        events = list(self.replay_events)
        last = events[-1]["atMs"] if events else 0
        elapsed = max(0, int(now() - self.round_started)) if self.round_started else 0
        cap = int(self.cfg.get("drawSec", 90)) * 1000 + 30000
        duration = max(last, min(elapsed, cap))
        return events, int(duration)

    def _save_replay_captured(self, db, state, round_id, game_id, artist, events, duration):
        if not round_id or not artist:
            return
        stamp = now()
        db.execute("""INSERT INTO replays(round,game,author,visibility,state,durationMs,
            eventCount,createdAt,updatedAt) VALUES(?,?,?,'private',?,?,?,?,?)
            ON CONFLICT(round) DO UPDATE SET state=excluded.state,durationMs=excluded.durationMs,
            eventCount=excluded.eventCount,updatedAt=excluded.updatedAt""",
            (round_id, game_id, artist, state, duration, len(events), stamp, stamp))
        rid = db.execute("SELECT id FROM replays WHERE round=?", (round_id,)).fetchone()[0]
        db.execute("DELETE FROM replay_events WHERE replay=?", (rid,))
        db.executemany("""INSERT INTO replay_events(replay,seq,atMs,kind,payload)
            VALUES(?,?,?,?,?)""",
            [(rid, index + 1, int(event["atMs"]), event["kind"], event["payload"])
             for index, event in enumerate(events)])

    async def evaluate_achievements(self):
        try:
            uids = [p.uid for p in self.players.values() if p.account]
            if uids:
                await achievements.evaluate(self.service, uids)
        except Exception as exc:
            log("achievement_evaluation_failed", kind=type(exc).__name__)

    async def state(self):
        self.version += 1
        finished = self.phase == "waiting" or (self.done and self.phase in ("saving", "interval", "result"))
        event = dict(type="state", version=self.version, phase=self.phase,
                     game=self.game, round=self.round, artist=self.artist,
                     winner=self.winner if self.phase=="result" else None,
                     winnerName=next((p.nick for p in self.roster if p.uid==self.winner),None)
                     if self.phase=="result" else None,
                     remaining=max(0, self.deadline-self.clock()), theme=self.word[3] if self.word else None,
                     finished=finished,
                     players=[dict(nick=p.nick, id=p.uid, online=bool(p.ws), ready=p.ready,
                                   playing=p in self.active(), score=p.score, guessed=p.guessed)
                              for p in self.players.values()],
                     spectators=[dict(nick=s.nick, online=bool(s.ws)) for s in self.spectators.values()])
        recipients = []
        for p in self.players.values():
            recipients.append((p, dict(event, you=p.uid, spectator=False,
                word=self.word[1] if self.word and (p.uid == self.artist or self.phase in ("interval","result")) else None)))
        for s in self.spectators.values():
            recipients.append((s, dict(event, you=None, spectator=True,
                word=self.word[1] if self.word and self.phase in ("interval","result") else None)))
        await asyncio.gather(*(self.send(p, payload) for p, payload in recipients))

    async def attach(self, session, ws):
        async with self.lock:
            await self.advance()
            uid = session.principal
            if self.admitted(session):
                p = self.players.get(uid)
                require(p, "Entre na sala novamente")
                if p.ws:
                    asyncio.create_task(p.ws.close(code=1008))
                p.ws, p.sequence = ws, 0
                self.redo_stack = []
                target = p
            elif self.spectating(session):
                s = self.spectators.get(uid)
                if s.ws:
                    asyncio.create_task(s.ws.close(code=1008))
                s.ws, s.expires = ws, 0
                target = s
            else:
                raise Invalid("Entre na sala novamente", 403)
            await self.send(target, dict(type="snapshot", messages=[]))
            for message in self.chat[-30:]:
                await self.send(target, message)
            payload = json.dumps(self.board, separators=(',', ':'))
            for start in range(0, len(payload), 24000):
                await self.send(target, {"type":"board", "part":payload[start:start+24000]})
            await self.state()

    async def detach(self, uid, ws):
        async with self.lock:
            if uid in self.spectators:
                s = self.spectators[uid]
                if s.ws is ws:
                    s.ws = None
                    s.expires = self.clock() + 30
                    await self.state()
                return
            p = self.players.get(uid)
            if p and p.ws is ws:
                p.ws = None
                p.expires = self.clock()+30
                if uid == self.artist:
                    self.pen = False
                await self.advance()
                await self.state()

    async def clear_spectators(self):
        spectators = list(self.spectators.values())
        self.spectators.clear()
        for s in spectators:
            if s.ws:
                asyncio.create_task(s.ws.close(code=1000))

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
        stamp = now()
        round_id, game_id, artist = self.round, self.game, self.artist
        events, duration = self.replay_snapshot()
        def cancel(db):
            db.execute("UPDATE game_rounds SET endedAt=?,reason='abort',state='cancelled' WHERE game=? AND state='open'",
                       (stamp, self.game))
            db.execute("UPDATE games SET endedAt=?,state='interrupted' WHERE id=? AND state='running'",
                       (stamp, self.game))
            self._save_replay_captured(db, "interrupted", round_id, game_id, artist, events, duration)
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
        self.round_started = stamp
        self.replay_events = []
        self.replay_bytes = 0
        self.layer_commands = 0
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
        round_id, game_id, artist = self.round, self.game, self.artist
        replay_events, replay_duration = self.replay_snapshot()

        def commit(db):
            require(db.execute("""UPDATE game_rounds SET state='closed',reason=?,endedAt=?
                WHERE id=? AND state='open'""", (reason,now(),round_id)).rowcount)
            for uid, seq, body, stamp, elapsed, score in self.answers:
                guess = db.execute("""INSERT INTO guesses(round,game,principal,commandKey,body,
                    receivedAt,elapsedMs,correct) VALUES(?,?,?,?,?,?,?,?)""",
                    (round_id,game_id,uid,str(seq),body,stamp,elapsed,int(bool(score)))).lastrowid
                if score:
                    for target, kind, amount in [(uid,'guess',score),(artist,'artist',5)]:
                        db.execute("INSERT INTO scores(round,game,principal,guess,kind,points) VALUES(?,?,?,?,?,?)",
                                   (round_id,game_id,target,guess,kind,amount))
            if data:
                db.execute("""INSERT INTO drawings(author,round,operations,revision,createdAt,updatedAt)
                    VALUES(?,?,?,1,?,?)""", (artist,round_id,data,now(),now()))
            if final:
                db.execute("UPDATE games SET state='finished',winner=?,endedAt=? WHERE id=?",
                           (winner,now(),game_id))
            self._save_replay_captured(db, "complete", round_id, game_id, artist,
                                       replay_events, replay_duration)

        self.pending = (commit, winner, final)
        await self.flush_result()

    async def flush_result(self):
        commit, winner, final = self.pending
        until = time.monotonic()+5
        committed = False
        while True:
            try:
                await self.db.write(commit)
                committed = True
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
        if committed:
            await self.evaluate_achievements()
        await self.state()

    async def advance(self):
        stamp = self.clock()
        expired = [uid for uid, spectator in self.spectators.items()
                   if not spectator.ws and spectator.expires and stamp >= spectator.expires]
        if expired:
            for uid in expired:
                self.spectators.pop(uid, None)
            await self.state()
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
        base = {"v", "type", "seq", "round"}
        optional_layer = {"layer"} if "layer" in event else set()
        if action == "begin":
            require(set(event) == base | {"color", "width", "points"} | optional_layer)
            require(valid_color(event.get("color")))
            require(type(event.get("width")) is int and event["width"] in WIDTHS)
            if "layer" in event:
                require(valid_layer(event["layer"]))
        elif action == "points":
            require(set(event) == base | {"points"})
        elif action == "fill":
            require(set(event) == base | {"color", "points"} | optional_layer)
            require(valid_color(event.get("color")))
            if "layer" in event:
                require(valid_layer(event["layer"]))
            require(isinstance(event.get("points"), list) and len(event["points"]) == 1)
        elif action == "shape":
            require(self.cfg["toolkit"] == "full")
            require(set(event) == base | {"shape", "color", "width", "points"} | optional_layer)
            require(event.get("shape") in SHAPES)
            require(valid_color(event.get("color")))
            require(type(event.get("width")) is int and event["width"] in WIDTHS)
            if "layer" in event:
                require(valid_layer(event["layer"]))
        elif action == "layer":
            require(self.cfg["toolkit"] == "full")
            require(set(event) <= base | {"action", "id", "name", "to", "visible", "locked"})
        else:
            require(set(event) == base)
        limit(self.service, ("pen",p.uid), 40, 1)
        size = len(json.dumps(event))
        require(self.bytes+size<=524288, "Limite do quadro")
        record_payload = {}
        if action == "fill":
            batch = event.get("points")
            require(self.strokes < 500)
            require(self.point_count + 1 <= 20000)
            color, layer = event.get("color"), event.get("layer")
            if type(color) is int and layer in (None, "base"):
                stroke = [color, 0, batch]
            else:
                stroke = {"kind": "stroke", "color": color, "width": 0, "points": list(batch),
                          "layer": layer or "base"}
            validate([stroke])
            self.board.append(stroke)
            self.redo_stack.clear()
            self.strokes += 1
            self.point_count += 1
            self.pen = False
            record_payload = {k: event[k] for k in ("color", "points", "layer") if k in event}
        elif action == "begin":
            batch = event.get("points")
            points(batch,32)
            require(self.point_count+len(batch)<=20000)
            require(self.strokes<500)
            color, width, layer = event.get("color"), event.get("width"), event.get("layer")
            if type(color) is int and layer in (None, "base"):
                stroke = [color, width, list(batch)]
            else:
                stroke = {"kind": "stroke", "color": color, "width": width, "points": list(batch),
                          "layer": layer or "base"}
            validate([stroke])
            self.board.append(stroke)
            self.redo_stack.clear()
            self.strokes += 1
            self.point_count += len(batch)
            self.pen = True
            record_payload = {k: event[k] for k in ("color", "width", "points", "layer") if k in event}
        elif action == "points":
            batch = event.get("points")
            points(batch,32)
            require(self.point_count+len(batch)<=20000)
            require(self.pen and self.board)
            last = self.board[-1]
            if isinstance(last, dict):
                require(last.get("kind") == "stroke")
                last["points"].extend(batch)
            else:
                last[2].extend(batch)
            self.point_count += len(batch)
            record_payload = {"points": batch}
        elif action == "shape":
            batch = event.get("points")
            points(batch, 2)
            require(len(batch) == 2)
            require(self.point_count + 2 <= 20000)
            require(self.strokes < 500)
            layer = event.get("layer")
            entry = {"kind": "shape", "shape": event["shape"], "color": event["color"],
                     "width": event["width"], "points": list(batch), "layer": layer or "base"}
            validate([entry])
            self.board.append(entry)
            self.redo_stack.clear()
            self.strokes += 1
            self.point_count += 2
            self.pen = False
            record_payload = {k: event[k] for k in ("shape", "color", "width", "points", "layer") if k in event}
        elif action == "layer":
            require(self.layer_commands < 200)
            entry = {"kind": "layer", "action": event.get("action")}
            for key in ("id", "name", "to", "visible", "locked"):
                if key in event:
                    entry[key] = event[key]
            validate([entry])
            self.board.append(entry)
            self.redo_stack.clear()
            self.layer_commands += 1
            self.pen = False
            record_payload = {k: event[k] for k in ("action", "id", "name", "to", "visible", "locked") if k in event}
        elif action=="end":
            self.pen = False
        else:
            require(self.cfg["toolkit"]=="full")
            self.pen = False
            if action=="clear":
                self.board.clear()
                self.redo_stack.clear()
                self.layer_commands = 0
            elif action=="undo":
                if self.board:
                    self.redo_stack.append(self.board.pop())
            elif action=="redo":
                require(self.redo_stack, "Nada para refazer")
                self.board.append(self.redo_stack.pop())
        self.bytes += size
        self.record_event(action, record_payload)
        if action == "redo":
            await self.broadcast({"type": "redo", "stroke": self.board[-1]})
        else:
            await self.broadcast({k:event[k] for k in ('type','points','color','width','layer','shape',
                                                       'action','id','name','to','visible','locked') if k in event})

    async def command(self, uid, ws, msg):
        async with self.lock:
            await self.advance()
            if uid in self.spectators:
                raise Invalid("Espectadores não podem interagir com a partida.", 403)
            p = self.players.get(uid)
            require(p and p.ws is ws)
            require(not self.pending, "Partida pausada")
            seq, action = msg.get("seq"), msg.get("type")
            require(type(seq) is int and p.sequence < seq < 2**53 and type(action) is str)
            allowed = {"v","seq","type","round"}
            if action in ("chat","guess"):
                allowed |= {"text"}
            elif action == "begin":
                allowed |= {"color","width","points","layer"}
            elif action == "points":
                allowed |= {"points"}
            elif action == "fill":
                allowed |= {"color","points","layer"}
            elif action == "shape":
                allowed |= {"shape","color","width","points","layer"}
            elif action == "layer":
                allowed |= {"action","id","name","to","visible","locked"}
            require(set(msg) <= allowed)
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
                    require(action in ("begin","points","fill","shape","layer","end","clear","undo","redo"))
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
