import asyncio
import secrets
import sqlite3
from contextlib import suppress
from urllib.parse import urlsplit

from aiohttp import web

from .config import STATIC, Settings
from .routes import routes
from .services import SERVICES, Services
from .util import log, origin_matches, request_origin, wildcard_host
from .websocket import socket
from . import accounts, rooms, community, social, admin, palette, achievements, seasons, backups, replays, exports
from .exports import ExportManager
from .api import routes as api_routes
from . import static_cache
from .engine import timers

REQUEST_ID = web.RequestKey("rid", str)


@web.middleware
async def errors(request, handler):
    rid = secrets.token_hex(8)
    request[REQUEST_ID] = rid
    origin = request.headers.get("Origin")
    service = request.app[SERVICES]
    settings = service.settings
    try:
        if service.maintaining and request.path not in ("/api/v1/admin/restore", "/health"):
            raise web.HTTPServiceUnavailable()
        origin_url = urlsplit(settings.origin)
        if not wildcard_host(settings):
            if request.host.split(":")[0].lower() != origin_url.hostname:
                raise web.HTTPForbidden()
            if settings.production and request.host.lower() != origin_url.netloc.lower():
                raise web.HTTPForbidden()
        if (origin is not None or request.method not in ("GET", "HEAD")) and not origin_matches(request, origin, settings):
            raise web.HTTPForbidden()
        if request.headers.get("Sec-Fetch-Site") == "cross-site" and request.path.startswith(("/api/","/ws/")):
            raise web.HTTPForbidden()
        return await handler(request)
    except web.HTTPRedirection:
        raise
    except web.HTTPException as exc:
        status = exc.status
        headers = {"Allow": exc.headers["Allow"]} if "Allow" in exc.headers else {}
    except Exception as exc:
        status = 503 if isinstance(exc, sqlite3.Error) else 500
        headers = {}
        log("error", requestId=rid, kind=type(exc).__name__)
    return web.json_response({"error": f"http_{status}", "requestId": rid},
                             status=status, headers=headers)


async def prepare(request, response):
    rid = request.get(REQUEST_ID, "")
    settings = request.app[SERVICES].settings
    connect = ["'self'", request_origin(request, settings).replace("http", "ws", 1),
               "https://cloudflareinsights.com"]
    if wildcard_host(settings):
        connect.append(f"wss://{request.host}")
        connect.append(f"ws://{request.host}")
    if "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-store"
    response.headers.update({
        "X-Request-ID": rid,
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": "default-src 'self'; script-src 'self' https://static.cloudflareinsights.com; "
        "connect-src " + " ".join(dict.fromkeys(connect)) +
        "; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
    })
    log("http", requestId=rid, status=response.status, method=request.method)


async def maintenance(service):
    while True:
        await asyncio.sleep(86400)
        try:
            await service.cleanup()
        except (sqlite3.Error,OSError) as exc:
            log("maintenance_failed", kind=type(exc).__name__)


async def lifecycle(app):
    service = app[SERVICES]
    async with service.db:
        await service.cleanup()
        for job, runner in (("seasons", seasons.ensure_seasons), ("achievements", achievements.backfill)):
            try:
                await runner(service)
            except Exception as exc:
                log("startup_jobs_failed", job=job, kind=type(exc).__name__)
        service.exports = ExportManager(service)
        await service.exports.start()
        task = asyncio.create_task(maintenance(service))
        ticker = asyncio.create_task(timers(service))
        log("started", origin=service.settings.origin)
        try:
            yield
        finally:
            task.cancel()
            ticker.cancel()
            with suppress(asyncio.CancelledError):
                await ticker
            with suppress(asyncio.CancelledError):
                await task
            await service.exports.stop()
    log("stopped")


async def shutdown(app):
    service = app[SERVICES]
    await asyncio.gather(*(service.disconnect(sid, 1001) for sid in list(service.clients)))


def create_app(settings=None):
    app = web.Application(middlewares=[errors], client_max_size=2810001)
    app[SERVICES] = Services(settings or Settings.load())
    app.cleanup_ctx.append(lifecycle)
    app.on_shutdown.append(shutdown)
    app.on_response_prepare.append(prepare)
    app.add_routes(routes)
    app.add_routes(api_routes)
    app.router.add_get("/ws/v1", socket)
    app[static_cache.ASSETS] = static_cache.load_assets(STATIC)

    async def resource(request):
        return await static_cache.asset_response(request)

    app.router.add_get("/static/{filename:.*}", resource)
    return app
