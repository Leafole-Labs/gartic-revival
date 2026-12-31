import json
import re
import sqlite3
from functools import wraps

from aiohttp import web

from .services import SERVICES
from .util import limit, Invalid, client_ip, require

routes = web.RouteTableDef()


def text(value, maximum=60, minimum=1):
    require(isinstance(value, str) and minimum <= len(value.strip()) <= maximum
            and not re.search(r'[\x00-\x08\x0b-\x1f\ud800-\udfff]', value))
    return value.strip()


def integer(value, low=1, high=2**63-1):
    if isinstance(value, str) and re.fullmatch('[0-9]{1,19}', value):
        value = int(value)
    require(type(value) is int and low <= value <= high)
    return value


def nick(value):
    require(isinstance(value, str) and re.fullmatch('[A-Za-z0-9_]{3,18}', value), "Nick inválido")
    return value


class Context:
    async def rows(self, sql, *args):
        return [dict(row) for row in await self.db.records(sql, args)]

    async def one(self, sql, *args):
        rows = await self.rows(sql, *args)
        require(rows, "Registro indisponível", 404)
        return rows[0]

    async def execute(self, sql, *args):
        return await self.db.write(lambda db: db.execute(sql, args).rowcount)


def endpoint(method, path, access=None):
    def decorate(fn):
        @wraps(fn)
        async def run(request):
            c = Context()
            c.s = request.app[SERVICES]
            c.db = c.s.db
            c.ip = client_ip(request, c.s.settings)
            c.request = request
            try:
                limit(c.s, ("http", c.ip), 600, 60)
                if path not in ("/setup", "/availability"):
                    await c.s.require_setup()
                csrf = request.headers.get("X-CSRF", "") if method != "GET" else None
                c.session = await c.s.sessions.lookup(request.cookies.get("sid"), csrf,
                                                       touch=method!="GET")
                require(c.session, "Sessão expirada. Recarregue a página.", 401)
                c.uid = c.session.principal
                c.me = await c.one("""SELECT p.id,p.nick,p.kind,u.role,u.status FROM principals p
                    LEFT JOIN users u ON p.id=u.id WHERE p.id=?""", c.uid)
                c.user = c.me['status'] == 'active'
                c.mod = c.user and c.me['role'] == 'moderator'
                if access:
                    require(c.mod if access == "mod" else c.user, "Acesso restrito", 403)
                if method == "GET":
                    data = dict(request.query)
                elif path == "/me/avatar":
                    data = await request.read()
                else:
                    require(request.content_type == "application/json")
                    raw = await request.read()
                    maximum = {"/drawings": 540000, "/users": 2810000}.get(path, 65536)
                    require(len(raw) <= maximum, "Corpo excessivo", 413)
                    data = json.loads(raw)
                    require(isinstance(data, dict))
                result = await fn(c, data, **request.match_info)
                return result if isinstance(result, web.StreamResponse) else web.json_response(result or {})
            except Invalid as exc:
                return web.json_response({"error": str(exc)}, status=exc.status)
            except (ValueError, RecursionError):
                return web.json_response({"error": "Formato inválido"}, status=400)
            except sqlite3.IntegrityError:
                return web.json_response({"error": "Registro duplicado ou inválido"}, status=409)

        routes.route(method, "/api/v1" + path)(run)
        return fn
    return decorate
