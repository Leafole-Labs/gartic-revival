"""Setup inicial, painel administrativo, auditoria, privacidade/legal e migração 004."""
import asyncio
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from aiohttp import ClientSession, CookieJar
from aiohttp.test_utils import TestServer

from revival.app import create_app
from revival.config import Settings
from revival.database import Database, connect
from revival.migrate import MIGRATIONS, migrate
from revival.services import SERVICES
from revival.util import now

try:
    from tests.support import bootstrap_admin
except ImportError:
    from support import bootstrap_admin


class AdminSetupStage9(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = Settings(self.root / "test.db")
        self.app = create_app(self.settings)
        self.server = TestServer(self.app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)

    async def client(self):
        client = ClientSession(base_url=self.server.make_url("/"), cookie_jar=CookieJar(unsafe=True))
        self.addAsyncCleanup(client.close)
        response = await client.get("/api/v1/session")
        client.headers.update({"Origin": self.settings.origin,
                               "X-CSRF": (await response.json())["csrf"]})
        return client

    async def call(self, client, path, data=None, method=None, status=200):
        response = await client.request(method or ("POST" if data is not None else "GET"),
                                        "/api/v1/" + path, json=data)
        value = await response.json() if response.status != 204 else {}
        self.assertEqual(response.status, status, (path, value))
        if isinstance(value, dict) and "csrf" in value:
            client.headers["X-CSRF"] = value["csrf"]
        return value

    def fields(self, nick="Admin", email="admin@example.org"):
        return dict(nick=nick, name="Administração", email=email, confirmEmail=email,
                    password="password-test", confirmPassword="password-test", accepted=True)

    async def test_setup_gate_atomicity_no_reopen_and_legal_pages(self):
        # Sem administrador: apenas setup, saúde, diagnóstico e páginas legais.
        probe = await self.client()
        home = await probe.get("/")
        self.assertEqual(home.status, 200)
        home_text = await home.text()
        self.assertIn("Configuração inicial", home_text)
        self.assertNotIn("portal.js", home_text)
        for redirect_path in ("/cadastro/", "/admin/", "/amigos/"):
            redirected = await probe.get(redirect_path, allow_redirects=False)
            self.assertEqual(redirected.status, 302)
            self.assertEqual(redirected.headers["Location"], "/")
        await self.call(probe, "categories", status=503)
        self.assertEqual((await probe.get("/health")).status, 200)
        terms = await probe.get("/termos/")
        self.assertEqual(terms.status, 200)
        terms_text = await terms.text()
        for needed in ("Termos de Serviço", "projeto independente", "Contas e responsabilidades",
                       "Conteúdo publicado", "Condutas proibidas", "Denúncias", "Encerramento de contas",
                       "/contato/"):
            self.assertIn(needed, terms_text)
        privacy = await probe.get("/privacidade/")
        self.assertEqual(privacy.status, 200)
        privacy_text = await privacy.text()
        for needed in ("Política de Privacidade", "Dados de cadastro", "Sessões e cookies",
                       "Mensagens privadas", "criptografia de ponta a ponta", "Retenção e exclusão",
                       "Direitos e contato", "SQLite"):
            self.assertIn(needed, privacy_text)
        self.assertNotIn("certificação LGPD", privacy_text.lower())
        # CSRF, validação e senha obrigatória.
        raw = ClientSession(base_url=self.server.make_url("/"), cookie_jar=probe.cookie_jar)
        self.addAsyncCleanup(raw.close)
        response = await raw.post("/api/v1/setup", json=self.fields(),
                                  headers={"Origin": self.settings.origin})
        self.assertEqual(response.status, 401)
        await response.read()
        await raw.close()
        await self.call(probe, "setup", dict(self.fields(), confirmEmail="outro@example.org"), status=400)
        await self.call(probe, "setup", dict(self.fields(), password="curta", confirmPassword="curta"), status=400)
        await self.call(probe, "setup", dict(self.fields(), accepted=False), status=400)
        # Criação concorrente: apenas uma conta administrativa vence.
        clients = [await self.client() for _ in range(5)]
        async def attempt(index):
            return await clients[index].post("/api/v1/setup", json=self.fields(
                nick=f"Admin{index}", email=f"admin{index}@example.org"),
                headers={"Origin": self.settings.origin, "X-CSRF": clients[index].headers["X-CSRF"]})
        responses = await asyncio.gather(*(attempt(index) for index in range(5)))
        statuses = sorted(response.status for response in responses)
        self.assertEqual(statuses, [200, 409, 409, 409, 409])
        winner = next(response for response in responses if response.status == 200)
        body = await winner.json()
        self.assertTrue(body["created"])
        self.assertEqual(body["redirect"], "/admin/")
        self.assertIn("sid", winner.cookies)
        for response in responses:
            if response.status != 200:
                await response.read()
        self.assertEqual(await self.app[SERVICES].db.query(
            "SELECT count(*) FROM users WHERE role='moderator'"), [(1,)])
        # Setup não reabre e o portal passa a ser servido normalmente.
        fresh = await self.client()
        self.assertFalse((await self.call(fresh, "setup"))["required"])
        await self.call(fresh, "setup", self.fields("Outro", "outro@example.org"), status=409)
        portal = await fresh.get("/")
        self.assertEqual(portal.status, 200)
        self.assertIn("/static/js/portal.js", await portal.text())
        self.assertEqual((await fresh.get("/?setup=1")).status, 200)
        # Usuário comum não acessa /admin/ nem APIs administrativas.
        await self.call(fresh, "users", self.fields("Comum", "comum@example.org"))
        await self.call(fresh, "sessions", {"nick": "Comum", "password": "password-test"})
        self.assertEqual((await fresh.get("/admin/")).status, 403)
        await self.call(fresh, "admin/overview", status=403)
        await self.call(fresh, "admin/users", status=403)
        # A conta administrativa vencedora consegue autenticar e acessar o painel.
        admin_client = await self.client()
        await self.call(admin_client, "sessions", {"nick": body["nick"], "password": "password-test"})
        self.assertEqual((await admin_client.get("/admin/")).status, 200)
        overview = await self.call(admin_client, "admin/overview")
        self.assertEqual(overview["totalUsers"], 2)
        self.assertGreaterEqual(overview["activeRooms"], 26)
        self.assertGreaterEqual(len(overview["recentActivity"]), 1)

    async def test_admin_route_and_apis_require_moderator(self):
        await bootstrap_admin(self.server, self.settings)
        # Anônimo.
        anonymous = await self.client()
        self.assertEqual((await anonymous.get("/admin/")).status, 403)
        await self.call(anonymous, "admin/overview", status=403)
        raw = ClientSession(base_url=self.server.make_url("/"))
        self.addAsyncCleanup(raw.close)
        response = await raw.get("/api/v1/admin/overview", headers={"Origin": self.settings.origin})
        self.assertEqual(response.status, 401)
        await response.read()
        # Usuário comum.
        user = await self.client()
        await self.call(user, "users", self.fields("Normal", "normal@example.org"))
        await self.call(user, "sessions", {"nick": "Normal", "password": "password-test"})
        self.assertEqual((await user.get("/admin/")).status, 403)
        await self.call(user, "admin/overview", status=403)
        await self.call(user, "admin/audit", status=403)
        await self.call(user, "admin/reports", status=403)
        await self.call(user, "admin/users/999999/suspend", {"reason": "x"}, status=403)
        # Requisição administrativa sem CSRF é recusada mesmo com sessão válida.
        admin = await self.client()
        await self.call(admin, "sessions", {"nick": "ZzAdminSetup", "password": "password-test"})
        csrf = admin.headers.pop("X-CSRF")
        response = await admin.post("/api/v1/admin/users/1/suspend", json={"reason": "x"},
                                    headers={"Origin": self.settings.origin})
        self.assertEqual(response.status, 401)
        await response.read()
        admin.headers["X-CSRF"] = csrf
        response = await admin.post("/api/v1/admin/users/1/suspend", json={"reason": "x"},
                                    headers={"Origin": "https://evil.example", "X-CSRF": csrf})
        self.assertEqual(response.status, 403)
        await response.read()
        self.assertEqual((await admin.get("/admin/")).status, 200)


class AdminOpsStage9(unittest.IsolatedAsyncioTestCase):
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
        client.headers.update({"Origin": self.settings.origin,
                               "X-CSRF": (await response.json())["csrf"]})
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

    async def test_users_sanctions_history_and_audit_protection(self):
        admin = await self.admin()
        alice, aid = await self.account("Alice")
        bob, bid = await self.account("Bob")
        users = await self.api(admin, "admin/users?q=alice")
        self.assertEqual([row["id"] for row in users["rows"]], [aid])
        self.assertEqual(users["rows"][0]["email"], "alice@example.org")
        detail = await self.api(admin, f"admin/users/{aid}")
        self.assertEqual(detail["user"]["nick"], "Alice")
        await self.api(admin, f"admin/users/{aid}/suspend", {"reason": ""}, status=400)
        await self.api(admin, f"admin/users/{aid}/suspend", {"reason": "Abuso", "days": 2})
        self.assertEqual((await self.api(admin, f"admin/users/{aid}"))["user"]["status"], "suspended")
        self.assertTrue((await self.api(admin, f"admin/users/{aid}"))["user"]["until"] > now())
        await self.api(alice, "me", status=401)
        fresh = await self.client()
        await self.api(fresh, "sessions", {"nick": "Alice", "password": "password-test"}, status=403)
        # Não é possível suspender administração em outro administrador ou a si.
        admin_id = (await self.api(admin, "me"))["id"]
        await self.api(admin, f"admin/users/{admin_id}/suspend", {"reason": "x"}, status=403)
        await self.api(admin, f"admin/users/{admin_id}/reactivate", {"reason": "x"}, status=403)
        # Elevação de privilégio por campos extras não funciona.
        await self.api(fresh, "sessions", {"nick": "Bob", "password": "password-test"})
        await self.api(bob, "me", {"name": "Bob", "current": "password-test", "role": "moderator"}, "PATCH")
        self.assertEqual((await self.service.db.query("SELECT role FROM users WHERE id=?", (bid,))), [("user",)])
        # Histórico e reativação.
        history = await self.api(admin, f"admin/users/{aid}/history")
        self.assertIn("suspend_user", [row["action"] for row in history["rows"]])
        self.assertEqual(history["rows"][0]["adminNick"], "ZzAdminSetup")
        await self.api(admin, f"admin/users/{aid}/reactivate", {"reason": "Revisado"})
        await self.api(admin, f"admin/users/{aid}/reactivate", {"reason": "De novo"}, status=409)
        login = await self.client()
        await self.api(login, "sessions", {"nick": "Alice", "password": "password-test"})
        self.assertEqual((await self.api(login, "me"))["status"], "active")
        await self.api(admin, f"admin/users/{bid}/disable", {"reason": "Encerrado"})
        await self.api(admin, f"admin/users/{bid}/reactivate", {"reason": "Retorno"})
        # Auditoria e persistência após reinício.
        audit = await self.api(admin, "admin/audit")
        actions = [row["action"] for row in audit["rows"]]
        for expected in ("suspend_user", "reactivate_user", "disable_user"):
            self.assertIn(expected, actions)
        row = audit["rows"][0]
        for field in ("adminId", "adminNick", "action", "targetType", "targetId", "reason", "createdAt"):
            self.assertIn(field, row)
        await self.server.close()
        self.app = create_app(self.settings)
        self.service = self.app[SERVICES]
        self.server = TestServer(self.app)
        await self.server.start_server()
        self.addAsyncCleanup(self.server.close)
        admin2 = await self.client()
        await self.api(admin2, "sessions", {"nick": "ZzAdminSetup", "password": "password-test"})
        after = await self.api(admin2, "admin/audit")
        self.assertIn("suspend_user", [row["action"] for row in after["rows"]])
        self.assertEqual((await self.api(admin2, f"admin/users/{bid}"))["user"]["status"], "active")

    async def test_promote_and_demote_moderator_permissions(self):
        admin = await self.admin()
        alice, aid = await self.account("Alice")
        bob, bid = await self.account("Bob")
        carol, cid = await self.account("Carol")
        await self.api(bob, f"admin/users/{aid}/promote", {"reason": "Sem permissão"}, status=403)
        await self.api(admin, f"admin/users/{aid}/promote", {"reason": ""}, status=400)
        await self.api(admin, "admin/users/999999/promote", {"reason": "Inexistente"}, status=404)
        promoted = await self.api(admin, f"admin/users/{aid}/promote", {"reason": "Ajuda na moderação"})
        self.assertEqual(promoted, {"id": aid, "role": "moderator"})
        self.assertEqual(await self.service.db.query("SELECT role FROM users WHERE id=?", (aid,)), [("moderator",)])
        admin_id = (await self.api(admin, "me"))["id"]
        await self.api(admin, f"admin/users/{admin_id}/promote", {"reason": "Própria conta"}, status=409)
        await self.api(admin, f"admin/users/{aid}/promote", {"reason": "Já é moderadora"}, status=409)
        # A sessão existente da nova moderadora passa a acessar o painel e pode promover outra conta.
        self.assertEqual((await self.api(alice, "me"))["role"], "moderator")
        self.assertEqual((await alice.get("/admin/")).status, 200)
        overview = await self.api(alice, "admin/overview")
        self.assertIn("totalUsers", overview)
        await self.api(alice, f"admin/users/{bid}/promote", {"reason": "Segundo moderador"})
        self.assertEqual((await self.api(bob, "me"))["role"], "moderator")
        # Autodemissão proibida; administração original pode remover outro moderador.
        await self.api(alice, f"admin/users/{aid}/demote", {"reason": "Autodemissão"}, status=403)
        await self.api(admin, f"admin/users/{bid}/demote", {"reason": "Retorno a usuário comum"})
        self.assertEqual((await self.api(bob, "me"))["role"], "user")
        await self.api(bob, "admin/overview", status=403)
        self.assertEqual((await bob.get("/admin/")).status, 403)
        await self.api(admin, f"admin/users/{cid}/demote", {"reason": "Não é moderadora"}, status=409)
        # Conta suspensa não pode ser promovida.
        await self.api(admin, f"admin/users/{cid}/suspend", {"reason": "Suspensão de teste"})
        await self.api(admin, f"admin/users/{cid}/promote", {"reason": "Tentativa"}, status=409)
        await self.api(admin, f"admin/users/{cid}/reactivate", {"reason": "Reativação"})
        audit = await self.api(admin, "admin/audit?page=1")
        actions = [row["action"] for row in audit["rows"]]
        self.assertIn("promote_user", actions)
        self.assertIn("demote_user", actions)
        history = await self.api(admin, f"admin/users/{aid}/history")
        self.assertIn("promote_user", [row["action"] for row in history["rows"]])

    async def test_reports_moderation_evidence_and_overview(self):
        admin = await self.admin()
        alice, aid = await self.account("Alice")
        bob, bid = await self.account("Bob")
        drawing = await self.api(bob, "drawings", {"operations": [[1, 4, [[10, 10], [20, 20]]]]})
        post_id = (await self.api(bob, "posts", {"drawing": drawing["id"], "title": "Obra"}))["id"]
        comment = await self.api(bob, f"posts/{post_id}/comments", {"body": "Comentário abusivo"})
        dm = await self.api(bob, f"messages/{aid}", {"body": "Mensagem privada secreta"})
        private_other = await self.api(bob, f"messages/{aid}", {"body": "Outra mensagem não denunciada"})
        post_case = (await self.api(alice, "cases", {"kind": "report", "target": "post",
                                                    "id": post_id, "body": "Publicação imprópria"}))["protocol"]
        comment_case = (await self.api(alice, "cases", {"kind": "report", "target": "comment",
                                                       "id": comment["id"], "body": "Comentário ofensivo"}))["protocol"]
        dm_case = (await self.api(alice, "cases", {"kind": "report", "target": "directMessage",
                                                   "id": dm["id"], "body": "Mensagem abusiva"}))["protocol"]
        reports = await self.api(admin, "admin/reports?state=open")
        self.assertGreaterEqual(len(reports["rows"]), 3)
        types = {row["reportType"] for row in reports["rows"]}
        self.assertTrue({"post", "comment", "user"} <= types)
        dm_row = next(row for row in reports["rows"] if row["body"] == "Mensagem abusiva")
        self.assertNotIn("Mensagem privada secreta", str(dm_row))
        self.assertEqual(dm_row["evidenceCount"], 1)
        # Evidência privada: só via rota específica, com registro de auditoria.
        await self.api(alice, f"admin/reports/{dm_row['id']}/evidence", status=403)
        evidence = await self.api(admin, f"admin/reports/{dm_row['id']}/evidence")
        self.assertEqual(evidence["evidence"][0]["content"]["body"], "Mensagem privada secreta")
        self.assertNotIn("Outra mensagem não denunciada", str(evidence))
        audit = await self.api(admin, "admin/audit")
        self.assertEqual(audit["rows"][0]["action"], "view_evidence")
        self.assertEqual(audit["rows"][0]["targetType"], "case")
        self.assertEqual(audit["rows"][0]["targetId"], dm_row["id"])
        # Não há rota administrativa para listar conversas ou mensagens privadas de todos.
        await self.api(admin, "admin/messages", status=404)
        await self.api(admin, f"admin/users/{bid}")  # perfil administrativo não traz DMs
        # Moderação de publicação: ocultar e restaurar.
        post_row = next(row for row in reports["rows"] if row["reportType"] == "post")
        await self.api(admin, f"admin/reports/{post_row['id']}/resolve",
                       {"action": "hide_post", "reason": ""}, status=400)
        await self.api(admin, f"admin/reports/{post_row['id']}/resolve",
                       {"action": "hide_post", "reason": "Conteúdo impróprio"})
        self.assertEqual((await self.api(alice, "posts"))["rows"], [])
        await self.api(admin, f"admin/reports/{post_row['id']}/resolve",
                       {"action": "restore_post", "reason": "Revisão favorável"})
        self.assertEqual(len((await self.api(alice, "posts"))["rows"]), 1)
        # Moderação de comentário: remover e restaurar.
        comment_row = next(row for row in reports["rows"] if row["reportType"] == "comment")
        await self.api(admin, f"admin/reports/{comment_row['id']}/resolve",
                       {"action": "remove_comment", "reason": "Ofensa"})
        self.assertEqual((await self.api(alice, f"posts/{post_id}/comments"))["rows"], [])
        await self.api(admin, f"admin/reports/{comment_row['id']}/resolve",
                       {"action": "restore_comment", "reason": "Restaurado"})
        self.assertEqual(len((await self.api(alice, f"posts/{post_id}/comments"))["rows"]), 1)
        # Medida administrativa e resolução de caso.
        await self.api(admin, f"admin/reports/{dm_row['id']}/resolve",
                       {"action": "suspend_user", "reason": "Assédio", "days": 3})
        self.assertEqual((await self.api(admin, f"admin/users/{bid}"))["user"]["status"], "suspended")
        await self.api(admin, f"admin/users/{bid}/reactivate", {"reason": "Apelação"})
        await self.api(admin, f"admin/reports/{dm_row['id']}/resolve",
                       {"action": "resolve", "reason": "Analisado"})
        overview = await self.api(admin, "admin/overview")
        for field in ("totalUsers", "onlineUsers", "activeRooms", "runningGames", "pendingReports",
                      "pendingComments", "recentActivity", "recentCases"):
            self.assertIn(field, overview)
        self.assertGreaterEqual(overview["totalUsers"], 3)
        self.assertGreaterEqual(len(overview["recentActivity"]), 1)
        all_audit = await self.api(admin, "admin/audit")
        actions = [row["action"] for row in all_audit["rows"]]
        for expected in ("view_evidence", "hide_post", "restore_post", "remove_comment",
                         "restore_comment", "suspend_user", "resolve_case"):
            self.assertIn(expected, actions)


class Migration004Tests(unittest.IsolatedAsyncioTestCase):
    async def test_upgrade_v3_preserves_rows_and_backfills_privacy(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        old = root / "v3"
        old.mkdir()
        for version in ("001.sql", "001.txt", "002.sql", "003.sql"):
            shutil.copyfile(MIGRATIONS / version, old / version)
        path = root / "legacy.db"
        with closing(connect(path)) as db:
            migrate(db, lambda: None, old)
            db.execute("""INSERT INTO principals(kind,nick,nickKey,createdAt) VALUES
                ('user','Alice','alice',10),('user','Bob','bob',11)""")
            db.execute("""INSERT INTO users(id,name,email,emailKey,passwordHash,role,status,acceptedAt,
                policyVersion,revision,verifiedAt) VALUES
                (1,'Alice','a@x.org','a@x.org','$argon2id$v=19$m=65536,t=3,p=1$YWJj$YWJj','user','active',10,'1',1,10),
                (2,'Bob','b@x.org','b@x.org','$argon2id$v=19$m=65536,t=3,p=1$YWJj$YWJj','user','active',11,'1',1,11)""")
            db.execute("""INSERT INTO friendships(lowUser,highUser,requester,state,createdAt,updatedAt)
                VALUES(1,2,1,'accepted',12,12)""")
            db.execute("INSERT INTO drawings(author,operations,revision,createdAt,updatedAt) VALUES(1,?,1,12,12)",
                       (b'[[1,4,[[1,1]]]]',))
            db.execute("INSERT INTO mural_posts(drawing,title,titleKey,state,publishedAt,updatedAt) VALUES(1,'Obra','obra','visible',12,12)")
            db.execute("INSERT INTO comments(post,author,body,createdAt) VALUES(1,2,'Oi',13)")
        async with Database(path) as db:
            self.assertEqual(await db.query("SELECT version FROM schema_migrations ORDER BY version"),
                             [(1,), (2,), (3,), (4,), (5,), (6,), (7,)])
            self.assertEqual(await db.query("SELECT nick FROM principals WHERE nickKey='sistema'"), [("SISTEMA",)])
            self.assertEqual(await db.query("SELECT state,lowUser,highUser FROM friendships"), [("accepted", 1, 2)])
            self.assertEqual(await db.query("SELECT body FROM comments"), [("Oi",)])
            self.assertEqual(await db.query("SELECT count(*) FROM user_privacy WHERE showOnline=1 AND showRoom=1"),
                             [(2,)])
            self.assertTrue(await db.query("SELECT name FROM sqlite_master WHERE name='blocks'"))
            self.assertFalse(await db.query("PRAGMA foreign_key_check"))


if __name__ == "__main__":
    unittest.main()
