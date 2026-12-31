"""Configuração inicial e painel administrativo protegido do Re:Art."""
import json

from . import evidence as evidence_store, system
from .accounts import email as valid_email, password as valid_password
from .api import Invalid, endpoint, integer, limit, nick, require, text
from .routes import session_response
from .util import now

CASE_COLUMNS = """c.*,cm.body commentBody,cm.removedAt commentRemovedAt,cm.author commentAuthor,
    cp.nick commentNick,p.title postTitle,p.state postState,p.drawing postDrawing,
    dp.nick postAuthorNick,a.nick targetName,ra.nick reporterNick,ra.id reporterId,
    (SELECT kind FROM report_evidence e WHERE e.caseId=c.id ORDER BY e.id LIMIT 1) evidenceKind,
    (SELECT count(*) FROM report_evidence e WHERE e.caseId=c.id) evidenceCount,
    (SELECT count(*) FROM case_actions ca WHERE ca.caseId=c.id) actionCount
    FROM cases c
    LEFT JOIN comments cm ON cm.id=c.comment
    LEFT JOIN users cu ON cu.id=cm.author LEFT JOIN principals cp ON cp.id=cu.id
    LEFT JOIN mural_posts p ON p.id=c.post
    LEFT JOIN drawings d ON d.id=p.drawing LEFT JOIN users du ON du.id=d.author
    LEFT JOIN principals dp ON dp.id=du.id
    LEFT JOIN users tu ON tu.id=c.targetUser LEFT JOIN principals a ON a.id=tu.id
    LEFT JOIN principals ra ON ra.id=c.author"""


def admin_limit(c):
    limit(c.s, ("admin", c.uid), 240, 60)


def audit(db, admin, action, target_type, target_id, reason, metadata=None, stamp=None):
    db.execute("""INSERT INTO admin_audit(admin,action,targetType,targetId,reason,metadata,createdAt)
        VALUES(?,?,?,?,?,?,?)""",
        (admin, action, target_type, target_id, reason,
         json.dumps(metadata or {}, ensure_ascii=False), stamp or now()))


def report_type(row):
    if row.get("comment") is not None:
        return "comment"
    if row.get("post") is not None:
        return "post"
    if row.get("targetUser") is not None:
        return "user"
    if row.get("message") is not None:
        return "roomMessage"
    if row.get("room") is not None:
        return "room"
    if row.get("evidenceKind") in ("directMessage", "comment", "post", "roomMessage", "user", "room"):
        return row["evidenceKind"]
    return row.get("kind", "case")


@endpoint("GET", "/setup")
async def setup_state(c, d):
    return {"required": not await c.s.has_admin()}


@endpoint("POST", "/setup")
async def setup(c, d):
    limit(c.s, ("setup", c.ip), 20, 3600)
    if await c.s.has_admin():
        raise Invalid("Configuração inicial já concluída.", 409)
    name, login, address = text(d.get("name"), 40), nick(d.get("nick")), valid_email(d.get("email"))
    require(d.get("accepted") is True and valid_email(d.get("confirmEmail")) == address)
    hashed = await c.s.passwords.hash(valid_password(d))

    def create(db):
        require(not db.execute("SELECT 1 FROM users WHERE role='moderator' LIMIT 1").fetchone(),
                "Configuração inicial já concluída.", 409)
        stamp = now()
        uid = db.execute("INSERT INTO principals(kind,nick,nickKey,createdAt) VALUES('user',?,?,?)",
                         (login, login.lower(), stamp)).lastrowid
        db.execute("""INSERT INTO users(id,name,email,emailKey,passwordHash,role,status,acceptedAt,
            policyVersion,revision,verifiedAt,canRestore)
            VALUES(?,?,?,?,?,'moderator','active',?,'1',1,?,1)""",
            (uid, name, address, address, hashed, stamp, stamp))
        db.execute("INSERT INTO user_privacy(user,updatedAt) VALUES(?,?)", (uid, stamp))
        audit(db, uid, "setup_admin", "user", uid, "Criação da primeira conta administrativa", None, stamp)
        return uid
    uid = await c.db.write(create)
    await c.s.sessions.revoke(c.session)
    await c.s.disconnect(c.session.id)
    new = await c.s.sessions.create(uid, hashed)
    return session_response(c.s, new, {"created": True, "nick": login, "redirect": "/admin/"})


