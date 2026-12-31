from aiohttp import web

from . import VERSION
from .config import STATIC
from .services import SERVICES
from .static_cache import versioned_page
from .util import now, limit, Invalid, client_ip

routes = web.RouteTableDef()


@routes.get("/")
async def home_page(request):
    service = request.app[SERVICES]
    if not await service.has_admin():
        return versioned_page(request, "setup.html")
    return versioned_page(request, "index.html")


@routes.get("/sala/{code}")
@routes.get("/jogar/{code}")
@routes.get("/perfil/{login}")
@routes.get("/meus-desenhos/")
@routes.get("/lixeira/")
@routes.get("/praticar/")
@routes.get("/mural-jogo/")
@routes.get("/rank/dia/")
@routes.get("/moderacao/")
@routes.get("/amigos/")
@routes.get("/mensagens/")
@routes.get("/configuracoes/")
@routes.get("/conquistas/")
@routes.get("/temporadas/")
@routes.get("/replays/")
@routes.get("/assistir/{code}")
@routes.get("/sobre/")
@routes.get("/cadastro/")
@routes.get("/contato/")
@routes.get("/destaques/")
async def index(request):
    service = request.app[SERVICES]
    if not await service.has_admin():
        raise web.HTTPFound("/")
    return versioned_page(request, "index.html")


@routes.get("/admin/")
async def admin_page(request):
    service = request.app[SERVICES]
    if not await service.has_admin():
        raise web.HTTPFound("/")
    current = await service.sessions.lookup(request.cookies.get("sid"), touch=False)
    allowed = False
    if current:
        rows = await service.db.query("""SELECT 1 FROM users WHERE id=? AND role='moderator'
            AND status='active'""", (current.principal,))
        allowed = bool(rows)
    if not allowed:
        return web.Response(status=403, content_type="text/html", text="""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Acesso negado - Re:Art</title><link rel="stylesheet" href="/static/css/portal.css">
<link rel="stylesheet" href="/static/css/blocks.css"></head><body class="internal">
<header><div class="blue"><div class="wrap"><span></span><nav aria-label="Principal"><a href="/">Home</a></nav></div></div></header>
<main class="wrap"><article><section><div class="bar"><h1>Acesso negado</h1></div>
<div class="content"><p>Esta área exige uma conta administrativa ativa.</p><p><a href="/">Voltar ao portal</a></p></div></section></article><aside></aside></main>
<footer><div class="wrap bottom"><span>Esse é um projeto independente e não tem ligação com o Gartic da onrizon.</span></div></footer></body></html>""")
    return versioned_page(request, "index.html")


@routes.get("/replay/{token}")
async def replay_page(request):
    return versioned_page(request, "replay.html")


@routes.get("/termos/")
async def terms_page(request):
    return versioned_page(request, "terms.html")


@routes.get("/privacidade/")
async def privacy_page(request):
    return versioned_page(request, "privacy.html")


@routes.get("/diagnostico/")
async def diagnostic_page(request):
    return versioned_page(request, "diagnostic.html")


@routes.get("/health")
async def health(request):
    await request.app[SERVICES].db.query("SELECT 1 FROM schema_migrations")
    return web.json_response({"status": "ok", "version": VERSION})


@routes.get("/api/v1/diagnostics")
async def diagnostics(request):
    db = request.app[SERVICES].db
    rows = await db.query("""SELECT max(version), (SELECT journal_mode FROM pragma_journal_mode),
        (SELECT foreign_keys FROM pragma_foreign_keys) FROM schema_migrations""")
    version, journal, fk = rows[0]
    return web.json_response({"schema": version, "journal": journal, "foreignKeys": bool(fk)})


@routes.get("/api/v1/session")
async def session(request):
    service = request.app[SERVICES]
    secret = request.cookies.get("sid")
    csrf = request.cookies.get("csrf", "")
    current = await service.sessions.lookup(secret, csrf)
    if not current:
        try:
            limit(service, ("sessions", client_ip(request, service.settings)), 60, 60)
        except Invalid:
            raise web.HTTPTooManyRequests()
        current = await service.sessions.create()
    return session_response(service, current)


def session_response(service, current, extra=None):
    response = web.json_response({"csrf": current.csrf, "expiresAt": current.expires,
                                  "email": service.settings.email_enabled, **(extra or {})})
    for name, value in (("sid", current.secret), ("csrf", current.csrf)):
        response.set_cookie(name, value, httponly=name == "sid", secure=service.settings.production,
                            samesite="Lax", path="/", max_age=max(1, (current.expires-now())//1000))
    return response


@routes.delete("/api/v1/session")
async def logout(request):
    service = request.app[SERVICES]
    current = await service.sessions.lookup(request.cookies.get("sid"), request.headers.get("X-CSRF", ""))
    if not current:
        raise web.HTTPForbidden()
    await service.sessions.revoke(current)
    await service.disconnect(current.id)
    response = web.Response(status=204)
    for name in ("sid", "csrf"):
        response.del_cookie(name, path="/")
    return response
