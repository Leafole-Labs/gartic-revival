"""Modo espectador da versão 0.8: entrada, isolamento, limites e pós-partida."""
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
from revival.util import now

try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin


class SpectatorStage08(unittest.IsolatedAsyncioTestCase):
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

    async def setup_room(self, *, capacity=3, target=50):
        alice, aid = await self.account("AnaSpec")
        bob, bid = await self.account("BetoSpec")
        config = dict(name="Sala Espectador", visibility="public", categories=[1], target=target,
                      drawSec=30, intervalSec=5, difficulty=0, capacity=capacity, toolkit="full")
        code = (await self.api(alice, "rooms", config))["publicKey"]
        await self.api(alice, f"rooms/{code}/join", {})
        await self.api(bob, f"rooms/{code}/join", {})
        match = self.service.games[code]
        stamp = [100.0]
        match.clock = lambda: stamp[0]
        seq = {}
        async def connect(client, wait_ready=True):
            ws = await client.ws_connect("/ws/v1")
            self.addAsyncCleanup(ws.close)
            await ws.send_json(dict(v=1, type="sync", room=code, csrf=client.headers["X-CSRF"]))
            if wait_ready:
                while True:
                    event = await ws.receive_json(timeout=3)
                    if event.get("type") == "ready":
                        break
            seq[id(ws)] = 0
            return ws
        async def command(ws, kind, expect_error=False, **fields):
            seq[id(ws)] += 1
            number = seq[id(ws)]
            await ws.send_json(dict(v=1, seq=number, type=kind, **fields))
            while True:
                event = await ws.receive_json(timeout=3)
                if event.get("type") == "error":
                    if expect_error:
                        return event
                    self.fail(event)
                if not expect_error and event.get("type") == "ack" and event.get("seq") == number:
                    return event
        async def receive_until(ws, predicate, timeout=4):
            async def loop():
                while True:
                    event = await ws.receive_json(timeout=timeout)
                    if predicate(event):
                        return event
            return await asyncio.wait_for(loop(), timeout=timeout + 1)
        aws, bws = await connect(alice), await connect(bob)
        await command(aws, "ready")
        await command(bws, "ready")
        stamp[0] += 6
        start = await receive_until(aws, lambda e: e.get("type") == "state" and e.get("phase") == "drawing")
        await receive_until(bws, lambda e: e.get("type") == "state" and e.get("phase") == "drawing")
        return dict(alice=alice, bob=bob, aid=aid, bid=bid, code=code, match=match, stamp=stamp,
                    aws=aws, bws=bws, command=command, receive_until=receive_until,
                    connect=connect, start=start)

    async def test_spectator_rules_limits_isolation_and_private_room(self):
        ctx = await self.setup_room(capacity=2)
        alice, bob, code, match = ctx["alice"], ctx["bob"], ctx["code"], ctx["match"]
        aws, command, receive_until, start = ctx["aws"], ctx["command"], ctx["receive_until"], ctx["start"]
        rid, word = start["round"], start["word"]
        spectator, sid = await self.account("OlhoSpec")
        # Sala privada nunca é acessível como espectador.
        private = await self.api(alice, "rooms", dict(name="Privada Spec", visibility="private",
            categories=[1], target=50, drawSec=30, intervalSec=5, difficulty=0, capacity=3,
            toolkit="full", password="senha-privada-1"))
        await self.api(spectator, f"rooms/{private['publicKey']}/spectate", {}, status=403)
        # Sala pública sem partida em andamento.
        empty = await self.api(alice, "rooms", dict(name="Publica Vazia", visibility="public",
            categories=[1], target=50, drawSec=30, intervalSec=5, difficulty=0, capacity=3,
            toolkit="full"))
        await self.api(spectator, f"rooms/{empty['publicKey']}/spectate", {}, status=404)
        # Entra em sala pública cheia (2/2) sem ocupar vaga de jogador.
        entered = await self.api(spectator, f"rooms/{code}/spectate", {})
        self.assertTrue(entered["spectator"])
        room = await self.api(spectator, f"rooms/{code}")
        self.assertTrue(room["spectating"])
        self.assertEqual((room["occupied"], room["spectators"], room["capacity"]), (2, 1, 2))
        sws = await ctx["connect"](spectator, wait_ready=False)
        state = await receive_until(sws, lambda e: e.get("type") == "state" and e.get("phase") == "drawing")
        self.assertTrue(state["spectator"])
        self.assertIsNone(state["you"])
        self.assertIsNone(state["word"])
        self.assertEqual([p["nick"] for p in state["players"]], ["AnaSpec", "BetoSpec"])
        self.assertEqual([s["nick"] for s in state["spectators"]], ["OlhoSpec"])
        self.assertFalse(state["finished"])
        self.assertNotIn(word, json.dumps(state, ensure_ascii=False))
        # Espectador não interfere: desenho, palpite, chat e pronto são recusados no servidor.
        before_board = list(match.board)
        before_answers = list(match.answers)
        await command(sws, "begin", expect_error=True, round=rid, color=1, width=4, points=[[5, 5]])
        await command(sws, "shape", expect_error=True, round=rid, shape="rect", color=1,
                      width=4, points=[[1, 1], [9, 9]])
        await command(sws, "guess", expect_error=True, round=rid, text=word)
        await command(sws, "chat", expect_error=True, text="interferência")
        await command(sws, "ready", expect_error=True)
        self.assertEqual(match.board, before_board)
        self.assertEqual(match.answers, before_answers)
        # Recebe o desenho em tempo real do artista.
        await command(aws, "begin", round=rid, color=2, width=4, points=[[11, 12]])
        event = await receive_until(sws, lambda e: e.get("type") == "begin")
        self.assertEqual(event["points"], [[11, 12]])
        # Bloqueio de sala impede espectador.
        blocked, blocked_id = await self.account("BloqueadoSpec")
        await self.service.db.write(lambda db: db.execute(
            "INSERT OR REPLACE INTO room_blocks VALUES(?,?,?,?,?,?)",
            (match.id, blocked_id, blocked_id, "teste", now(), now() + 600000)))
        await self.api(blocked, f"rooms/{code}/spectate", {}, status=403)
        # Limite de 20 espectadores (o primeiro já ocupa uma vaga).
        extras = []
        for _ in range(19):
            extra = await self.client()
            await self.api(extra, f"rooms/{code}/spectate", {})
            extras.append(extra)
        await self.api(spectator, f"rooms/{code}/spectate", {})  # reentrada do mesmo espectador é idempotente
        overflow = await self.client()
        await self.api(overflow, f"rooms/{code}/spectate", {}, status=409)
        self.assertEqual(len(match.spectators), 20)
        # Reconexão direta do espectador também revalida bloqueios no servidor.
        await sws.close()
        await asyncio.sleep(.05)
        await self.service.db.write(lambda db: db.execute(
            "INSERT OR REPLACE INTO room_blocks VALUES(?,?,?,?,?,?)",
            (match.id, sid, ctx["aid"], "bloqueio durante espectacao", now(), now() + 600000)))
        blocked_ws = await spectator.ws_connect("/ws/v1")
        self.addAsyncCleanup(blocked_ws.close)
        await blocked_ws.send_json(dict(v=1, type="sync", room=code, csrf=spectator.headers["X-CSRF"]))
        message = await blocked_ws.receive(timeout=3)
        self.assertEqual(message.data, 1008)
        # Sair como espectador libera o registro sem tocar em jogadores.
        await self.api(spectator, f"rooms/{code}/leave", {})
        self.assertNotIn(sid, match.spectators)
        self.assertEqual(len(match.players), 2)

    async def test_after_match_join_validation_capacity_and_no_midround_upgrade(self):
        ctx = await self.setup_room(capacity=2)
        alice, bob, code, match, stamp = ctx["alice"], ctx["bob"], ctx["code"], ctx["match"], ctx["stamp"]
        aws, bws, command, receive_until, start = ctx["aws"], ctx["bws"], ctx["command"], ctx["receive_until"], ctx["start"]
        rid, word = start["round"], start["word"]
        spectator, sid = await self.account("QuerJogar")
        await self.api(spectator, f"rooms/{code}/spectate", {})
        sws = await ctx["connect"](spectator, wait_ready=False)
        drawing_state = await receive_until(sws, lambda e: e.get("type") == "state" and e.get("phase") == "drawing")
        self.assertFalse(drawing_state["finished"])
        # Durante a rodada não há transformação automática; a API normal ainda respeita lotação.
        await self.api(spectator, f"rooms/{code}/join", {}, status=409)
        self.assertNotIn(sid, match.players)
        # Finaliza a partida rapidamente ajustando a pontuação interna apenas neste teste.
        match.players[ctx["bid"]].score = 45
        await command(bws, "guess", round=rid, text=word)
        finished_state = await receive_until(sws, lambda e: e.get("type") == "state" and e.get("finished"))
        self.assertTrue(finished_state["finished"])
        self.assertTrue(finished_state["word"])  # palavra já revelada no intervalo/resultado
        # O fechamento real da partida disparou a avaliação de conquistas.
        ana_codes = {row["code"] for row in (await self.api(spectator, "users/AnaSpec/achievements"))["rows"]}
        beto_codes = {row["code"] for row in (await self.api(spectator, "users/BetoSpec/achievements"))["rows"]}
        self.assertIn("first_game", ana_codes)
        self.assertIn("first_game", beto_codes)
        self.assertIn("first_hit", beto_codes)
        # Sala cheia (2/2): a tentativa de entrar informa claramente o motivo.
        await self.api(spectator, f"rooms/{code}/join", {}, status=409)
        # Libera uma vaga e tenta novamente após a partida encerrada.
        await self.api(bob, f"rooms/{code}/leave", {})
        joined = await self.api(spectator, f"rooms/{code}/join", {})
        self.assertEqual(joined["publicKey"], code)
        self.assertIn(sid, match.players)
        self.assertNotIn(sid, match.spectators)
        self.assertEqual((await self.api(spectator, f"rooms/{code}"))["joined"], True)
        self.assertFalse(any(p.uid == sid for p in match.active()))

if __name__ == "__main__":
    unittest.main()