@endpoint("GET", "/admin/overview", "mod")
async def overview(c, d):
    admin_limit(c)
    total = await c.one("""SELECT count(*) n FROM users u JOIN principals p ON p.id=u.id
        WHERE p.nickKey!=?""", system.NICK_KEY)
    active = await c.one("""SELECT count(*) n FROM users u JOIN principals p ON p.id=u.id
        WHERE u.status='active' AND p.nickKey!=?""", system.NICK_KEY)
    online_set = await c.s.online_users()
    active_ids = {row["id"] for row in await c.rows("""SELECT u.id FROM users u
        JOIN principals p ON p.id=u.id WHERE u.status='active' AND p.nickKey!=?""", system.NICK_KEY)}
    online_count = len(online_set & active_ids)
    active_rooms = await c.one("SELECT count(*) n FROM rooms WHERE archivedAt IS NULL")
    occupied_rooms = await c.one("""SELECT count(*) n FROM rooms r WHERE r.archivedAt IS NULL AND
        EXISTS(SELECT 1 FROM room_members rm WHERE rm.room=r.id AND rm.leftAt IS NULL)""")
    running_games = await c.one("SELECT count(*) n FROM games WHERE state='running'")
    pending_reports = await c.one("SELECT count(*) n FROM cases WHERE kind='report' AND state='open'")
    pending_comments = await c.one("""SELECT count(DISTINCT c.comment) n FROM cases c
        JOIN comments cm ON cm.id=c.comment WHERE c.state='open' AND cm.removedAt IS NULL""")
    audit_rows = await c.rows("""SELECT a.id,a.admin adminId,an.nick adminNick,a.action,a.targetType,
        a.targetId,a.reason,a.createdAt FROM admin_audit a JOIN principals an ON an.id=a.admin
        ORDER BY a.createdAt DESC,a.id DESC LIMIT 12""")
    recent_cases = await c.rows(f"""SELECT {CASE_COLUMNS} ORDER BY c.id DESC LIMIT 6""")
    for row in recent_cases:
        row["reportType"] = report_type(row)
    return {
        "totalUsers": total["n"], "activeUsers": active["n"], "onlineUsers": online_count,
        "activeRooms": active_rooms["n"], "occupiedRooms": occupied_rooms["n"], "runningGames": running_games["n"],
        "pendingReports": pending_reports["n"], "pendingComments": pending_comments["n"],
        "recentActivity": audit_rows, "recentCases": recent_cases,
    }


@endpoint("GET", "/admin/users", "mod")
async def admin_users(c, d):
    admin_limit(c)
    q = d.get("q", "")
    require(isinstance(q, str) and len(q) <= 60)
    term = q.strip().lower()
    rows = await c.rows("""SELECT u.id,p.nick,u.name,u.email,u.role,u.status,u.canRestore,u.until,p.createdAt,
        u.avatar IS NOT NULL avatar,
        (SELECT count(*) FROM cases cs WHERE cs.targetUser=u.id AND cs.state='open') openCases
        FROM users u JOIN principals p ON p.id=u.id
        WHERE p.nickKey!=? AND (?='' OR instr(p.nickKey,?)>0 OR instr(lower(u.email),?)>0
              OR instr(lower(u.name),?)>0)
        ORDER BY p.nickKey LIMIT 21 OFFSET ?""", system.NICK_KEY, term, term, term, term,
        20 * (integer(d.get("page", 1), 1, 100000) - 1))
    return {"rows": rows[:20], "hasMore": len(rows) > 20}


async def history_for(c, uid):
    return await c.rows("""SELECT a.id,a.admin adminId,an.nick adminNick,a.action,a.targetType,a.targetId,
        a.reason,a.metadata,a.createdAt FROM admin_audit a JOIN principals an ON an.id=a.admin
        WHERE (a.targetType='user' AND a.targetId=?)
           OR (a.targetType='case' AND a.targetId IN (SELECT id FROM cases WHERE targetUser=?))
           OR (a.targetType IN ('comment','post') AND a.targetId IN (
                SELECT cm.id FROM comments cm WHERE cm.author=?
                UNION SELECT p.id FROM mural_posts p JOIN drawings d ON d.id=p.drawing WHERE d.author=?))
        ORDER BY a.createdAt DESC,a.id DESC LIMIT 40""", uid, uid, uid, uid)


