from aiohttp import web

from . import VERSION, pages
from .config import STATIC
from .services import SERVICES
from .static_cache import versioned_page
from .util import now, limit, Invalid, client_ip

routes = web.RouteTableDef()


@routes.get("/")
async def home_page(request):
    service = request.app[SERVICES]
    if not await service.has_admin():
        return versioned_page(request, "setup.html", head_extra=(
            '<meta name="description" content="Configuração inicial do Re:Art.">\n'
            '  <meta name="robots" content="noindex, nofollow">'), cache="no-store")
    return await pages.render_home(request)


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
    path = request.path
    if path.startswith("/perfil/"):
        return await pages.render_profile(request, request.match_info.get("login", ""))
    if path == "/sobre/":
        return await pages.render_about(request)
    if path == "/destaques/":
        return await pages.render_gallery(request, False)
    if path == "/mural-jogo/":
        return await pages.render_gallery(request, True)
    if path == "/rank/dia/":
        return await pages.render_ranking_page(request)
    if path == "/conquistas/":
        return await pages.render_achievements_page(request)
    if path == "/temporadas/":
        return await pages.render_seasons_page(request)
    if path == "/praticar/":
        return await pages.render_generic_page(
            request, "Praticar",
            "Praticar desenho livre no Re:Art: use o editor com camadas, formas e paleta personalizada quando JavaScript estiver disponível.",
            '<div class="intro"><p>O editor de desenho interativo usa Canvas e JavaScript. '
            'Ative o JavaScript para desenhar, salvar em Meus Desenhos ou exportar imagens.</p>'
            '<p><a href="/">Voltar ao portal</a> · <a href="/sobre/">Sobre o Re:Art</a></p></div>')
    if path == "/cadastro/":
        return await pages.render_generic_page(
            request, "Cadastro",
            "Crie uma conta no Re:Art para jogar, publicar desenhos, conversar com amigos e acompanhar conquistas.",
            '<div class="intro"><p>O cadastro no Re:Art é gratuito e fica ativo imediatamente. '
            'O formulário interativo requer JavaScript; com a conta ativa é possível entrar, jogar, publicar desenhos, '
            'adicionar amigos e conversar por mensagens privadas.</p>'
            '<p><a href="/">Voltar ao portal</a> · <a href="/termos/">Termos de Serviço</a> · '
            '<a href="/privacidade/">Política de Privacidade</a></p></div>', path="/cadastro/")
    if path == "/contato/":
        return await pages.render_generic_page(
            request, "Contato",
            "Fale com a administração local do Re:Art para dúvidas, sugestões ou pedidos de privacidade.",
            '<div class="intro"><p>Fale com a administração local do Re:Art. O envio de mensagens pelo formulário '
            'requer JavaScript; para assuntos de privacidade, denúncias ou suporte, use o formulário em /contato/ '
            'quando a página interativa estiver disponível.</p>'
            '<p><a href="/">Voltar ao portal</a> · <a href="/sobre/">Sobre o Re:Art</a></p></div>',
            path="/contato/")
    if path == "/meus-desenhos/":
        return await pages.render_private_placeholder(request, "Meus desenhos")
    if path == "/lixeira/":
        return await pages.render_private_placeholder(request, "Lixeira")
    if path == "/amigos/":
        return await pages.render_private_placeholder(request, "Amigos")
    if path == "/mensagens/":
        return await pages.render_private_placeholder(request, "Mensagens")
    if path == "/configuracoes/":
        return await pages.render_private_placeholder(request, "Privacidade e segurança")
    if path == "/replays/":
        return await pages.render_private_placeholder(request, "Meus replays")
    if path == "/moderacao/":
        return await pages.render_private_placeholder(request, "Moderação")
    if path.startswith("/sala/") or path.startswith("/jogar/"):
        return await pages.render_generic_page(
            request, "Jogar",
            "Entre em uma sala do Re:Art para desenhar e adivinhar com outros jogadores.",
            '<div class="intro"><p>Para entrar na sala, abra o link no navegador com JavaScript ativado ou '
            'escolha uma sala pública na página inicial.</p><p><a href="/">Ver salas</a></p></div>')
    if path.startswith("/assistir/"):
        return await pages.render_generic_page(
            request, "Assistir partida",
            "Assista a uma partida pública do Re:Art em andamento.",
            '<div class="intro"><p>O modo espectador usa o quadro em tempo real e requer JavaScript.</p>'
            '<p><a href="/">Voltar ao portal</a></p></div>')
    return await pages.render_generic_page(
        request, "Re:Art", "Portal de desenho e adivinhação do Re:Art.",
        '<div class="intro"><p><a href="/">Voltar ao portal</a></p></div>')


@routes.get(r"/mural/{number:[0-9]+}")
async def public_post_page(request):
    service = request.app[SERVICES]
    if not await service.has_admin():
        raise web.HTTPFound("/")
    return await pages.render_post(request, request.match_info["number"])


@routes.get(r"/desenho/{number:[0-9]+}.png")
async def public_drawing_image(request):
    service = request.app[SERVICES]
    number = int(request.match_info["number"])
    result = await pages.public_drawing_image(service, number)
    return pages.binary_response(request, result, filename=f"desenho-{number}.png")


@routes.get(r"/avatar/{login:[A-Za-z0-9_]+}.png")
async def public_avatar_image(request):
    service = request.app[SERVICES]
    login = request.match_info["login"]
    if not 3 <= len(login) <= 18:
        raise web.HTTPNotFound()
    result = await pages.public_avatar_image(service, login)
    return pages.binary_response(request, result, filename=f"avatar-{login}.png")


@routes.get(r"/replay/{token:[A-Za-z0-9_-]+}/imagem.png")
async def public_replay_image(request):
    service = request.app[SERVICES]
    result = await pages.public_replay_image(service, request.match_info["token"])
    return pages.binary_response(request, result, filename="replay.png")


@routes.get("/robots.txt")
async def robots_txt(request):
    return await pages.robots_response(request)


@routes.get("/sitemap.xml")
async def sitemap_xml(request):
    return await pages.sitemap_response(request)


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
    return await pages.render_private_placeholder(
        request, "Painel administrativo", "Entre com uma conta de moderação ativa para usar o painel.")


@routes.get("/replay/{token}")
async def replay_page(request):
    service = request.app[SERVICES]
    if not await service.has_admin():
        raise web.HTTPFound("/")
    return await pages.render_replay(request, request.match_info["token"])


@routes.get("/termos/")
async def terms_page(request):
    return await pages.render_legal(
        request, "terms.html", "Termos de Serviço — Re:Art",
        "Termos de Serviço do Re:Art: natureza independente do portal, contas, conteúdo, condutas, moderação e contato.")


@routes.get("/privacidade/")
async def privacy_page(request):
    return await pages.render_legal(
        request, "privacy.html", "Política de Privacidade — Re:Art",
        "Política de Privacidade do Re:Art: dados de cadastro, desenhos, publicações, mensagens, segurança, retenção e direitos.")


@routes.get("/diagnostico/")
async def diagnostic_page(request):
    return versioned_page(
        request, "diagnostic.html",
        head_extra=('<meta name="description" content="Diagnóstico local do Re:Art: HTTP, SQLite e WebSocket.">\n'
                    '  <meta name="robots" content="noindex, nofollow">'),
        cache="no-store")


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
