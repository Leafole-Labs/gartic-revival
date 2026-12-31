"""Conta reservada SISTEMA e mensagens automáticas de decisão de denúncias."""
import asyncio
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


class SystemMessagesStage10(unittest.IsolatedAsyncioTestCase):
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

    async def system_id(self):
        rows = await self.service.db.query("SELECT id FROM principals WHERE nickKey='sistema'")
        self.assertEqual(len(rows), 1)
        return rows[0][0]

    async def publish(self, client, title="Obra"):
        drawing = await self.api(client, "drawings", {"operations": [[1, 4, [[10, 10], [20, 20]]]]})
        return (await self.api(client, "posts", {"drawing": drawing["id"], "title": title}))["id"]

    async def report(self, client, target, target_id, body="Denúncia de teste"):
        return (await self.api(client, "cases", {"kind": "report", "target": target,
                                                "id": target_id, "body": body}))["protocol"]

    async def case_id(self, protocol):
        rows = await self.service.db.query("SELECT id FROM cases WHERE publicKey=?", (protocol,))
        return rows[0][0]

    async def system_messages(self, client, sid):
        return (await self.api(client, f"messages/{sid}"))["messages"]

    async def test_reserved_system_account_cannot_be_used_or_modified(self):
        admin = await self.admin()
        alice, aid = await self.account("Alice")
        sid = await self.system_id()
        row = await self.service.db.query("""SELECT p.nick,u.name,u.email,u.passwordHash,u.role,u.status,
            up.directMessages,up.friendRequests FROM principals p JOIN users u ON u.id=p.id
            JOIN user_privacy up ON up.user=p.id WHERE p.id=?""", (sid,))
        self.assertEqual(row[0][:2], ("SISTEMA", "Sistema"))
        self.assertEqual(row[0][3], "$argon2id$reserved")
        self.assertEqual(row[0][4:], ("user", "active", "nobody", "nobody"))
        self.assertFalse((await self.api(alice, "availability?nick=SISTEMA"))["available"])
        fields = dict(nick="SISTEMA", name="Falso", email="falso@example.org", confirmEmail="falso@example.org",
                      password="password-test", confirmPassword="password-test", accepted=True)
        await self.api(alice, "users", fields, status=409)
        fields = dict(nick="OutroNome", name="Falso", email="sistema@revival.invalid",
                      confirmEmail="sistema@revival.invalid", password="password-test",
                      confirmPassword="password-test", accepted=True)
        await self.api(alice, "users", fields, status=409)
        fresh = await self.client()
        await self.api(fresh, "sessions", {"nick": "SISTEMA", "password": "password-test"}, status=401)
        # Pedido de redefinição para o e-mail reservado não gera token nem arquivo.
        await self.api(fresh, "resets", {"email": "sistema@revival.invalid"})
        mailbox = self.root / "mailbox"
        self.assertEqual(list(mailbox.glob("*.txt")) if mailbox.exists() else [], [])
        self.assertEqual(await self.service.db.query(
            "SELECT count(*) FROM account_tokens WHERE user=?", (sid,)), [(0,)])
        # Convidado não pode assumir o nick reservado em sala.
        rooms = (await self.api(fresh, "rooms"))["rooms"]
        room = next(r for r in rooms if r["visibility"] == "public" and not r["protected"])
        await self.api(fresh, f"rooms/{room['publicKey']}/join", {"nick": "SISTEMA"}, status=409)
        # Perfil público indica conta reservada; buscas e painel não a listam como usuário comum.
        profile = await self.api(alice, "users/SISTEMA")
        self.assertEqual(profile["relationship"], "system")
        self.assertFalse(profile["online"])
        self.assertFalse(profile["postsVisible"])
        self.assertEqual((await self.api(alice, "search?q=sis"))["rows"], [])
        self.assertEqual((await self.api(alice, "friends/search?q=sis"))["rows"], [])
        self.assertEqual((await self.api(admin, "admin/users?q=sistema"))["rows"], [])
        await self.api(admin, f"admin/users/{sid}", status=404)
        overview = await self.api(admin, "admin/overview")
        self.assertEqual((overview["totalUsers"], overview["activeUsers"]), (2, 2))
        # Bloqueio, amizade e ações administrativas são recusados.
        await self.api(alice, "blocks", {"id": sid}, status=403)
        await self.api(alice, "friends/requests", {"id": sid}, status=403)
        for action in ("suspend", "disable", "promote", "demote", "reactivate"):
            await self.api(admin, f"admin/users/{sid}/{action}", {"reason": "Teste"}, status=403)
        self.assertEqual(await self.service.db.query(
            "SELECT role,status FROM users WHERE id=?", (sid,)), [("user", "active")])
        await self.api(alice, "blocks", {"id": aid}, status=400)

    async def test_report_decisions_send_realtime_system_messages(self):
        admin = await self.admin()
        alice, aid = await self.account("Alice")
        bob, bid = await self.account("Bob")
        sid = await self.system_id()
        ws = await alice.ws_connect("/ws/v1")
        self.addAsyncCleanup(ws.close)
        await ws.send_json(dict(v=1, type="sync", csrf=alice.headers["X-CSRF"]))
        self.assertEqual((await ws.receive_json(timeout=3))["type"], "ready")

        async def wait_message(timeout=3):
            async def receive():
                while True:
                    event = await ws.receive_json(timeout=timeout)
                    if event.get("type") == "social" and event.get("kind") == "message":
                        return event
            return await asyncio.wait_for(receive(), timeout=timeout + 1)

        post = await self.publish(bob, "Publicação denunciada")
        protocol = await self.report(alice, "post", post, "Publicação ofensiva")
        cid = await self.case_id(protocol)
        await self.api(admin, f"admin/reports/{cid}/resolve",
                       {"action": "reject", "reason": "Sem indícios de abuso"})
        event = await wait_message()
        self.assertEqual(event["message"]["senderNick"], "SISTEMA")
        self.assertIn("recusada", event["message"]["body"])
        self.assertIn(protocol, event["message"]["body"])
        self.assertEqual((await self.api(alice, "social/counts"))["unreadMessages"], 1)
        conversations = await self.api(alice, "messages")
        self.assertEqual(conversations["rows"][0]["nick"], "SISTEMA")
        self.assertIn("Sem indícios de abuso", conversations["rows"][0]["lastBody"])
        messages = await self.system_messages(alice, sid)
        self.assertEqual(len(messages), 1)
        self.assertFalse(messages[0]["fromMe"])
        self.assertIn("recusada", messages[0]["body"])
        self.assertIn("protocolo " + protocol, messages[0]["body"])
        self.assertEqual((await self.api(alice, "social/counts"))["unreadMessages"], 0)
        conversation = await self.api(alice, f"messages/{sid}")
        self.assertFalse(conversation["canSend"])
        await self.api(alice, f"messages/{sid}", {"body": "Resposta"}, status=403)
        # Aceitação/outras ações geram mensagens específicas do SISTEMA.
        await self.api(admin, f"admin/reports/{cid}/resolve",
                       {"action": "hide_post", "reason": "Conteúdo impróprio"})
        messages = await self.system_messages(alice, sid)
        self.assertIn("aceita", messages[-1]["body"])
        self.assertIn("ocultada", messages[-1]["body"])
        self.assertIn("Conteúdo impróprio", messages[-1]["body"])
        await self.api(admin, f"admin/reports/{cid}/resolve",
                       {"action": "restore_post", "reason": "Revisão favorável"})
        messages = await self.system_messages(alice, sid)
        self.assertIn("atualizada", messages[-1]["body"])
        self.assertIn("restaurada", messages[-1]["body"])

        comment = await self.api(bob, f"posts/{post}/comments", {"body": "Comentário abusivo"})
        protocol_comment = await self.report(alice, "comment", comment["id"], "Comentário ofensivo")
        cid_comment = await self.case_id(protocol_comment)
        await self.api(admin, f"admin/reports/{cid_comment}/resolve",
                       {"action": "remove_comment", "reason": "Ofensa confirmada"})
        messages = await self.system_messages(alice, sid)
        self.assertIn("aceita", messages[-1]["body"])
        self.assertIn("removido", messages[-1]["body"])
        self.assertIn(protocol_comment, messages[-1]["body"])
        await self.api(admin, f"admin/reports/{cid_comment}/resolve",
                       {"action": "restore_comment", "reason": "Restaurado após revisão"})
        messages = await self.system_messages(alice, sid)
        self.assertIn("atualizada", messages[-1]["body"])

        protocol_user = await self.report(alice, "targetUser", bid, "Assédio")
        cid_user = await self.case_id(protocol_user)
        await self.api(admin, f"admin/reports/{cid_user}/resolve",
                       {"action": "suspend_user", "reason": "Assédio confirmado", "days": 3})
        messages = await self.system_messages(alice, sid)
        self.assertIn("aceita", messages[-1]["body"])
        self.assertIn("suspensa por 3 dia(s)", messages[-1]["body"])
        await self.api(admin, f"admin/users/{bid}/reactivate", {"reason": "Apelação"})
        await self.api(admin, f"admin/reports/{cid_user}/resolve",
                       {"action": "resolve", "reason": "Caso encerrado"})
        messages = await self.system_messages(alice, sid)
        self.assertIn("aceita e resolvida", messages[-1]["body"])
        self.assertEqual(len(messages), 7)

        # Fluxo legado (/cases/{id}/resolve) também notifica o autor da denúncia.
        protocol_legacy = await self.report(alice, "targetUser", bid, "Outra denúncia")
        cid_legacy = await self.case_id(protocol_legacy)
        await self.api(admin, f"cases/{cid_legacy}/resolve",
                       {"action": "reject", "reason": "Encaminhamento legado"})
        messages = await self.system_messages(alice, sid)
        self.assertIn("recusada", messages[-1]["body"])
        self.assertIn("Encaminhamento legado", messages[-1]["body"])
        self.assertEqual(len(messages), 8)

        # Sugestão de palavra não é denúncia: não gera mensagem do SISTEMA.
        suggestion = (await self.api(alice, "cases", {"kind": "suggest", "category": 1,
                                                     "term": "Palavra de teste", "body": "Sugestão"}))["protocol"]
        suggestion_id = await self.case_id(suggestion)
        await self.api(admin, f"cases/{suggestion_id}/resolve",
                       {"action": "resolve", "reason": "Sugestão analisada"})
        self.assertEqual(len(await self.system_messages(alice, sid)), 8)
        await ws.close()

        # Persistência após reinício.
        await self.server.close()
        self.app = create_app(self.settings)
        self.service = self.app[SERVICES]
        self.server = TestServer(self.app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        fresh = await self.client()
        await self.api(fresh, "sessions", {"nick": "Alice", "password": "password-test"})
        persisted = await self.system_messages(fresh, sid)
        self.assertEqual(len(persisted), 8)
        self.assertIn("recusada", persisted[0]["body"])
        self.assertIn("aceita e resolvida", persisted[6]["body"])


if __name__ == "__main__":
    unittest.main()