@endpoint("GET", "/admin/users/{number}", "mod")
async def admin_user(c, d, number):
    admin_limit(c)
    uid = integer(number)
    rows = await c.rows("""SELECT u.id,p.nick,u.name,u.email,u.role,u.status,u.canRestore,u.until,p.createdAt,
        u.verifiedAt,u.avatar IS NOT NULL avatar,
        (SELECT count(*) FROM cases cs WHERE cs.targetUser=u.id) casesCount,
        (SELECT count(*) FROM cases cs WHERE cs.targetUser=u.id AND cs.state='open') openCases
        FROM users u JOIN principals p ON p.id=u.id WHERE u.id=? AND p.nickKey!=?""",
        uid, system.NICK_KEY)
    require(rows, "Usuário não encontrado", 404)
    cases = await c.rows(f"""SELECT {CASE_COLUMNS} WHERE c.targetUser=? OR c.comment IN
        (SELECT id FROM comments WHERE author=?) OR c.post IN
        (SELECT p.id FROM mural_posts p JOIN drawings d ON d.id=p.drawing WHERE d.author=?)
        ORDER BY c.id DESC LIMIT 20""", uid, uid, uid)
    for case in cases:
        case["reportType"] = report_type(case)
    return {"user": rows[0], "history": await history_for(c, uid), "cases": cases}


@endpoint("GET", "/admin/users/{number}/history", "mod")
async def admin_user_history(c, d, number):
    admin_limit(c)
    uid = integer(number)
    require(not await system.is_system(c, uid), "Usuário não encontrado", 404)
    await c.one("SELECT id FROM users WHERE id=?", uid)
    rows = await history_for(c, uid)
    page = integer(d.get("page", 1), 1, 100000)
    start = 20 * (page - 1)
    return {"rows": rows[start:start + 20], "hasMore": len(rows) > start + 20}


async def suspend_user(c, uid, reason, days):
    stamp = now()
    until = stamp + days * 86400000

    def store(db):
        row = db.execute("SELECT role FROM users WHERE id=?", (uid,)).fetchone()
        require(row, "Usuário não encontrado", 404)
        require(not system.is_system_db(db, uid), "Conta reservada do sistema não pode ser alterada.", 403)
        require(row[0] == "user", "Não é possível aplicar sanção a uma conta administrativa.", 403)
        require(uid != c.uid, "Não é possível aplicar sanção a si próprio.", 403)
        db.execute("""UPDATE users SET status='suspended',until=?,revision=revision+1 WHERE id=?""",
                   (until, uid))
        db.execute("UPDATE user_sessions SET revokedAt=? WHERE principal=? AND revokedAt IS NULL", (stamp, uid))
        db.execute("UPDATE account_tokens SET consumedAt=? WHERE user=? AND consumedAt IS NULL", (stamp, uid))
        audit(db, c.uid, "suspend_user", "user", uid, reason, {"days": days, "until": until}, stamp)
    await c.db.write(store)
    await c.s.revoke_connections(uid)
    return until


@endpoint("POST", "/admin/users/{number}/suspend", "mod")
async def admin_suspend(c, d, number):
    admin_limit(c)
    limit(c.s, ("admin-action", c.uid), 60, 60)
    uid = integer(number)
    reason = text(d.get("reason"), 2000)
    days = integer(d.get("days", 7), 1, 365)
    until = await suspend_user(c, uid, reason, days)
    return {"id": uid, "status": "suspended", "until": until}


