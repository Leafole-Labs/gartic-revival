"""Evidências imutáveis e contexto das denúncias (versão 0.8.1)."""
import asyncio
import json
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


class ReportContextStage081(unittest.IsolatedAsyncioTestCase):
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

    async def promo_mod(self, nick):
        admin = await self.admin()
        user, uid = await self.account(nick)
        await self.api(admin, f"admin/users/{uid}/promote", {"reason": "Moderação de contexto"})
        await self.api(user, "sessions", dict(nick=nick, password="password-test"))
        return user, uid

    async def case_id(self, protocol):
        rows = await self.service.db.query("SELECT id FROM cases WHERE publicKey=?", (protocol,))
        return rows[0][0]

    async def test_dm_snapshot_context_edit_delete_new_report_and_trigger(self):
        admin = await self.admin()
        alice, aid = await self.account("AliceCtx")
        bob, bid = await self.account("BobCtx")
        before = [await self.api(bob, f"messages/{aid}", {"body": f"antes {i}"}) for i in range(1, 4)]
        original = "<img src=x onerror=window.__xss=1> mensagem original"
        target = await self.api(bob, f"messages/{aid}", {"body": original})
        after = [await self.api(bob, f"messages/{aid}", {"body": f"depois {i}"}) for i in range(1, 4)]
        justification = "Justificativa separada do denunciante"
        protocol = (await self.api(alice, "cases", {"kind": "report", "target": "directMessage",
                                                    "id": target["id"], "body": justification}))["protocol"]
        cid = await self.case_id(protocol)
        rows = await self.service.db.query("""SELECT id,kind,reference,snapshot,createdAt,author,
            originalCreatedAt,context FROM report_evidence WHERE caseId=?""", (cid,))
        self.assertEqual(len(rows), 1)
        ev_id, kind, reference, snapshot_raw, captured, author, original_at, context_raw = rows[0]
        self.assertEqual((kind, reference, author, original_at),
                         ("directMessage", target["id"], bid, target["createdAt"]))
        snapshot = json.loads(snapshot_raw)
        self.assertEqual(snapshot["body"], original)
        self.assertEqual(snapshot["authorId"], bid)
        self.assertEqual(snapshot["senderNick"], "BobCtx")
        self.assertEqual(snapshot["recipientNick"], "AliceCtx")
        self.assertNotIn("Justificativa separada", snapshot_raw)
        self.assertNotIn("antes 1", snapshot_raw)
        context = json.loads(context_raw)
        self.assertEqual(context["reportedId"], target["id"])
        self.assertEqual(context["limit"], 2)
        bodies = [item["body"] for item in context["items"]]
        self.assertEqual(bodies, ["antes 2", "antes 3", original, "depois 1", "depois 2"])
        self.assertEqual(sum(1 for item in context["items"] if item["reported"]), 1)
        # Lista administrativa continua sem expor o texto privado; rota de evidência continua estrita.
        listing = await self.api(admin, "admin/reports?state=open")
        row = next(item for item in listing["rows"] if item["id"] == cid)
        self.assertEqual(row["body"], justification)
        self.assertEqual(row["evidenceCount"], 1)
        self.assertEqual(row["evidenceKind"], "directMessage")
        self.assertEqual(row["reporterNick"], "AliceCtx")
        self.assertNotIn("mensagem original", str(row))
        evidence = await self.api(admin, f"admin/reports/{cid}/evidence")
        self.assertEqual(evidence["evidence"][0]["content"]["body"], original)
        self.assertEqual(evidence["evidence"][0]["authorId"], bid)
        self.assertEqual(evidence["evidence"][0]["originalCreatedAt"], target["createdAt"])
        self.assertNotIn("antes 2", str(evidence))
        self.assertNotIn("depois 1", str(evidence))
        self.assertNotIn("Justificativa separada", str(evidence))
        # Análise administrativa: conteúdo separado da justificativa, contexto limitado e auditoria.
        detail = await self.api(admin, f"admin/reports/{cid}")
        content = detail["content"]
        self.assertEqual((content["status"], content["contentType"], content["evidencePreserved"]),
                         ("available", "directMessage", True))
        self.assertEqual(content["original"]["body"], original)
        self.assertEqual(content["originalText"], original)
        self.assertEqual(content["current"]["body"], original)
        self.assertEqual(content["author"], {"id": bid, "nick": "BobCtx"})
        self.assertEqual(content["recipient"], {"id": aid, "nick": "AliceCtx"})
        self.assertEqual(content["publishedAt"], target["createdAt"])
        self.assertEqual(content["capturedAt"], captured)
        self.assertEqual(detail["body"], justification)
        self.assertEqual(detail["reporter"]["nick"], "AliceCtx")
        self.assertEqual(detail["context"]["source"], "snapshot")
        self.assertEqual([item["body"] for item in detail["context"]["items"]], bodies)
        context_response = await self.api(admin, f"admin/reports/{cid}/context")
        self.assertEqual([item["body"] for item in context_response["context"]["items"]], bodies)
        audit = await self.api(admin, "admin/audit")
        scopes = [entry["metadata"].get("scope") for entry in audit["rows"]
                  if entry["action"] == "view_evidence" and entry["targetId"] == cid]
        self.assertIn("analysis", scopes)
        self.assertIn("context", scopes)
        # Usuário comum não acessa nenhuma dessas rotas; moderador autorizado acessa.
        for suffix in ("", "/evidence", "/context"):
            await self.api(alice, f"admin/reports/{cid}{suffix}", status=403)
            await self.api(bob, f"admin/reports/{cid}{suffix}", status=403)
        moderator, _ = await self.promo_mod("ModCtx")
        self.assertEqual((await self.api(moderator, f"admin/reports/{cid}"))["content"]["original"]["body"], original)
        await self.api(moderator, "admin/messages", status=404)
        await self.api(moderator, "admin/reports/999999/context", status=404)
        # Trigger de imutabilidade impede sobrescrever a cópia preservada.
        with self.assertRaises(sqlite3.DatabaseError):
            await self.service.db.write(lambda db: db.execute(
                "UPDATE report_evidence SET snapshot=? WHERE id=?", ('{"body":"outro"}', ev_id)))
        self.assertEqual((await self.service.db.query("SELECT snapshot FROM report_evidence WHERE id=?", (ev_id,)))[0][0],
                         snapshot_raw)
        # Edição posterior: evidência intacta, estado Editado, conteúdo atual diferente.
        await self.service.db.write(lambda db: db.execute(
            "UPDATE direct_messages SET body=? WHERE id=?", ("mensagem editada depois", target["id"])))
        edited = await self.api(admin, f"admin/reports/{cid}")
        self.assertEqual(edited["content"]["status"], "edited")
        self.assertEqual(edited["content"]["original"]["body"], original)
        self.assertEqual(edited["content"]["current"]["body"], "mensagem editada depois")
        self.assertEqual((await self.api(admin, f"admin/reports/{cid}/evidence"))["evidence"][0]["content"]["body"], original)
        # Nova denúncia gera nova evidência própria, sem apagar a anterior.
        new_protocol = (await self.api(alice, "cases", {"kind": "report", "target": "directMessage",
                                                         "id": target["id"], "body": "Nova denúncia"}))["protocol"]
        new_cid = await self.case_id(new_protocol)
        new_ev = await self.service.db.query("SELECT id,snapshot FROM report_evidence WHERE caseId=?", (new_cid,))
        self.assertEqual(len(new_ev), 1)
        self.assertEqual(json.loads(new_ev[0][1])["body"], "mensagem editada depois")
        self.assertEqual((await self.service.db.query("SELECT snapshot FROM report_evidence WHERE caseId=?", (cid,)))[0][0],
                         snapshot_raw)
        # Exclusão da mensagem: evidência e contexto preservados, estado Excluído.
        await self.service.db.write(lambda db: db.execute("DELETE FROM direct_messages WHERE id=?", (target["id"],)))
        deleted = await self.api(admin, f"admin/reports/{cid}")
        self.assertEqual(deleted["content"]["status"], "deleted")
        self.assertEqual(deleted["content"]["original"]["body"], original)
        self.assertTrue(deleted["content"]["evidencePreserved"])
        self.assertEqual(deleted["context"]["source"], "snapshot")
        self.assertEqual((await self.api(admin, f"admin/reports/{cid}/evidence"))["evidence"][0]["content"]["body"], original)
        # Nova denúncia do alvo excluído falha; a evidência antiga permanece.
        await self.api(alice, "cases", {"kind": "report", "target": "directMessage",
                                        "id": target["id"], "body": "Alvo removido"}, status=404)
        self.assertEqual((await self.service.db.query("SELECT snapshot FROM report_evidence WHERE caseId=?", (cid,)))[0][0],
                         snapshot_raw)
        # Restaurar/inserir a mensagem não sobrescreve a cópia original.
        await self.service.db.write(lambda db: db.execute(
            """INSERT INTO direct_messages(id,sender,recipient,body,createdAt,readAt)
               VALUES(?,?,?,?,?,NULL)""", (target["id"], bid, aid, "mensagem restaurada", target["createdAt"])))
        restored = await self.api(admin, f"admin/reports/{cid}")
        self.assertEqual(restored["content"]["status"], "edited")
        self.assertEqual(restored["content"]["original"]["body"], original)
        self.assertEqual((await self.service.db.query("SELECT snapshot FROM report_evidence WHERE caseId=?", (cid,)))[0][0],
                         snapshot_raw)

    async def test_comment_post_legacy_evidence_and_admin_actions(self):
        admin = await self.admin()
        alice, aid = await self.account("AlicePub")
        bob, bid = await self.account("BobRep")
        drawing = await self.api(alice, "drawings", {"operations": [[1, 4, [[10, 10], [50, 50]]]]})
        post = await self.api(alice, "posts", {"drawing": drawing["id"], "title": "Título original <b>post</b>"})
        comment = await self.api(alice, f"posts/{post['id']}/comments", {"body": "Comentário original <i>texto</i>"})
        comment_protocol = (await self.api(bob, "cases", {"kind": "report", "target": "comment",
                                                          "id": comment["id"], "body": "Denúncia do comentário"}))["protocol"]
        comment_case = await self.case_id(comment_protocol)
        comment_detail = await self.api(admin, f"admin/reports/{comment_case}")
        cc = comment_detail["content"]
        self.assertEqual((cc["status"], cc["contentType"], cc["original"]["body"], cc["current"]["body"]),
                         ("available", "comment", "Comentário original <i>texto</i>", "Comentário original <i>texto</i>"))
        self.assertEqual(cc["author"], {"id": aid, "nick": "AlicePub"})
        self.assertEqual(cc["source"]["postTitle"], "Título original <b>post</b>")
        self.assertEqual(comment_detail["body"], "Denúncia do comentário")
        self.assertNotEqual(cc["original"]["body"], comment_detail["body"])
        # Edição direta e remoção/restauração administrativa.
        await self.service.db.write(lambda db: db.execute(
            "UPDATE comments SET body=? WHERE id=?", ("Comentário editado", comment["id"])))
        edited = await self.api(admin, f"admin/reports/{comment_case}")
        self.assertEqual((edited["content"]["status"], edited["content"]["original"]["body"],
                          edited["content"]["current"]["body"]),
                         ("edited", "Comentário original <i>texto</i>", "Comentário editado"))
        await self.api(admin, f"admin/reports/{comment_case}/resolve",
                       {"action": "remove_comment", "reason": "Remoção de teste"})
        removed = await self.api(admin, f"admin/reports/{comment_case}")
        self.assertEqual(removed["content"]["status"], "deleted")
        self.assertEqual(removed["content"]["original"]["body"], "Comentário original <i>texto</i>")
        self.assertEqual((await self.api(admin, f"admin/reports/{comment_case}/evidence"))["evidence"][0]["content"]["body"],
                         "Comentário original <i>texto</i>")
        # Restaurar o comentário não muda a evidência; como o texto atual difere, permanece Editado.
        await self.api(admin, f"admin/reports/{comment_case}/resolve",
                       {"action": "restore_comment", "reason": "Restauração de teste"})
        restored = await self.api(admin, f"admin/reports/{comment_case}")
        self.assertEqual(restored["content"]["status"], "edited")
        self.assertEqual(restored["content"]["original"]["body"], "Comentário original <i>texto</i>")
        # Publicação: evidência inclui título e operações do desenho; ocultar/restaurar e editar título.
        post_protocol = (await self.api(bob, "cases", {"kind": "report", "target": "post",
                                                       "id": post["id"], "body": "Denúncia da publicação"}))["protocol"]
        post_case = await self.case_id(post_protocol)
        post_detail = await self.api(admin, f"admin/reports/{post_case}")
        pc = post_detail["content"]
        self.assertEqual((pc["status"], pc["contentType"], pc["original"]["title"]),
                         ("available", "post", "Título original <b>post</b>"))
        self.assertEqual(pc["original"]["operations"], [[1, 4, [[10, 10], [50, 50]]]])
        self.assertEqual(pc["current"]["operations"], pc["original"]["operations"])
        await self.api(admin, f"admin/reports/{post_case}/resolve",
                       {"action": "hide_post", "reason": "Publicação oculta"})
        hidden = await self.api(admin, f"admin/reports/{post_case}")
        self.assertEqual(hidden["content"]["status"], "deleted")
        self.assertEqual(hidden["content"]["original"]["title"], "Título original <b>post</b>")
        self.assertEqual(hidden["content"]["original"]["operations"], [[1, 4, [[10, 10], [50, 50]]]])
        await self.api(admin, f"admin/reports/{post_case}/resolve",
                       {"action": "restore_post", "reason": "Publicação restaurada"})
        await self.service.db.write(lambda db: db.execute(
            "UPDATE mural_posts SET title=? WHERE id=?", ("Título atualizado", post["id"])))
        post_edited = await self.api(admin, f"admin/reports/{post_case}")
        self.assertEqual((post_edited["content"]["status"], post_edited["content"]["original"]["title"],
                          post_edited["content"]["current"]["title"]),
                         ("edited", "Título original <b>post</b>", "Título atualizado"))
        # Compatibilidade: evidência legada v1 é lida e normalizada sem perder o corpo antigo.
        legacy_comment = await self.service.db.write(lambda db: db.execute(
            "INSERT INTO comments(post,author,body,createdAt) VALUES(?,?,?,?)",
            (post["id"], aid, "Comentário legado", 999)).lastrowid)
        legacy_case = await self.service.db.write(lambda db: self._legacy_comment_case(
            db, legacy_comment, aid, bid, "Legado v1"))
        self.assertEqual((await self.service.db.query(
            "SELECT count(*) FROM report_evidence WHERE caseId=?", (legacy_case,))), [(1,)])
        legacy_analysis = await self.api(admin, f"admin/reports/{legacy_case}")
        self.assertEqual(legacy_analysis["content"]["status"], "available")
        self.assertTrue(legacy_analysis["content"]["legacyEvidence"])
        self.assertEqual(legacy_analysis["content"]["original"]["body"], "Comentário legado")
        self.assertEqual(legacy_analysis["content"]["author"], {"id": aid, "nick": "AlicePub"})
        # Denúncia antiga sem evidência: Indisponível, sem inventar cópia; metadados preservados.
        old_case = await self.service.db.write(lambda db: db.execute(
            """INSERT INTO cases(publicKey,kind,author,body,state,createdAt,post)
               VALUES(?, 'report', ?, 'Denúncia antiga sem evidência', 'open', ?, ?)""",
            ("legacy-no-evidence", bid, 1000, post["id"])).lastrowid)
        old = await self.api(admin, f"admin/reports/{old_case}")
        self.assertEqual(old["content"]["status"], "unavailable")
        self.assertFalse(old["content"]["evidencePreserved"])
        self.assertIsNone(old["content"]["original"])
        self.assertEqual(old["body"], "Denúncia antiga sem evidência")
        self.assertEqual(old["content"]["current"]["title"], "Título atualizado")
        await self.api(admin, f"admin/reports/{old_case}/evidence", status=404)
        listing = await self.api(admin, "admin/reports?state=open")
        self.assertTrue(any(item["id"] == old_case for item in listing["rows"]))

    def _legacy_comment_case(self, db, comment_id, author, reporter, body):
        row = db.execute("SELECT id,author,body,createdAt FROM comments WHERE id=?", (comment_id,)).fetchone()
        snapshot = json.dumps({"id": row[0], "author": row[1], "body": row[2], "createdAt": row[3]},
                              ensure_ascii=False)
        stamp = now()
        cid = db.execute("""INSERT INTO cases(publicKey,kind,author,body,state,createdAt,comment)
            VALUES(?, 'report', ?, ?, 'open', ?, ?)""",
            ("legacy-v1-" + str(comment_id), reporter, body, stamp, comment_id)).lastrowid
        db.execute("""INSERT INTO report_evidence(caseId,kind,reference,snapshot,createdAt)
            VALUES(?, 'comment', ?, ?, ?)""", (cid, comment_id, snapshot, stamp))
        return cid

    async def test_room_message_user_room_context_and_legacy_without_evidence(self):
        admin = await self.admin()
        alice, aid = await self.account("AliceSala")
        bob, bid = await self.account("BobSala")
        carol, cid_user = await self.account("CarolSala")
        config = dict(name="Sala Evidência", visibility="public", categories=[1], target=50,
                      drawSec=30, intervalSec=5, difficulty=0, capacity=4, toolkit="full")
        created_room = await self.api(alice, "rooms", config)
        code = created_room["publicKey"]
        room = await self.api(alice, f"rooms/{code}")
        await self.api(alice, f"rooms/{code}/join", {})
        await self.api(bob, f"rooms/{code}/join", {})
        member = await self.service.db.query("""SELECT id,joinedAt FROM room_members
            WHERE room=? AND principal=? AND leftAt IS NULL""", (room["id"], aid))
        member_id, joined = member[0]
        base = joined + 1000

        def add_messages(db):
            ids = []
            for index, body in enumerate(["sala antes 1", "sala antes 2", "sala antes 3",
                                          "MENSAGEM DA SALA ORIGINAL", "sala depois 1",
                                          "sala depois 2", "sala depois 3"]):
                ids.append(db.execute("""INSERT INTO messages(room,principal,member,commandKey,body,createdAt)
                    VALUES(?,?,?,?,?,?)""", (room["id"], aid, member_id, f"ctx{index}",
                                             body, base + index)).lastrowid)
            return ids
        message_ids = await self.service.db.write(add_messages)
        target_message = message_ids[3]
        rep_protocol = (await self.api(bob, "cases", {"kind": "report", "target": "message",
                                                      "id": target_message, "body": "Denúncia de chat"}))["protocol"]
        rep_case = await self.case_id(rep_protocol)
        detail = await self.api(admin, f"admin/reports/{rep_case}")
        mc = detail["content"]
        self.assertEqual((mc["status"], mc["contentType"], mc["original"]["body"]),
                         ("available", "roomMessage", "MENSAGEM DA SALA ORIGINAL"))
        self.assertEqual(mc["author"], {"id": aid, "nick": "AliceSala"})
        self.assertEqual(mc["source"]["roomName"], "Sala Evidência")
        self.assertEqual(detail["context"]["source"], "snapshot")
        self.assertEqual([item["body"] for item in detail["context"]["items"]],
                         ["sala antes 2", "sala antes 3", "MENSAGEM DA SALA ORIGINAL",
                          "sala depois 1", "sala depois 2"])
        # Editar/remover/restaurar mensagem de sala preserva a evidência.
        await self.service.db.write(lambda db: db.execute(
            "UPDATE messages SET body=? WHERE id=?", ("mensagem de sala editada", target_message)))
        edited = await self.api(admin, f"admin/reports/{rep_case}")
        self.assertEqual((edited["content"]["status"], edited["content"]["original"]["body"],
                          edited["content"]["current"]["body"]),
                         ("edited", "MENSAGEM DA SALA ORIGINAL", "mensagem de sala editada"))
        await self.service.db.write(lambda db: db.execute(
            "UPDATE messages SET removedAt=? WHERE id=?", (now(), target_message)))
        removed = await self.api(admin, f"admin/reports/{rep_case}")
        self.assertEqual(removed["content"]["status"], "deleted")
        self.assertEqual(removed["content"]["original"]["body"], "MENSAGEM DA SALA ORIGINAL")
        await self.service.db.write(lambda db: db.execute(
            "UPDATE messages SET removedAt=NULL WHERE id=?", (target_message,)))
        restored = await self.api(admin, f"admin/reports/{rep_case}")
        self.assertEqual(restored["content"]["status"], "edited")
        self.assertEqual(restored["content"]["original"]["body"], "MENSAGEM DA SALA ORIGINAL")
        # Usuário alvo: perfil preservado, estado atual separado e vínculo de perfil.
        user_protocol = (await self.api(bob, "cases", {"kind": "report", "target": "targetUser",
                                                       "id": cid_user, "body": "Denúncia de perfil"}))["protocol"]
        user_case = await self.case_id(user_protocol)
        user_detail = await self.api(admin, f"admin/reports/{user_case}")
        uc = user_detail["content"]
        self.assertEqual((uc["status"], uc["contentType"], uc["original"]["nick"]),
                         ("available", "user", "CarolSala"))
        self.assertEqual(uc["author"], {"id": cid_user, "nick": "CarolSala"})
        self.assertEqual(uc["link"]["url"], "/perfil/CarolSala")
        await self.api(admin, f"admin/reports/{user_case}/resolve",
                       {"action": "suspend_user", "reason": "Suspensão de teste", "days": 2})
        suspended = await self.api(admin, f"admin/reports/{user_case}")
        self.assertEqual(suspended["content"]["status"], "available")
        self.assertEqual(suspended["content"]["current"]["stateLabel"], "Conta suspensa")
        self.assertEqual(suspended["content"]["original"]["nick"], "CarolSala")
        # Sala: nome/visibilidade preservados; edição vira Editado e arquivamento vira Excluído.
        room_protocol = (await self.api(bob, "cases", {"kind": "report", "target": "room",
                                                       "id": room["id"], "body": "Denúncia de sala"}))["protocol"]
        room_case = await self.case_id(room_protocol)
        room_detail = await self.api(admin, f"admin/reports/{room_case}")
        rc = room_detail["content"]
        self.assertEqual((rc["status"], rc["contentType"], rc["original"]["name"]),
                         ("available", "room", "Sala Evidência"))
        self.assertEqual(rc["author"], {"id": aid, "nick": "AliceSala"})
        await self.api(alice, f"rooms/{code}/leave", {})
        await self.api(bob, f"rooms/{code}/leave", {})
        await self.api(alice, f"rooms/{code}", {"name": "Sala Editada", "categories": [1],
                                                "visibility": "public", "target": 50, "drawSec": 30,
                                                "intervalSec": 5, "difficulty": 0, "capacity": 4,
                                                "toolkit": "full", "revision": room["revision"]}, "PATCH")
        room_edited = await self.api(admin, f"admin/reports/{room_case}")
        self.assertEqual((room_edited["content"]["status"], room_edited["content"]["original"]["name"],
                          room_edited["content"]["current"]["name"]),
                         ("edited", "Sala Evidência", "Sala Editada"))
        await self.service.db.write(lambda db: db.execute(
            "UPDATE rooms SET archivedAt=? WHERE id=?", (now(), room["id"])))
        room_archived = await self.api(admin, f"admin/reports/{room_case}")
        self.assertEqual(room_archived["content"]["status"], "deleted")
        self.assertEqual(room_archived["content"]["original"]["name"], "Sala Evidência")
        # Sala antiga sem evidência: Indisponível, metadados e fallback atual preservados.
        old_room_case = await self.service.db.write(lambda db: db.execute(
            """INSERT INTO cases(publicKey,kind,author,body,state,createdAt,room)
               VALUES('legacy-room-noev','report',?,'Denúncia antiga de sala','open',?,?)""",
            (bid, 1000, room["id"])).lastrowid)
        old_room = await self.api(admin, f"admin/reports/{old_room_case}")
        self.assertEqual(old_room["content"]["status"], "unavailable")
        self.assertFalse(old_room["content"]["evidencePreserved"])
        self.assertIsNone(old_room["content"]["original"])
        self.assertEqual(old_room["content"]["current"]["name"], "Sala Editada")
        await self.api(admin, f"admin/reports/{old_room_case}/evidence", status=404)


