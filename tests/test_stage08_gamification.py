"""Conquistas e rankings sazonais da versão 0.8."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientSession, CookieJar
from aiohttp.test_utils import TestServer

from revival import achievements as achievements_module
from revival import seasons as seasons_module
from revival.app import create_app
from revival.config import Settings
from revival.services import SERVICES
from revival.util import now

try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin


class GamificationStage08(unittest.IsolatedAsyncioTestCase):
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

    async def social_ws(self, client):
        ws = await client.ws_connect("/ws/v1")
        self.addAsyncCleanup(ws.close)
        await ws.send_json(dict(v=1, type="sync", csrf=client.headers["X-CSRF"]))
        while True:
            if (await ws.receive_json(timeout=3)).get("type") == "ready":
                break
        return ws

    async def wait_social(self, ws, kind, timeout=3):
        async def loop():
            while True:
                event = await ws.receive_json(timeout=timeout)
                if event.get("type") == "social" and event.get("kind") == kind:
                    return event
        return await asyncio.wait_for(loop(), timeout=timeout + 1)

    async def draw(self, client, title="Obra"):
        drawing = await self.api(client, "drawings", {"operations": [[1, 4, [[10, 10], [20, 20]]]]})
        return drawing["id"]

    async def test_achievements_unlock_notify_profile_idempotence_and_concurrency(self):
        alice, aid = await self.account("AnaGam")
        bob, bid = await self.account("BetoGam")
        ws = await self.social_ws(alice)
        catalog = await self.api(alice, "achievements")
        self.assertEqual(catalog["total"], 14)
        self.assertEqual(catalog["unlockedCount"], 0)
        profile = await self.api(bob, "users/AnaGam")
        self.assertEqual(profile["achievements"], [])
        first = await self.draw(alice)
        event = await self.wait_social(ws, "achievement")
        self.assertEqual(event["achievement"]["code"], "first_drawing")
        self.assertIn("Primeiro desenho", event["achievement"]["title"])
        unlocked = await self.api(alice, "achievements")
        codes = {row["code"] for row in unlocked["rows"] if row["unlocked"]}
        self.assertIn("first_drawing", codes)
        self.assertEqual(unlocked["unlockedCount"], 1)
        # Publicação, comentário e amizade também disparam conquistas reais.
        post_id = (await self.api(alice, "posts", {"drawing": first, "title": "Obra Gam"}))["id"]
        self.assertEqual((await self.wait_social(ws, "achievement"))["achievement"]["code"], "first_published")
        await self.api(bob, f"posts/{post_id}/comments", {"body": "Comentário gam"})
        b_codes = {row["code"] for row in (await self.api(bob, "achievements"))["rows"] if row["unlocked"]}
        self.assertIn("first_comment", b_codes)
        await self.api(bob, "friends/requests", {"id": aid})
        await self.api(alice, f"friends/requests/{bid}/accept", {})
        await self.wait_social(ws, "achievement")
        a_codes = {row["code"] for row in (await self.api(alice, "achievements"))["rows"] if row["unlocked"]}
        for code in ("first_drawing", "first_published", "first_friend"):
            self.assertIn(code, a_codes)
        public = await self.api(bob, "users/AnaGam/achievements")
        self.assertIn("first_friend", {row["code"] for row in public["rows"]})
        profile = await self.api(bob, "users/AnaGam")
        self.assertTrue(profile["achievements"])
        # Limiar de 10 desenhos e concorrência: várias avaliações simultâneas geram um único desbloqueio.
        def add_drawings(db):
            for _ in range(9):
                db.execute("""INSERT INTO drawings(author,operations,revision,createdAt,updatedAt)
                    VALUES(?,?,1,?,?)""", (aid, b'[[1,4,[[1,1]]]]', now(), now()))
        await self.service.db.write(add_drawings)
        results = await asyncio.gather(*(achievements_module.evaluate(self.service, [aid], notify=False) for _ in range(6)))
        unlocked_lists = [item for result in results for item in result.get(aid, [])]
        self.assertEqual([item["code"] for item in unlocked_lists].count("drawings_10"), 1)
        self.assertEqual([item["code"] for item in unlocked_lists].count("first_drawing"), 0)
        self.assertEqual(await self.service.db.query("""SELECT count(*) FROM user_achievements ua
            JOIN achievements a ON a.id=ua.achievement WHERE ua.user=? AND a.code='drawings_10'""", (aid,)), [(1,)])
        # Avaliar de novo não duplica e não notifica.
        self.assertEqual(await achievements_module.evaluate(self.service, [aid]), {})
        self.assertEqual(await self.service.db.query(
            "SELECT count(*) FROM user_achievements WHERE user=?", (aid,)),
            [(len([row for row in (await self.api(alice, "achievements"))["rows"] if row["unlocked"]]),)])
        # Métricas de jogo: partida concluída e acerto.
        await self.insert_game(now(), {aid: 20}, winner=aid)
        await achievements_module.evaluate(self.service, [aid], notify=False)
        game_codes = {row["code"] for row in (await self.api(alice, "achievements"))["rows"] if row["unlocked"]}
        self.assertIn("first_game", game_codes)
        self.assertIn("first_hit", game_codes)

    async def insert_game(self, ended_at, results, winner=None, ranked=True, state="finished"):
        def insert(db):
            stamp = ended_at
            config = json.dumps({"name": "Temporada Teste"})
            room = db.execute("SELECT id FROM rooms LIMIT 1").fetchone()[0]
            game = db.execute("""INSERT INTO games(room,config,rankedCategory,state,startedAt,endedAt)
                VALUES(?,?,?,?,?,?)""", (room, config, 1 if ranked else None, state,
                stamp - 60000, None if state == "running" else stamp)).lastrowid
            members = {}
            for index, (uid, points) in enumerate(results.items(), 1):
                member = db.execute("""INSERT INTO room_members(room,principal,joinedAt,leftAt,reason)
                    VALUES(?,?,?,?,?)""", (room, uid, stamp - 60000, stamp - 1000, "leave")).lastrowid
                members[uid] = member
                nick = db.execute("SELECT nick FROM principals WHERE id=?", (uid,)).fetchone()[0]
                db.execute("""INSERT INTO game_players(game,principal,room,member,position,nickSnapshot)
                    VALUES(?,?,?,?,?,?)""", (game, uid, room, member, index, nick))
            if state == "finished":
                round_id = db.execute("""INSERT INTO game_rounds(game,ordinal,cycle,artist,word,
                    termSnapshot,answerKey,startedAt,deadline,endedAt,state,reason)
                    VALUES(?,?,?,?,?,?,?,?,?,?,'closed','all')""",
                    (game, 1, 1, next(iter(results)), 1, "teste", "teste", stamp - 60000, stamp, stamp)).lastrowid
                for index, (uid, points) in enumerate(results.items()):
                    guess = db.execute("""INSERT INTO guesses(round,game,principal,commandKey,body,
                        receivedAt,elapsedMs,correct) VALUES(?,?,?,?,?,?,?,?)""",
                        (round_id, game, uid, f"k{index}", "teste", stamp - 1000, 1000, 1)).lastrowid
                    db.execute("""INSERT INTO scores(round,game,principal,guess,kind,points)
                        VALUES(?,?,?,?,?,?)""", (round_id, game, uid, guess, "guess", min(20, max(10, points))))
                if winner is not None:
                    db.execute("UPDATE games SET winner=? WHERE id=?", (winner, game))
            return game
        return await self.service.db.write(insert)

    async def test_seasonal_rankings_ties_exclusions_history_closure_and_restart(self):
        admin = await self.admin()
        alice, aid = await self.account("AnaSeason")
        bob, bid = await self.account("BetoSeason")
        carol, cid = await self.account("CarolSeason")
        dave, did = await self.account("DaveSeason")
        stamp = now()
        weekly = (await self.api(alice, "seasons/current?kind=weekly"))["season"]
        monthly = (await self.api(alice, "seasons/current?kind=monthly"))["season"]
        self.assertTrue(weekly["current"] and monthly["current"])
        # Jogos legítimos no período atual: A e B empatados em pontos; A vence no desempate.
        await self.insert_game(stamp - 1000, {aid: 20, bid: 20, cid: 10}, winner=aid)
        await self.insert_game(stamp - 2000, {aid: 10, bid: 10}, winner=None)
        # Jogo não classificado, interrompido e usuário suspenso ficam fora.
        await self.insert_game(stamp - 3000, {cid: 20}, winner=cid, ranked=False)
        await self.insert_game(stamp - 4000, {cid: 20}, winner=cid, state="interrupted")
        await self.insert_game(stamp - 5000, {did: 20}, winner=did)
        await self.api(admin, f"admin/users/{did}/suspend", {"reason": "Teste de inelegibilidade"})
        # Jogo da semana anterior (pode ou não estar no mês atual) e do mês anterior.
        previous_week = weekly["startsAt"] - 3600000
        previous_month = monthly["startsAt"] - 3600000
        await self.insert_game(previous_week, {aid: 20}, winner=aid)
        await self.insert_game(previous_month, {cid: 20}, winner=cid)
        weekly_ranking = await self.api(alice, "seasons/current/ranking?kind=weekly")
        rows = weekly_ranking["rows"]
        self.assertEqual([row["nick"] for row in rows], ["AnaSeason", "BetoSeason", "CarolSeason"])
        self.assertEqual([row["position"] for row in rows], [1, 1, 3])
        self.assertEqual([row["points"] for row in rows], [30, 30, 10])
        self.assertEqual([row["wins"] for row in rows], [1, 0, 0])
        self.assertEqual(weekly_ranking["me"], {"position": 1, "points": 30, "wins": 1, "games": 2})
        month_ranking = await self.api(alice, "seasons/current/ranking?kind=monthly")
        a_points = 30 + (20 if monthly["startsAt"] <= previous_week < monthly["endsAt"] else 0)
        self.assertEqual(month_ranking["me"]["points"], a_points)
        self.assertNotIn("DaveSeason", [row["nick"] for row in month_ranking["rows"]])
        # Filtro de nick preserva posição global do ranking.
        filtered = await self.api(alice, "seasons/current/ranking?kind=weekly&q=beto")
        self.assertEqual([(row["nick"], row["position"]) for row in filtered["rows"]], [("BetoSeason", 1)])
        # Histórico e fechamento determinístico: simula avanço de 40 dias e verifica temporada fechada.
        future = stamp + 40 * 86400000
        with patch.object(seasons_module, "now", return_value=future):
            history = await self.api(alice, f"seasons?kind=weekly")
            old = next(row for row in history["rows"] if row["id"] == weekly["id"])
            self.assertEqual(old["state"], "closed")
            self.assertTrue(any(row["current"] for row in history["rows"]))
            old_ranking = await self.api(alice, f"seasons/{weekly['id']}/ranking")
            self.assertEqual([(row["nick"], row["points"], row["position"]) for row in old_ranking["rows"][:3]],
                             [("AnaSeason", 30, 1), ("BetoSeason", 30, 1), ("CarolSeason", 10, 3)])
            self.assertEqual((await self.api(alice, "seasons/current?kind=weekly"))["season"]["id"] != weekly["id"], True)
        # Após retornar ao relógio real, o servidor mantém consistência de temporada ativa.
        current_again = await self.api(alice, "seasons/current?kind=weekly")
        self.assertEqual(current_again["season"]["id"], weekly["id"])
        # Concorrência no fechamento/inicialização não cria temporadas ativas duplicadas.
        await asyncio.gather(*(seasons_module.ensure_seasons(self.service) for _ in range(8)))
        active = await self.service.db.query("SELECT kind,count(*) FROM seasons WHERE state='active' GROUP BY kind ORDER BY kind")
        self.assertEqual(active, [("monthly", 1), ("weekly", 1)])
        # Nenhuma API permite escrever pontuação sazonal diretamente.
        await self.api(alice, f"seasons/{weekly['id']}/ranking", {}, "POST", status=405)
        # Histórico e ranking sobrevivem ao reinício do app com o mesmo SQLite.
        await self.server.close()
        self.app = create_app(self.settings)
        self.service = self.app[SERVICES]
        self.server = TestServer(self.app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        fresh = await self.client()
        await self.api(fresh, "sessions", dict(nick="AnaSeason", password="password-test"))
        persisted = await self.api(fresh, f"seasons/{weekly['id']}/ranking")
        self.assertEqual([(row["nick"], row["points"], row["position"]) for row in persisted["rows"][:3]],
                         [("AnaSeason", 30, 1), ("BetoSeason", 30, 1), ("CarolSeason", 10, 3)])


if __name__ == "__main__":
    unittest.main()