@endpoint("POST", "/admin/users/{number}/reactivate", "mod")
async def admin_reactivate(c, d, number):
    admin_limit(c)
    limit(c.s, ("admin-action", c.uid), 60, 60)
    uid = integer(number)
    reason = text(d.get("reason"), 2000)

    def store(db):
        row = db.execute("SELECT role,status FROM users WHERE id=?", (uid,)).fetchone()
        require(row, "Usuário não encontrado", 404)
        require(not system.is_system_db(db, uid), "Conta reservada do sistema não pode ser alterada.", 403)
        require(row[0] == "user", "Não é possível alterar uma conta administrativa.", 403)
        require(row[1] != "active", "Conta já está ativa.", 409)
        stamp = now()
        db.execute("""UPDATE users SET status='active',until=NULL,verifiedAt=coalesce(verifiedAt,?),
            revision=revision+1 WHERE id=?""", (stamp, uid))
        audit(db, c.uid, "reactivate_user", "user", uid, reason, None, stamp)
    await c.db.write(store)
    return {"id": uid, "status": "active"}


@endpoint("POST", "/admin/users/{number}/disable", "mod")
async def admin_disable(c, d, number):
    admin_limit(c)
    limit(c.s, ("admin-action", c.uid), 60, 60)
    uid = integer(number)
    reason = text(d.get("reason"), 2000)

    def store(db):
        row = db.execute("SELECT role FROM users WHERE id=?", (uid,)).fetchone()
        require(row, "Usuário não encontrado", 404)
        require(not system.is_system_db(db, uid), "Conta reservada do sistema não pode ser alterada.", 403)
        require(row[0] == "user", "Não é possível aplicar sanção a uma conta administrativa.", 403)
        require(uid != c.uid, "Não é possível aplicar sanção a si próprio.", 403)
        stamp = now()
        db.execute("UPDATE users SET status='disabled',until=NULL,revision=revision+1 WHERE id=?", (uid,))
        db.execute("UPDATE user_sessions SET revokedAt=? WHERE principal=? AND revokedAt IS NULL", (stamp, uid))
        db.execute("UPDATE account_tokens SET consumedAt=? WHERE user=? AND consumedAt IS NULL", (stamp, uid))
        audit(db, c.uid, "disable_user", "user", uid, reason, None, stamp)
    await c.db.write(store)
    await c.s.revoke_connections(uid)
    return {"id": uid, "status": "disabled"}


@endpoint("POST", "/admin/users/{number}/promote", "mod")
async def admin_promote(c, d, number):
    admin_limit(c)
    limit(c.s, ("admin-action", c.uid), 60, 60)
    uid = integer(number)
    reason = text(d.get("reason"), 2000)

    def store(db):
        row = db.execute("SELECT role,status FROM users WHERE id=?", (uid,)).fetchone()
        require(row, "Usuário não encontrado", 404)
        require(not system.is_system_db(db, uid), "Conta reservada do sistema não pode ser alterada.", 403)
        require(uid != c.uid, "Sua conta já possui administração.", 409)
        require(row[0] == "user", "Esta conta já é moderadora.", 409)
        require(row[1] == "active", "Somente contas ativas podem ser promovidas a moderador.", 409)
        stamp = now()
        db.execute("UPDATE users SET role='moderator',canRestore=0,revision=revision+1 WHERE id=?", (uid,))
        audit(db, c.uid, "promote_user", "user", uid, reason,
              {"previousRole": "user", "newRole": "moderator"}, stamp)
    await c.db.write(store)
    return {"id": uid, "role": "moderator"}


@endpoint("POST", "/admin/users/{number}/demote", "mod")
async def admin_demote(c, d, number):
    admin_limit(c)
    limit(c.s, ("admin-action", c.uid), 60, 60)
    uid = integer(number)
    reason = text(d.get("reason"), 2000)

    def store(db):
        row = db.execute("SELECT role FROM users WHERE id=?", (uid,)).fetchone()
        require(row, "Usuário não encontrado", 404)
        require(not system.is_system_db(db, uid), "Conta reservada do sistema não pode ser alterada.", 403)
        require(uid != c.uid, "Não é possível remover a própria administração.", 403)
        require(row[0] == "moderator", "Esta conta não é moderadora.", 409)
        stamp = now()
        db.execute("UPDATE users SET role='user',canRestore=0,revision=revision+1 WHERE id=?", (uid,))
        audit(db, c.uid, "demote_user", "user", uid, reason,
              {"previousRole": "moderator", "newRole": "user"}, stamp)
    await c.db.write(store)
    return {"id": uid, "role": "user"}


