"""Editor 2.0 (paleta/validação) e replays da versão 0.8."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from aiohttp import ClientSession, CookieJar
from aiohttp.test_utils import TestServer

from revival.app import create_app
from revival.config import Settings
from revival.services import SERVICES

try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin


class EditorReplayStage08(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = Settings(self.root / "test.db")
        self.app = create_app(self.settings)
        self.service = self.app[SERVICES]
        self.server = TestServer(self.app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        await bootstrap_admin(self.server, self.settings)

    async def client(self):
        client = ClientSession(base_url=self.server.make_url("/"), cookie_jar=CookieJar(unsafe=True))
        self.addAsyncCleanup(client.close)
        response = await client.get("/api/v1/session")
        client.headers.update({"Origin": self.settings.origin, "X-CSRF": (await response.json())["csrf"]})
        return client

    async def api(self, client, path, data=None, method=None, status=200):
        response = await client.request(method or ("POST" if data is not None else "GET"),
                                        "/api/v1/" + path, json=data)
        value = await response.json() if response.status != 204 else {}
        self.assertEqual(response.status, status, (path, value))
        if isinstance(value, dict) and "csrf" in value:
            client.headers["X-CSRF"] = value["csrf"]
        return value

    async def account(self, nick):
        client = await self.client()
        address = nick.lower() + "@example.org"
        fields = dict(nick=nick, name=nick, email=address, confirmEmail=address,
                      password="password-test", confirmPassword="password-test", accepted=True)
        await self.api(client, "users", fields)
        await self.api(client, "sessions", dict(nick=nick, password="password-test"))
        return client, (await self.api(client, "me"))["id"]

    async def admin(self):
        client = await self.client()
        await self.api(client, "sessions", dict(nick="ZzAdminSetup", password="password-test"))
        return client

    async def wait_for(self, predicate, timeout=5, interval=0.05):
        async with asyncio.timeout(timeout):
            while True:
                value = predicate()
                if asyncio.iscoroutine(value):
                    value = await value
                if value:
                    return value
                await asyncio.sleep(interval)

    async def test_palette_persistence_validation_and_isolation(self):
        alice, _ = await self.account("Alice")
        bob, _ = await self.account("Bob")
        guest = await self.client()
        self.assertEqual(await self.api(alice, "palette"), {"colors": []})
        await self.api(guest, "palette", {"colors": ["#112233"]}, "PUT", status=403)
        saved = await self.api(alice, "palette", {"colors": ["#FF0000", "#00ff00", "#ff0000"]}, "PUT")
        self.assertEqual(saved, {"colors": ["#ff0000", "#00ff00"]})
        self.assertEqual(await self.api(alice, "palette"), {"colors": ["#ff0000", "#00ff00"]})
        self.assertEqual(await self.api(bob, "palette"), {"colors": []})
        await self.api(bob, "palette", {"colors": ["#0000ff"]}, "PATCH")
        self.assertEqual(await self.api(alice, "palette"), {"colors": ["#ff0000", "#00ff00"]})
        await self.api(alice, "palette", {"colors": ["#00ff00", "#ff0000"]}, "PUT")
        self.assertEqual((await self.api(alice, "palette"))["colors"], ["#00ff00", "#ff0000"])
        for invalid in (["red"], ["#12345"], "#ff0000", "#ff0000", ["#ff0000"] * 25, ["#ff0000", 1]):
            await self.api(alice, "palette", {"colors": invalid}, "PUT", status=400)
        await self.api(alice, "palette", {}, "DELETE")
        self.assertEqual(await self.api(alice, "palette"), {"colors": []})
        # Persistência após reinício.
        await self.api(alice, "palette", {"colors": ["#abcdef"]}, "PUT")
        await self.server.close()
        self.app = create_app(self.settings)
        self.service = self.app[SERVICES]
        self.server = TestServer(self.app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        fresh = await self.client()
        await self.api(fresh, "sessions", dict(nick="Alice", password="password-test"))
        self.assertEqual(await self.api(fresh, "palette"), {"colors": ["#abcdef"]})

    async def test_layered_shape_operations_validate_and_persist(self):
        alice, _ = await self.account("Alice")
        ops = [
            [2, 4, [[1, 1], [10, 10]]],
            {"kind": "layer", "action": "add", "id": "l2", "name": "Detalhes"},
            {"kind": "shape", "shape": "rect", "color": 4, "width": 2,
             "points": [[20, 20], [80, 60]], "layer": "l2"},
            {"kind": "shape", "shape": "circlefill", "color": "#ff8800", "width": 4,
             "points": [[200, 200], [240, 200]], "layer": "base"},
            {"kind": "stroke", "color": "#123456", "width": 4, "points": [[5, 5], [30, 40]], "layer": "l2"},
            {"kind": "shape", "shape": "line", "color": 1, "width": 4,
             "points": [[0, 0], [639, 479]]},
            {"kind": "layer", "action": "rename", "id": "l2", "name": "Camada extra"},
            {"kind": "layer", "action": "lock", "id": "l2", "locked": True},
            {"kind": "layer", "action": "visibility", "id": "l2", "visible": False},
            {"kind": "layer", "action": "move", "id": "l2", "to": 0},
        ]
        created = await self.api(alice, "drawings", {"operations": ops})
        loaded = await self.api(alice, f"drawings/{created['id']}")
        self.assertEqual(loaded["operations"], ops)
        invalid_cases = [
            [{"kind": "shape", "shape": "triangle", "color": 1, "width": 4, "points": [[0, 0], [1, 1]]}],
            [{"kind": "shape", "shape": "line", "color": 1, "width": 4, "points": [[0, 0]]}],
            [{"kind": "shape", "shape": "line", "color": 99, "width": 4, "points": [[0, 0], [1, 1]]}],
            [{"kind": "shape", "shape": "line", "color": "#zzzzzz", "width": 4, "points": [[0, 0], [1, 1]]}],
            [{"kind": "shape", "shape": "line", "color": 1, "width": 4, "points": [[0, 0], [1, 1]], "extra": 1}],
            [{"kind": "stroke", "color": 1, "width": 4, "points": [[0, 0]], "layer": "../x"}],
            [{"kind": "layer", "action": "delete", "id": "base"}],
            [{"kind": "layer", "action": "rename", "id": "l2", "name": ""}],
            [{"kind": "layer", "action": "add", "id": "l2"}],
            [{"kind": "layer", "action": "move", "id": "l2", "to": 99}],
            [{"kind": "layer", "action": "visibility", "id": "l2", "visible": "yes"}],
        ]
        uid = (await self.api(alice, "me"))["id"]
        for invalid in invalid_cases:
            self.service.limits.pop(("save", uid), None)
            await self.api(alice, "drawings", {"operations": invalid}, status=400)
        self.service.limits.pop(("save", uid), None)
        await self.api(alice, "drawings", {"operations": [[0, 4, [[1, 1]]]]}, status=200)
        self.service.limits.pop(("save", uid), None)
        await self.api(alice, "drawings", {"operations": [[0, 3, [[1, 1]]]]}, status=400)

    async def start_round(self, *, capacity=3):
        alice, aid = await self.account("AliceDraw")
        bob, bid = await self.account("BobGuess")
        config = dict(name="Sala Replay", visibility="public", categories=[1], target=50,
                      drawSec=30, intervalSec=5, difficulty=0, capacity=capacity, toolkit="full")
        code = (await self.api(alice, "rooms", config))["publicKey"]
        await self.api(alice, f"rooms/{code}/join", {})
        await self.api(bob, f"rooms/{code}/join", {})
        match = self.service.games[code]
        stamp = [100.0]
        match.clock = lambda: stamp[0]
        seq = {}
        async def connect(client):
            ws = await client.ws_connect("/ws/v1")
            self.addAsyncCleanup(ws.close)
            await ws.send_json(dict(v=1, type="sync", room=code, csrf=client.headers["X-CSRF"]))
            while True:
                event = await ws.receive_json(timeout=3)
                if event.get("type") == "ready":
                    break
            seq[id(ws)] = 0
            return ws
        async def command(ws, kind, **fields):
            seq[id(ws)] += 1
            number = seq[id(ws)]
            await ws.send_json(dict(v=1, seq=number, type=kind, **fields))
            while True:
                event = await ws.receive_json(timeout=3)
                if event.get("type") == "error":
                    self.fail(event)
                if event.get("type") == "ack" and event.get("seq") == number:
                    return
        async def receive_until(ws, question, timeout=4):
            async def loop():
                while True:
                    event = await ws.receive_json(timeout=timeout)
                    if question(event):
                        return event
            return await asyncio.wait_for(loop(), timeout=timeout + 1)
        aws, bws = await connect(alice), await connect(bob)
        await command(aws, "ready")
        await command(bws, "ready")
        stamp[0] += 6
        start = await receive_until(aws, lambda event: event.get("type") == "state" and event.get("phase") == "drawing")
        self.assertTrue(start["word"])
        guess_state = await receive_until(bws, lambda event: event.get("type") == "state" and event.get("phase") == "drawing")
        self.assertIsNone(guess_state["word"])
        return dict(alice=alice, bob=bob, aid=aid, bid=bid, code=code, match=match, stamp=stamp,
                    aws=aws, bws=bws, command=command, receive_until=receive_until, start=start)

    async def test_replay_recording_reconstruction_sharing_revocation_and_restart(self):
        ctx = await self.start_round()
        alice, bob, aws, bws = ctx["alice"], ctx["bob"], ctx["aws"], ctx["bws"]
        command, start = ctx["command"], ctx["start"]
        rid, word = start["round"], start["word"]
        await command(aws, "begin", round=rid, color=2, width=4, points=[[10, 10]])
        await command(aws, "points", round=rid, points=[[20, 20], [30, 30]])
        await command(aws, "end", round=rid)
        await command(aws, "layer", round=rid, action="add", id="l2", name="Detalhes")
        await command(aws, "shape", round=rid, shape="rectfill", color=4, width=4,
                      points=[[40, 40], [90, 70]], layer="l2")
        await command(aws, "begin", round=rid, color="#123456", width=8, points=[[100, 100]])
        await command(aws, "points", round=rid, points=[[120, 110]])
        await command(aws, "end", round=rid)
        await command(aws, "fill", round=rid, color=7, points=[[300, 300]])
        await command(aws, "undo", round=rid)
        await command(aws, "redo", round=rid)
        await command(bws, "guess", round=rid, text=word)
        row = await self.wait_for(lambda: self.service.db.query(
            "SELECT id,author,state,durationMs,eventCount FROM replays WHERE round=?", (rid,)))
        replay_id = row[0][0]
        self.assertEqual(row[0][2], "complete")
        self.assertGreaterEqual(row[0][4], 11)
        # Reconstrução determinística confere com o quadro persistido no desenho da rodada.
        events = await self.service.db.query("""SELECT seq,atMs,kind,payload FROM replay_events
            WHERE replay=? ORDER BY seq""", (replay_id,))
        self.assertEqual([event[0] for event in events], list(range(1, len(events) + 1)))
        self.assertTrue(all(b >= a for a, b in zip([event[1] for event in events], [event[1] for event in events][1:])))
        self.assertTrue(all(len(event[3]) <= 8192 and json.loads(event[3]) is not None for event in events))
        ops, redo = [], []
        def push_stroke(color, width, points, layer):
            if type(color) is int and layer in (None, "base"):
                ops.append([color, width, points])
            else:
                ops.append({"kind": "stroke", "color": color, "width": width,
                            "points": points, "layer": layer or "base"})
        for seq, at, kind, payload in events:
            data = json.loads(payload)
            if kind == "begin":
                redo.clear(); push_stroke(data["color"], data["width"], list(data["points"]), data.get("layer"))
            elif kind == "points":
                last = ops[-1]
                if isinstance(last, list):
                    last[2].extend(data["points"])
                else:
                    last["points"].extend(data["points"])
            elif kind == "fill":
                redo.clear(); push_stroke(data["color"], 0, list(data["points"]), data.get("layer"))
            elif kind == "shape":
                redo.clear(); ops.append({"kind": "shape", "shape": data["shape"], "color": data["color"],
                                          "width": data["width"], "points": data["points"],
                                          "layer": data.get("layer") or "base"})
            elif kind == "layer":
                redo.clear()
                entry = {"kind": "layer", "action": data["action"]}
                for key in ("id", "name", "to", "visible", "locked"):
                    if key in data:
                        entry[key] = data[key]
                ops.append(entry)
            elif kind == "undo":
                if ops: redo.append(ops.pop())
            elif kind == "redo":
                if redo: ops.append(redo.pop())
            elif kind == "clear":
                ops.clear(); redo.clear()
        saved = await self.service.db.query("SELECT operations FROM drawings WHERE round=?", (rid,))
        self.assertEqual(ops, json.loads(saved[0][0]))
        # Autor lista, vê e compartilha; terceiro não acessa replay privado.
        listing = await self.api(alice, "replays")
        item = next(row for row in listing["rows"] if row["id"] == replay_id)
        self.assertEqual((item["visibility"], item["shared"], item["ordinal"]), ("private", False, 1))
        private = await self.api(alice, f"replays/{replay_id}")
        self.assertEqual(len(private["replay"]["events"]), len(events))
        self.assertTrue(private["replay"]["word"])
        await self.api(bob, f"replays/{replay_id}", status=404)
        await self.api(bob, f"replays/{replay_id}/share", {}, status=404)
        added = await self.api(alice, f"replays/{replay_id}/share", {})
        self.assertTrue(added["shared"] and added["shareUrl"].startswith("/replay/"))
        token = added["shareUrl"].split("/")[-1]
        self.assertEqual((await self.api(alice, f"replays/{replay_id}/share", {}))["shareUrl"], added["shareUrl"])
        public = await self.api(bob, f"replays/public/{token}")
        replay = public["replay"]
        for forbidden in ("id", "game", "round", "author", "shareKey"):
            self.assertNotIn(forbidden, replay)
        self.assertEqual(replay["artistNick"], "AliceDraw")
        self.assertEqual(replay["word"], word)
        self.assertEqual(len(replay["events"]), len(events))
        self.assertNotIn("AliceDraw", json.dumps(replay["events"]))
        revoked = await self.api(alice, f"replays/{replay_id}/share", {}, "DELETE")
        self.assertFalse(revoked["shared"])
        await self.api(bob, f"replays/public/{token}", status=404)
        fresh_share = await self.api(alice, f"replays/{replay_id}/share", {})
        self.assertNotEqual(fresh_share["shareUrl"], added["shareUrl"])
        token2 = fresh_share["shareUrl"].split("/")[-1]
        await self.api(bob, f"replays/public/{token2}")
        # Persistência após reinício com o mesmo SQLite.
        await self.server.close()
        self.app = create_app(self.settings)
        self.service = self.app[SERVICES]
        self.server = TestServer(self.app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        other = await self.client()
        self.assertEqual((await self.api(other, f"replays/public/{token2}"))["replay"]["artistNick"], "AliceDraw")
        alice2 = await self.client()
        await self.api(alice2, "sessions", dict(nick="AliceDraw", password="password-test"))
        self.assertEqual(len((await self.api(alice2, f"replays/{replay_id}"))["replay"]["events"]), len(events))

    async def test_interrupted_replay_is_partial_and_cannot_be_shared(self):
        ctx = await self.start_round()
        alice, aws, command, start = ctx["alice"], ctx["aws"], ctx["command"], ctx["start"]
        rid = start["round"]
        await command(aws, "begin", round=rid, color=3, width=4, points=[[15, 15]])
        await command(aws, "points", round=rid, points=[[35, 35]])
        await command(aws, "end", round=rid)
        await command(aws, "layer", round=rid, action="add", id="l2", name="Temporária")
        async with ctx["match"].lock:
            await ctx["match"].abort()
        rows = await self.service.db.query(
            "SELECT id,state,eventCount FROM replays WHERE round=?", (rid,))
        self.assertEqual(len(rows), 1)
        replay_id, state, event_count = rows[0]
        self.assertEqual((state, event_count), ("interrupted", 4))
        private = await self.api(alice, f"replays/{replay_id}")
        self.assertEqual(private["replay"]["state"], "interrupted")
        self.assertEqual(len(private["replay"]["events"]), 4)
        denied = await self.api(alice, f"replays/{replay_id}/share", {}, status=409)
        self.assertIn("concluídos", denied["error"])
        self.assertEqual(await self.service.db.query(
            "SELECT visibility,shareKey FROM replays WHERE id=?", (replay_id,)), [("private", None)])


if __name__ == "__main__":
    unittest.main()