class Migration007Tests(unittest.IsolatedAsyncioTestCase):
    async def test_upgrade_v6_to_v7_preserves_evidence_and_expands_kinds(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        old = root / "v6"
        old.mkdir()
        for name in ("001.sql", "001.txt", "002.sql", "003.sql", "004.sql", "005.sql", "006.sql"):
            shutil.copyfile(MIGRATIONS / name, old / name)
        path = root / "legacy.db"
        with closing(connect(path)) as db:
            migrate(db, lambda: None, old)
            author_id = db.execute("""INSERT INTO principals(kind,nick,nickKey,createdAt)
                VALUES('user','Autor','autor',10)""").lastrowid
            reporter_id = db.execute("""INSERT INTO principals(kind,nick,nickKey,createdAt)
                VALUES('user','Denunciante','denunciante',11)""").lastrowid
            for uid, name, email, created in ((author_id, 'Autor', 'a@x.org', 10),
                                              (reporter_id, 'Denunciante', 'd@x.org', 11)):
                db.execute("""INSERT INTO users(id,name,email,emailKey,passwordHash,role,status,
                    acceptedAt,policyVersion,revision,verifiedAt,canRestore) VALUES
                    (?,?,?,?,?, 'user','active',?, '1',1,?,0)""",
                    (uid, name, email, email,
                     '$argon2id$v=19$m=65536,t=3,p=1$YWJj$YWJj', created, created))
            db.execute("""INSERT INTO cases(publicKey,kind,author,body,state,createdAt,targetUser)
                VALUES('legacy-001','report',?,'Denúncia legada','open',1000,?)""",
                (reporter_id, author_id))
            cid = db.execute("SELECT id FROM cases WHERE publicKey='legacy-001'").fetchone()[0]
            db.execute("""INSERT INTO report_evidence(caseId,kind,reference,snapshot,createdAt)
                VALUES(?, 'user', ?, ?, 1001)""",
                (cid, author_id, json.dumps({"id": author_id, "nick": "Autor", "createdAt": 10})))
        async with Database(path) as db:
            self.assertEqual(await db.query("SELECT version FROM schema_migrations ORDER BY version"),
                             [(1,), (2,), (3,), (4,), (5,), (6,), (7,)])
            rows = await db.query("""SELECT caseId,kind,reference,snapshot,createdAt,author,
                originalCreatedAt,context FROM report_evidence""")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][:5], (cid, "user", author_id, json.dumps({"id": author_id, "nick": "Autor", "createdAt": 10}), 1001))
            self.assertEqual(rows[0][5:], (None, None, None))
            self.assertEqual(await db.query("SELECT count(*) FROM cases WHERE id=?", (cid,)), [(1,)])
            self.assertEqual(await db.query("SELECT count(*) FROM sqlite_master WHERE type='table'"), [(38,)])
            self.assertFalse(await db.query("PRAGMA foreign_key_check"))
            # Novo tipo room é aceito; a cópia é imutável.
            await db.write(lambda conn: conn.execute(
                """INSERT INTO report_evidence(caseId,kind,reference,snapshot,createdAt,author,
                   originalCreatedAt,context) VALUES(?, 'room', NULL, ?, 1002, ?, 10, NULL)""",
                (cid, json.dumps({"kind": "room"}), author_id)))
            with self.assertRaises(sqlite3.DatabaseError):
                await db.write(lambda conn: conn.execute(
                    "UPDATE report_evidence SET snapshot='{}' WHERE kind='room'"))
            with self.assertRaises(sqlite3.DatabaseError):
                await db.write(lambda conn: conn.execute(
                    "DELETE FROM report_evidence WHERE kind='room'"))
        backups = list((root / "backups").glob("*.sqlite3"))
        versions = set()
        for backup in backups:
            with closing(connect(backup, True)) as old_db:
                versions.add(old_db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0])
        self.assertIn(6, versions)


if __name__ == "__main__":
    unittest.main()