@endpoint("POST", "/admin/users/{number}/restore-permission", "mod")
async def admin_restore_permission(c, d, number):
    admin_limit(c)
    limit(c.s, ("admin-action", c.uid), 60, 60)
    require(c.can_restore, "Permissão específica de backup/restauração necessária.", 403)
    uid = integer(number)
    allowed = d.get("allowed")
    require(type(allowed) is bool, "Valor de permissão inválido.")
    reason = text(d.get("reason"), 2000)

    def store(db):
        row = db.execute("SELECT role FROM users WHERE id=?", (uid,)).fetchone()
        require(row, "Usuário não encontrado", 404)
        require(not system.is_system_db(db, uid), "Conta reservada do sistema não pode ser alterada.", 403)
        require(uid != c.uid, "Não é possível alterar a própria permissão de restauração.", 403)
        require(row[0] == "moderator", "A conta precisa ser moderadora.", 409)
        stamp = now()
        db.execute("UPDATE users SET canRestore=?,revision=revision+1 WHERE id=?",
                   (1 if allowed else 0, uid))
        audit(db, c.uid, "grant_restore" if allowed else "revoke_restore", "user", uid, reason,
              {"canRestore": bool(allowed)}, stamp)
    await c.db.write(store)
    return {"id": uid, "canRestore": allowed}


@endpoint("GET", "/admin/reports", "mod")
async def admin_reports(c, d):
    admin_limit(c)
    state = d.get("state", "open")
    require(state in ("open", "closed", "all"))
    where = "WHERE c.state='open'" if state == "open" else (
        "WHERE c.state IN ('resolved','rejected')" if state == "closed" else "")
    rows = await c.rows(f"""SELECT {CASE_COLUMNS} {where}
        ORDER BY CASE WHEN c.state='open' THEN 0 ELSE 1 END,c.id DESC LIMIT 21 OFFSET ?""",
        20 * (integer(d.get("page", 1), 1, 100000) - 1))
    for row in rows:
        row["reportType"] = report_type(row)
    return {"rows": rows[:20], "hasMore": len(rows) > 20}


@endpoint("GET", "/admin/reports/{number}", "mod")
async def admin_report(c, d, number):
    admin_limit(c)
    cid = integer(number)
    rows = await c.rows(f"SELECT {CASE_COLUMNS} WHERE c.id=?", cid)
    require(rows, "Caso não encontrado", 404)
    row = rows[0]
    row["reportType"] = report_type(row)
    row["actions"] = await c.rows("""SELECT ca.id,ca.actor,an.nick actorNick,ca.action,ca.reason,
        ca.createdAt,ca.until FROM case_actions ca JOIN principals an ON an.id=ca.actor
        WHERE ca.caseId=? ORDER BY ca.id DESC""", cid)
    row["content"] = None
    row["reportedContent"] = None
    row["context"] = None
    row["reporter"] = None
    if row.get("kind") == "report":
        analysis, context, reporter = await evidence_store.build_analysis(c, row)
        row["content"] = analysis
        row["reportedContent"] = analysis
        row["context"] = context
        row["reporter"] = reporter
        metadata = {"scope": "analysis", "case": cid,
                    "contentType": analysis["contentType"],
                    "evidenceId": analysis["evidenceId"],
                    "evidencePreserved": analysis["evidencePreserved"],
                    "context": bool(context.get("available"))}
        await c.db.write(lambda db: audit(
            db, c.uid, "view_evidence", "case", cid, "Análise de conteúdo denunciado", metadata))
    return row


