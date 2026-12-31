import argparse
import logging
import os
import sqlite3
import asyncio
from pathlib import Path

from aiohttp import web

from .app import create_app
from .config import Settings
from .database import Database, backup_file, restore


async def promote(settings, nick):
    async with Database(settings.db) as db:
        changed = await db.write(lambda conn: conn.execute("""
            UPDATE users SET role='moderator',canRestore=1 WHERE status='active'
            AND id=(SELECT id FROM principals WHERE nickKey=?)
        """, (nick.lower(),)).rowcount)
        if not changed:
            raise SystemExit("Conta ativa não encontrada")
        print("Administração local configurada.")


def main():
    if os.name == "posix":
        os.umask(0o077)
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("backup")
    commands.add_parser("moderator").add_argument("nick")
    recovery = commands.add_parser("restore")
    recovery.add_argument("source", type=Path)
    recovery.add_argument("target", type=Path)
    args = parser.parse_args()
    try:
        settings = Settings.load()
    except ValueError as exc:
        raise SystemExit(f"Configuração inválida: {exc}") from exc
    if args.command == "moderator":
        asyncio.run(promote(settings, args.nick))
    elif args.command == "backup":
        try:
            print(backup_file(settings.db))
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise SystemExit(f"Backup recusado: {exc}") from exc
    elif args.command == "restore":
        try:
            Settings(args.target)
            print(restore(args.source, args.target))
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise SystemExit(f"Restauração recusada: {exc}") from exc
    else:
        logging.basicConfig(level=logging.INFO, format="%(message)s")
        web.run_app(create_app(settings), host=settings.host, port=settings.port,
                    access_log=None, print=None)


if __name__ == "__main__":
    main()
