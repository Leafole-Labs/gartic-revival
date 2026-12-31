"""Recursos sociais da etapa 0.7: amigos, presença, curtidas, comentários, DMs, privacidade."""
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


class SocialStage9(unittest.IsolatedAsyncioTestCase):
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
        self.clients = []

    async def client(self):
        client = ClientSession(base_url=self.server.make_url("/"), cookie_jar=CookieJar(unsafe=True))
        self.addAsyncCleanup(client.close)
        self.clients.append(client)
        response = await client.get("/api/v1/session")
        client.headers.update({"Origin": self.settings.origin,
                               "X-CSRF": (await response.json())["csrf"]})
        return client

    async def api(self, client, path, data=None, method=None, status=200):
        kwargs = {"data": data} if isinstance(data, bytes) else {"json": data}
        response = await client.request(method or ("POST" if data is not None else "GET"),
                                        "/api/v1/" + path, **kwargs)
        value = await response.json() if response.status != 204 else {}
        self.assertEqual(response.status, status, (path, value))
        if isinstance(value, dict) and "csrf" in value:
            client.headers["X-CSRF"] = value["csrf"]
        return value

    async def account(self, nick):
        client = await self.client()
        address = nick.lower() + "@example.org"
        fields = dict(nick=nick, email=address, confirmEmail=address, name=nick,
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
        ready = await ws.receive_json(timeout=3)
        self.assertEqual(ready["type"], "ready")
        return ws

    async def wait_social(self, ws, kind=None, timeout=3):
        async def receive():
            while True:
                event = await ws.receive_json(timeout=timeout)
                if event.get("type") == "social" and (kind is None or event.get("kind") == kind):
                    return event
        return await asyncio.wait_for(receive(), timeout=timeout + 1)

    async def friends(self, a, a_id, b, b_id):
        await self.api(b, "friends/requests", {"id": a_id})
        await self.api(a, f"friends/requests/{b_id}/accept", {})

    async def publish(self, client, title="Obra"):
        drawing = await self.api(client, "drawings", {"operations": [[1, 4, [[10, 10], [20, 20]]]]})
        post = await self.api(client, "posts", {"drawing": drawing["id"], "title": title})
        return post["id"]

    async def test_friendship_lifecycle_and_concurrent_requests(self):
        alice, aid = await self.account("Alice")
        bob, bid = await self.account("Bob")
        await self.api(alice, "friends/requests", {"id": aid}, status=400)
        await self.api(alice, "friends/requests", {"nick": "Alice"}, status=400)
        await self.api(alice, "friends/requests", {"id": bid})
        await self.api(alice, "friends/requests", {"id": bid}, status=409)
        bob_data = await self.api(bob, "friends")
        self.assertTrue(any(row["id"] == aid for row in bob_data["incoming"]))
        self.assertTrue(any(row["id"] == bid for row in (await self.api(alice, "friends"))["outgoing"]))
        await self.api(bob, f"friends/requests/{aid}/accept", {})
        friend_data = await self.api(alice, "friends")
        self.assertEqual([row["id"] for row in friend_data["friends"]], [bid])
        self.assertTrue((await self.api(alice, "friends"))["friends"][0]["since"] is not None)
        # Remoção e novo pedido/recusa.
        await self.api(alice, f"friends/{bid}", {}, "DELETE")
        await self.api(alice, "friends/requests", {"id": bid})
        await self.api(bob, f"friends/requests/{aid}/decline", {})
        rows = await self.service.db.query("SELECT state FROM friendships WHERE lowUser=? AND highUser=?",
                                           (min(aid, bid), max(aid, bid)))
        self.assertEqual(rows, [("declined",)])
        self.assertEqual((await self.api(bob, "friends"))["incoming"], [])
        await self.api(alice, "friends/requests", {"id": bid})
        await self.api(alice, f"friends/requests/{bid}", {}, "DELETE")
        self.assertEqual((await self.api(alice, "friends"))["outgoing"], [])
        # Duas solicitações simultâneas: apenas uma linha pendente.
        carol, cid = await self.account("Carol")
        dave, did = await self.account("Dave")
        responses = await asyncio.gather(
            carol.post("/api/v1/friends/requests", json={"id": did},
                       headers={"Origin": self.settings.origin, "X-CSRF": carol.headers["X-CSRF"]}),
            dave.post("/api/v1/friends/requests", json={"id": cid},
                      headers={"Origin": self.settings.origin, "X-CSRF": dave.headers["X-CSRF"]}))
        self.assertEqual(sorted([r.status for r in responses]), [200, 409])
        for response in responses:
            await response.read()
        self.assertEqual(await self.service.db.query(
            "SELECT count(*) FROM friendships WHERE lowUser=? AND highUser=? AND state='pending'",
            (min(cid, did), max(cid, did))), [(1,)])

    async def test_presence_realtime_and_room_privacy_follow(self):
        alice, aid = await self.account("Alice")
        bob, bid = await self.account("Bob")
        await self.friends(alice, aid, bob, bid)
        aws = await self.social_ws(alice)
        await self.api(alice, "friends")
        bws = await self.social_ws(bob)
        event = await self.wait_social(aws, "presence")
        self.assertEqual(event["userId"], bid)
        data = await self.api(alice, "friends")
        self.assertTrue(data["friends"][0]["online"])
        self.assertIsNone(data["friends"][0]["room"])
        await bws.close()
        event = await self.wait_social(aws, "presence")
        self.assertEqual(event["userId"], bid)
        data = await self.api(alice, "friends")
        self.assertFalse(data["friends"][0]["online"])
        # Sala pública e convite de seguir.
        bws = await self.social_ws(bob)
        await self.wait_social(aws, "presence")
        config = dict(name="Sala Publica", visibility="public", categories=[1], target=50,
                      drawSec=30, intervalSec=5, difficulty=0, capacity=3, toolkit="full")
        room = await self.api(bob, "rooms", config)
        code = room["publicKey"]
        await self.api(bob, f"rooms/{code}/join", {})
        await self.wait_social(aws, "presence")
        data = await self.api(alice, "friends")
        room_info = data["friends"][0]["room"]
        self.assertFalse(room_info["private"])
        self.assertEqual(room_info["code"], code)
        self.assertEqual(room_info["name"], "Sala Publica")
        followed = await self.api(alice, f"friends/{bid}/follow", {})
        self.assertEqual(followed["publicKey"], code)
        await self.api(alice, f"rooms/{code}/join", {})
        await self.api(alice, f"rooms/{code}/leave", {})
        # Sala privada: sem senha não revela código/nome nem permite entrada.
        await self.api(bob, f"rooms/{code}/leave", {})
        private = await self.api(bob, "rooms", dict(config, name="Sala Secreta", visibility="private",
                                                    password="senha-privada-123"))
        pcode = private["publicKey"]
        await self.api(bob, f"rooms/{pcode}/join", {"password": "senha-privada-123"})
        await self.wait_social(aws, "presence")
        data = await self.api(alice, "friends")
        room_info = data["friends"][0]["room"]
        self.assertTrue(room_info["private"])
        self.assertNotIn("code", room_info)
        self.assertNotIn("name", room_info)
        await self.api(alice, f"friends/{bid}/follow", {}, status=403)
        await self.api(alice, f"friends/{bid}/follow", {"password": "senha-errada"}, status=403)
        allowed = await self.api(alice, f"friends/{bid}/follow", {"password": "senha-privada-123"})
        self.assertEqual(allowed["publicKey"], pcode)
        # Ocultar sala: nada é exposto, e seguir falha.
        await self.api(bob, "privacy", {"showRoom": False}, "PATCH")
        data = await self.api(alice, "friends")
        self.assertIsNone(data["friends"][0]["room"])
        await self.api(alice, f"friends/{bid}/follow", {"password": "senha-privada-123"}, status=404)
        # Sala cheia.
        await self.api(bob, "privacy", {"showRoom": True}, "PATCH")
        carol, cid = await self.account("Carol")
        limited = await self.api(bob, "rooms", dict(config, name="Sala Cheia", capacity=2))
        lcode = limited["publicKey"]
        await self.api(bob, f"rooms/{pcode}/leave", {})
        await self.api(bob, f"rooms/{lcode}/join", {})
        await self.api(carol, f"rooms/{lcode}/join", {})
        await self.api(alice, f"friends/{bid}/follow", {}, status=409)
        # Desligar status online não revela presença.
        await self.api(bob, "privacy", {"showOnline": False}, "PATCH")
        data = await self.api(alice, "friends")
        self.assertFalse(data["friends"][0]["online"])
        self.assertIsNone(data["friends"][0]["room"])
        self.assertEqual((await self.api(alice, f"users/Bob"))["online"], False)

    async def test_blocks_are_symmetric_in_effect_and_do_not_leak(self):
        alice, aid = await self.account("Alice")
        bob, bid = await self.account("Bob")
        await self.friends(alice, aid, bob, bid)
        await self.api(alice, f"messages/{bid}", {"body": "Oi Bob"})
        await self.api(bob, "blocks", {"id": aid})
        self.assertEqual((await self.api(alice, "blocks"))["rows"], [])
        self.assertEqual((await self.api(bob, "blocks"))["rows"][0]["id"], aid)
        blocked_profile = await self.api(alice, "users/Bob")
        self.assertEqual(blocked_profile["relationship"], "none")
        self.assertFalse(blocked_profile["online"])
        await self.api(alice, "friends/requests", {"id": bid}, status=403)
        await self.api(alice, f"messages/{bid}", {"body": "Bloqueado"}, status=403)
        await self.api(alice, f"friends/{bid}", {}, "DELETE", status=404)
        await self.api(alice, f"friends/{bid}/follow", {}, status=403)
        # Bloquear remove amizade e interações dos dois lados.
        await self.api(bob, f"blocks/{aid}", {}, "DELETE")
        await self.friends(alice, aid, bob, bid)
        post = await self.publish(alice, "Post da Alice")
        await self.api(bob, f"posts/{post}/like", {})
        self.assertEqual((await self.api(alice, "posts"))["rows"][0]["likes"], 1)
        await self.api(alice, "blocks", {"id": bid})
        profile = await self.api(alice, "users/Bob")
        self.assertEqual(profile["relationship"], "blocked")
        self.assertEqual((await self.api(bob, "friends"))["friends"], [])
        await self.api(bob, f"posts/{post}/like", {}, status=404)
        await self.api(bob, f"posts/{post}/comments", {"body": "oi"}, status=404)
        self.assertEqual((await self.api(bob, "posts"))["rows"], [])
        await self.api(bob, f"friends/{aid}/follow", {}, status=403)
        await self.api(alice, f"blocks/{bid}", {}, "DELETE")
        self.assertEqual((await self.api(alice, "users/Bob"))["relationship"], "none")

    async def test_likes_comments_xss_pagination_and_highlight(self):
        alice, aid = await self.account("Alice")
        bob, bid = await self.account("Bob")
        carol, cid = await self.account("Carol")
        post = await self.publish(alice, "Meu desenho")
        self.assertEqual((await self.api(alice, "posts"))["rows"][0]["likes"], 0)
        await self.api(bob, f"posts/{post}/like", {})
        again = await self.api(bob, f"posts/{post}/like", {})
        self.assertEqual((again["likes"], again["liked"]), (1, True))
        # Curtir repetidamente em paralelo não infla a contagem.
        responses = await asyncio.gather(*(bob.post(f"/api/v1/posts/{post}/like",
                                                  json={}, headers={"Origin": self.settings.origin,
                                                  "X-CSRF": bob.headers["X-CSRF"]}) for _ in range(4)))
        for response in responses:
            self.assertEqual(response.status, 200)
            await response.read()
        listing = await self.api(carol, "posts")
        self.assertEqual(listing["rows"][0]["likes"], 1)
        self.assertFalse(listing["rows"][0]["liked"])
        await self.api(carol, f"posts/{post}/like", {})
        self.assertEqual((await self.api(carol, "posts"))["rows"][0]["likes"], 2)
        await self.api(carol, f"posts/{post}/like", {}, "DELETE")
        self.assertEqual((await self.api(alice, "posts"))["rows"][0]["likes"], 1)
        # Comentários: XSS é armazenado como texto e os limites são validados.
        payload = '<script>window.__xss=1</script>'
        created = await self.api(bob, f"posts/{post}/comments", {"body": payload})
        self.assertEqual(created["body"], payload)
        self.assertEqual(created["nick"], "Bob")
        comments = await self.api(carol, f"posts/{post}/comments")
        self.assertEqual(comments["rows"][0]["body"], payload)
        self.assertFalse(comments["rows"][0]["own"])
        await self.api(bob, f"posts/{post}/comments", {"body": ""}, status=400)
        await self.api(bob, f"posts/{post}/comments", {"body": "x" * 501}, status=400)
        await self.api(bob, f"comments/{created['id']}", {}, "DELETE")
        self.assertEqual((await self.api(carol, f"posts/{post}/comments"))["rows"], [])
        # Paginação e limite de frequência.
        for index in range(25):
            await self.api(bob, f"posts/{post}/comments", {"body": f"comentário {index}"})
        page = await self.api(carol, f"posts/{post}/comments?page=1")
        self.assertEqual(len(page["rows"]), 20)
        self.assertTrue(page["hasMore"])
        page2 = await self.api(carol, f"posts/{post}/comments?page=2")
        self.assertEqual(len(page2["rows"]), 5)
        self.assertFalse(page2["hasMore"])
        # Destaques: única conta não pontua, curtidas de outras contas contam.
        old = await self.publish(alice, "Antigo")
        await self.service.db.write(lambda db: db.execute(
            "UPDATE mural_posts SET publishedAt=? WHERE id=?", (1, old)))
        second = await self.publish(bob, "Segundo")
        await self.api(carol, f"posts/{second}/like", {})
        await self.api(alice, f"posts/{second}/like", {})
        highlights = await self.api(carol, "highlights")
        ids = [row["id"] for row in highlights["rows"]]
        self.assertIn(post, ids)
        self.assertIn(second, ids)
        self.assertNotIn(old, ids)
        self.assertTrue(highlights["criteria"])
        self.assertEqual((await self.api(alice, "highlights"))["rows"][0]["stars"] >= 1, True)

    async def test_private_messages_realtime_privacy_pagination_and_restart(self):
        alice, aid = await self.account("Alice")
        bob, bid = await self.account("Bob")
        carol, cid = await self.account("Carol")
        bws = await self.social_ws(bob)
        sent = await self.api(alice, f"messages/{bid}", {"body": "Primeira mensagem"})
        event = await self.wait_social(bws, "message")
        self.assertEqual(event["message"]["id"], sent["id"])
        unread = await self.api(bob, "social/counts")
        self.assertEqual(unread["unreadMessages"], 1)
        conversation = await self.api(bob, f"messages/{aid}")
        self.assertEqual(conversation["messages"][0]["body"], "Primeira mensagem")
        self.assertTrue(conversation["messages"][0]["fromMe"] is False)
        self.assertTrue(conversation["canSend"])
        self.assertEqual((await self.api(bob, "social/counts"))["unreadMessages"], 0)
        conversations = await self.api(bob, "messages")
        self.assertEqual(conversations["rows"][0]["user_id"], aid)
        # Isolamento: Carol só vê a própria conversa com Alice, nunca mensagens de Bob.
        carol_view = await self.api(carol, f"messages/{aid}")
        self.assertEqual(carol_view["messages"], [])
        self.assertNotIn(bid, [row["user_id"] for row in (await self.api(carol, "messages"))["rows"]])
        await self.api(carol, f"messages/{bid}", {"body": "Segredo de Carol"})
        self.assertNotIn("Segredo de Carol", json.dumps(carol_view))
        await self.api(alice, "messages/999999", {"body": "x"}, status=404)
        await self.api(alice, f"messages/{aid}", {"body": "x"}, status=400)
        await self.api(alice, f"messages/{bid}", {"body": ""}, status=400)
        await self.api(alice, f"messages/{bid}", {"body": "x" * 1001}, status=400)
        # Privacidade de DM: somente amigos.
        await self.api(bob, "privacy", {"directMessages": "friends"}, "PATCH")
        await self.api(alice, f"messages/{bid}", {"body": "Ainda não"}, status=403)
        await self.friends(alice, aid, bob, bid)
        await self.api(alice, f"messages/{bid}", {"body": "Agora sim"})
        await self.api(bob, "privacy", {"directMessages": "nobody"}, "PATCH")
        await self.api(alice, f"messages/{bid}", {"body": "Sem mensagens"}, status=403)
        await self.api(bob, "privacy", {"directMessages": "everyone"}, "PATCH")
        # Paginação e persistência após reinício.
        for index in range(25):
            await self.api(alice, f"messages/{bid}", {"body": f"histórico {index}"})
        page1 = await self.api(bob, f"messages/{aid}?page=1")
        self.assertEqual(len(page1["messages"]), 20)
        self.assertTrue(page1["hasMore"])
        page2 = await self.api(bob, f"messages/{aid}?page=2")
        self.assertEqual(len(page2["messages"]), 7)
        self.assertFalse(page2["hasMore"])
        await bws.close()
        await self.server.close()
        self.app = create_app(self.settings)
        self.service = self.app[SERVICES]
        self.server = TestServer(self.app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        fresh = await self.client()
        await self.api(fresh, "sessions", {"nick": "Bob", "password": "password-test"})
        after = await self.api(fresh, f"messages/{aid}?page=2")
        self.assertEqual(len(after["messages"]), 7)
        self.assertEqual((await self.api(fresh, "friends"))["friends"][0]["id"], aid)

    async def test_privacy_profile_activity_and_publications(self):
        alice, aid = await self.account("Alice")
        bob, bid = await self.account("Bob")
        post = await self.publish(alice, "Desenho privado")
        await self.api(alice, "privacy", {"showOnline": False, "showRoom": False,
                                          "showActivity": False, "showPosts": False}, "PATCH")
        privacy = await self.api(alice, "privacy")
        self.assertFalse(privacy["showOnline"])
        self.assertFalse(privacy["showPosts"])
        await self.api(alice, "privacy", {"friendRequests": "invalido"}, "PATCH", status=400)
        seen = await self.api(bob, "users/Alice")
        self.assertFalse(seen["online"])
        self.assertIsNone(seen["room"])
        self.assertEqual(seen["history"], [])
        self.assertFalse(seen["postsVisible"])
        self.assertEqual((await self.api(bob, "posts?nick=alice"))["rows"], [])
        await self.api(bob, f"drawings/{post}", status=404)
        # O próprio dono continua vendo os seus dados.
        own = await self.api(alice, "users/Alice")
        self.assertTrue(own["postsVisible"])
        own_post = await self.api(alice, "drawings")
        drawing_id = own_post["rows"][0]["id"]
        self.assertTrue((await self.api(alice, f"drawings/{drawing_id}"))["operations"])
        # Solicitações de amizade restritas.
        await self.api(alice, "privacy", {"friendRequests": "nobody"}, "PATCH")
        await self.api(bob, "friends/requests", {"id": aid}, status=403)


if __name__ == "__main__":
    unittest.main()