@endpoint("GET", "/admin/reports/{number}/evidence", "mod")
async def admin_evidence(c, d, number):
    admin_limit(c)
    limit(c.s, ("evidence", c.uid), 30, 60)
    cid = integer(number)
    await c.one("SELECT id FROM cases WHERE id=?", cid)
    rows = await c.rows("""SELECT id,kind,reference,snapshot,createdAt,author,originalCreatedAt
        FROM report_evidence WHERE caseId=? ORDER BY id""", cid)
    require(rows, "Sem evidências privadas para este caso.", 404)
    items = []
    for row in rows:
        items.append({"id": row["id"], "kind": row["kind"], "reference": row["reference"],
                      "content": json.loads(row["snapshot"]), "createdAt": row["createdAt"],
                      "capturedAt": row["createdAt"], "authorId": row["author"],
                      "originalCreatedAt": row["originalCreatedAt"],
                      "subjectType": row["kind"], "subjectId": row["reference"]})
    await c.db.write(lambda db: audit(db, c.uid, "view_evidence", "case", cid,
                                      "Análise de denúncia", {"evidence": [row["id"] for row in rows]}))
    return {"case": cid, "evidence": items}


@endpoint("GET", "/admin/reports/{number}/context", "mod")
async def admin_context(c, d, number):
    admin_limit(c)
    limit(c.s, ("evidence", c.uid), 30, 60)
    cid = integer(number)
    rows = await c.rows(f"SELECT {CASE_COLUMNS} WHERE c.id=?", cid)
    require(rows, "Caso não encontrado", 404)
    row = rows[0]
    require(row.get("kind") == "report", "Contexto disponível apenas para denúncias.", 400)
    analysis, context, reporter = await evidence_store.build_analysis(c, row)
    await c.db.write(lambda db: audit(
        db, c.uid, "view_evidence", "case", cid, "Contexto limitado da denúncia",
        {"scope": "context", "case": cid, "contentType": analysis["contentType"],
         "evidenceId": analysis["evidenceId"]}))
    return {"case": cid, "contentType": analysis["contentType"], "author": analysis["author"],
            "publishedAt": analysis["publishedAt"], "context": context}


ACTION_MAP = {"resolve": "resolve", "reject": "reject", "hide_post": "hide", "hide": "hide",
              "restore_post": "resolve", "remove_comment": "hide", "hide_comment": "hide",
              "restore_comment": "resolve", "suspend_user": "suspend", "suspend": "suspend",
              "reactivate_user": "resolve"}


