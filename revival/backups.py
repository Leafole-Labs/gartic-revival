"""Backups administrativos, download autorizado e restauração com barreiras de segurança."""
import asyncio
import hashlib
import re
from contextlib import closing, suppress
from datetime import datetime, timezone
from pathlib import Path

from aiohttp import web

from .admin import audit
from .api import endpoint, integer, limit, require, text
from .database import connect
from .migrate import MIGRATIONS
from .util import Invalid, log, now

NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,180}\.sqlite3$')
RESTORE_CONFIRM = "RESTAURAR"


def backups_dir(c):
    return c.s.settings.db.parent / "backups"


def expected_migrations():
    scripts = sorted(MIGRATIONS.glob("[0-9][0-9][0-9].sql"))
    history = []
    for version, path in enumerate(scripts, 1):
        sql = path.read_text(encoding="utf8")
        catalog = path.with_suffix(".txt").read_text(encoding="utf8") if version == 1 else ""
        checksum = hashlib.sha256((sql + chr(0) + catalog).encode()).digest()
        history.append((version, checksum))
    return history


def resolve_backup(c, name):
    require(isinstance(name, str) and NAME_RE.fullmatch(name) and ".." not in name,
            "Backup inválido.")
    base = backups_dir(c).resolve()
    path = (base / name).resolve()
    require(path.parent == base and path.is_file(), "Backup não encontrado", 404)
    return path


def require_restore(c):
    require(c.mod and bool(c.me.get("canRestore")),
            "Permissão específica de backup/restauração necessária.", 403)


def inspect_backup(path, admin_id=None):
    try:
        with closing(connect(Path(path).resolve(), True)) as db:
            integrity = db.execute("PRAGMA integrity_check").fetchall()
            require(integrity == [("ok",)], "Backup corrompido (integridade).", 400)
            require(not db.execute("PRAGMA foreign_key_check").fetchone(),
                    "Backup com referências inválidas.", 400)
            history = db.execute("SELECT version,checksum FROM schema_migrations ORDER BY version").fetchall()
            require(history == expected_migrations(),
                    "Backup com schema ou migrações incompatíveis.", 400)
            if admin_id is not None:
                require(db.execute("""SELECT 1 FROM users u JOIN principals p ON p.id=u.id
                    WHERE u.id=? AND u.role='moderator' AND u.status='active' AND u.canRestore=1""",
                    (admin_id,)).fetchone(),
                    "O backup não contém o administrador atual com permissão de restauração.", 409)
            schema = history[-1][0] if history else None
            return {"schema": schema, "integrity": "ok"}
    except Invalid:
        raise
    except Exception as exc:
        raise Invalid("Backup inválido ou corrompido.", 400) from exc


def metadata(path):
    stat = path.stat()
    result = {"name": path.name, "size": stat.st_size,
              "createdAt": int(stat.st_mtime * 1000), "integrity": "inválido", "schema": None}
    try:
        result.update(inspect_backup(path))
    except Invalid as exc:
        result["integrity"] = f"inválido: {exc}"
    return result


@endpoint("GET", "/admin/backups", "mod")
async def list_backups(c, d):
    require_restore(c)
    limit(c.s, ("backup-admin", c.uid), 60, 60)
    folder = backups_dir(c)
    rows = []
    if folder.is_dir():
        base = folder.resolve()
        for path in base.iterdir():
            if not path.is_file() or not NAME_RE.fullmatch(path.name):
                continue
            resolved = path.resolve()
            if resolved.parent != base:
                continue
            rows.append(metadata(resolved))
    rows.sort(key=lambda row: (-row["createdAt"], row["name"]))
    return {"rows": rows[:100]}


@endpoint("POST", "/admin/backups", "mod")
async def create_backup(c, d):
    require_restore(c)
    limit(c.s, ("backup-create", c.uid), 10, 60)
    reason = text(d.get("reason", "Backup manual"), 2000)
    async with c.s.restore_lock:
        path = await c.s.db.backup()
        row = metadata(path)
        await c.db.write(lambda db: audit(
            db, c.uid, "backup_create", "backup", None, reason, {"name": path.name}, now()))
    return row


@endpoint("GET", "/admin/backups/{name}", "mod")
async def download_backup(c, d, name):
    require_restore(c)
    limit(c.s, ("backup-download", c.uid), 30, 60)
    path = resolve_backup(c, name)
    await c.db.write(lambda db: audit(
        db, c.uid, "backup_download", "backup", None, "Download de backup",
        {"name": path.name}, now()))
    return web.FileResponse(path, headers={
        "Content-Disposition": f'attachment; filename="{path.name}"',
        "Content-Type": "application/octet-stream", "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff"})


@endpoint("DELETE", "/admin/backups/{name}", "mod")
async def delete_backup(c, d, name):
    require_restore(c)
    limit(c.s, ("backup-delete", c.uid), 20, 60)
    reason = text(d.get("reason", "Remoção de backup"), 2000)
    async with c.s.restore_lock:
        path = resolve_backup(c, name)
        path.unlink()
        await c.db.write(lambda db: audit(
            db, c.uid, "backup_delete", "backup", None, reason, {"name": path.name}, now()))
    return {"deleted": True, "name": name}


@endpoint("POST", "/admin/restore", "mod")
async def restore_backup(c, d):
    require_restore(c)
    limit(c.s, ("restore", c.uid), 6, 300)
    name = d.get("backup")
    require(d.get("confirm") == RESTORE_CONFIRM, "Digite exatamente RESTAURAR para confirmar.", 400)
    reason = text(d.get("reason"), 2000)
    path = resolve_backup(c, name)
    inspect_backup(path, admin_id=c.uid)
    async with c.s.restore_lock:
        require(not c.s.maintaining, "Restauração já em andamento.", 409)
        c.s.maintaining = True
        safety = None
        try:
            safety = await c.s.db.backup()
            sockets = [ws for group in list(c.s.clients.values()) for ws in list(group)]
            if sockets:
                await asyncio.gather(*(ws.close(code=1001) for ws in sockets), return_exceptions=True)
            c.s.games.clear()
            c.s.limits.clear()
            await asyncio.sleep(0.05)
            await c.s.db.write(lambda db: None)
            await c.s.db.restore_from(path)
            await c.s.db.write(lambda db: audit(
                db, c.uid, "restore_backup", "backup", None, reason,
                {"backup": path.name, "safety": safety.name}, now()))
            log("backup_restored", admin=c.uid, backup=path.name, safety=safety.name)
            return {"restored": True, "backup": path.name, "safety": safety.name}
        except Exception as exc:
            log("restore_failed", admin=c.uid, backup=path.name, kind=type(exc).__name__)
            if safety is not None:
                try:
                    await c.s.db.restore_from(safety)
                except Exception as rollback_exc:
                    log("restore_rollback_failed", kind=type(rollback_exc).__name__)
                    raise Invalid("Falha na restauração e no rollback. Use o backup de segurança manualmente.", 500) from exc
            raise Invalid("Falha ao restaurar o backup. O estado anterior foi preservado.", 500) from exc
        finally:
            c.s.games.clear()
            c.s.limits.clear()
            c.s.maintaining = False