@endpoint("POST", "/admin/reports/{number}/resolve", "mod")
async def admin_resolve(c, d, number):
    admin_limit(c)
    limit(c.s, ("admin-action", c.uid), 60, 60)
    cid = integer(number)
    action = d.get("action")
    require(action in ACTION_MAP, "Ação administrativa inválida.")
    reason = text(d.get("reason"), 2000)
    days = integer(d.get("days", 7), 1, 365) if action in ("suspend_user", "suspend") else 0
    stamp = now()

    def decide(db):
        row = db.execute("""SELECT post,comment,targetUser,message,room,state,author,kind,publicKey
            FROM cases WHERE id=?""", (cid,)).fetchone()
        require(row, "Caso não encontrado", 404)
        post, comment_id, target_user, message, room, old_state, author, kind, public_key = row
        actor_user = target_user
        if actor_user is None and comment_id is not None:
            found = db.execute("SELECT author FROM comments WHERE id=?", (comment_id,)).fetchone()
            actor_user = found[0] if found else None
        if actor_user is None and post is not None:
            found = db.execute("""SELECT d.author FROM mural_posts p JOIN drawings d ON d.id=p.drawing
                WHERE p.id=?""", (post,)).fetchone()
            actor_user = found[0] if found else None
        metadata = {"case": cid}
        audit_action, audit_type, audit_id = action, "case", cid
        if action in ("hide_post", "hide"):
            require(post is not None, "Caso não possui publicação.", 400)
            db.execute("UPDATE mural_posts SET state='hidden',updatedAt=? WHERE id=?", (stamp, post))
            audit_action, audit_type, audit_id = "hide_post", "post", post
        elif action == "restore_post":
            require(post is not None, "Caso não possui publicação.", 400)
            db.execute("UPDATE mural_posts SET state='visible',updatedAt=? WHERE id=?", (stamp, post))
            audit_action, audit_type, audit_id = "restore_post", "post", post
        elif action in ("remove_comment", "hide_comment"):
            require(comment_id is not None, "Caso não possui comentário.", 400)
            db.execute("UPDATE comments SET removedAt=coalesce(removedAt,?) WHERE id=?", (stamp, comment_id))
            audit_action, audit_type, audit_id = "remove_comment", "comment", comment_id
        elif action == "restore_comment":
            require(comment_id is not None, "Caso não possui comentário.", 400)
            db.execute("UPDATE comments SET removedAt=NULL WHERE id=?", (comment_id,))
            audit_action, audit_type, audit_id = "restore_comment", "comment", comment_id
        elif action in ("suspend_user", "suspend"):
            require(actor_user is not None, "Caso não possui usuário alvo.", 400)
            target = db.execute("SELECT role FROM users WHERE id=?", (actor_user,)).fetchone()
            require(not system.is_system_db(db, actor_user), "Conta reservada do sistema não pode ser alterada.", 403)
            require(target and target[0] == "user",
                    "Não é possível aplicar sanção a uma conta administrativa.", 403)
            require(actor_user != c.uid, "Não é possível aplicar sanção a si próprio.", 403)
            until = stamp + days * 86400000
            db.execute("UPDATE users SET status='suspended',until=?,revision=revision+1 WHERE id=?",
                       (until, actor_user))
            db.execute("UPDATE user_sessions SET revokedAt=? WHERE principal=? AND revokedAt IS NULL",
                       (stamp, actor_user))
            db.execute("UPDATE account_tokens SET consumedAt=? WHERE user=? AND consumedAt IS NULL",
                       (stamp, actor_user))
            metadata.update(days=days, until=until)
            audit_action, audit_type, audit_id = "suspend_user", "user", actor_user
        elif action == "reactivate_user":
            require(actor_user is not None, "Caso não possui usuário alvo.", 400)
            target = db.execute("SELECT role FROM users WHERE id=?", (actor_user,)).fetchone()
            require(target and target[0] == "user", "Não é possível alterar uma conta administrativa.", 403)
            db.execute("""UPDATE users SET status='active',until=NULL,verifiedAt=coalesce(verifiedAt,?),
                revision=revision+1 WHERE id=?""", (stamp, actor_user))
            audit_action, audit_type, audit_id = "reactivate_user", "user", actor_user
        elif action in ("resolve", "reject"):
            audit_action = "resolve_case" if action == "resolve" else "reject_case"
        if old_state in ("open", "assigned"):
            new_state = "rejected" if action == "reject" else "resolved"
            db.execute("UPDATE cases SET state=?,assignee=?,closedAt=? WHERE id=?",
                       (new_state, c.uid, stamp, cid))
            db.execute("""INSERT INTO case_actions(caseId,actor,action,reason,createdAt)
                VALUES(?,?,?,?,?)""", (cid, c.uid, ACTION_MAP[action], reason, stamp))
        audit(db, c.uid, audit_action, audit_type, audit_id, reason, metadata, stamp)
        notification = None
        if kind == "report" and author:
            body = system.format_decision(public_key, audit_action, reason,
                                          days=days if action in ("suspend_user", "suspend") else None)
            notification = system.send_system_message(db, author, body, stamp)
        return actor_user, audit_action, notification
    target_user, performed, notification = await c.db.write(decide)
    if performed == "suspend_user" and target_user:
        await c.s.revoke_connections(target_user)
    if notification:
        await c.s.notify_social(notification["recipient"], "message", message=notification)
    return {"case": cid, "action": performed, "targetUser": target_user}


@endpoint("GET", "/admin/audit", "mod")
async def admin_audit_log(c, d):
    admin_limit(c)
    rows = await c.rows("""SELECT a.id,a.admin adminId,an.nick adminNick,a.action,a.targetType,
        a.targetId,a.reason,a.metadata,a.createdAt,
        (SELECT p.nick FROM principals p WHERE p.id=a.targetId AND a.targetType='user') targetNick
        FROM admin_audit a JOIN principals an ON an.id=a.admin
        ORDER BY a.createdAt DESC,a.id DESC LIMIT 21 OFFSET ?""",
        20 * (integer(d.get("page", 1), 1, 100000) - 1))
    for row in rows:
        try:
            row["metadata"] = json.loads(row["metadata"])
        except (ValueError, TypeError):
            row["metadata"] = {}
    return {"rows": rows[:20], "hasMore": len(rows) > 20}
