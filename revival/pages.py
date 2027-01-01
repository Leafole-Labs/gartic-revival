"""Renderização inicial no servidor para páginas públicas e compatibilidade com arquivadores.

O JavaScript continua responsável pelas interações, mas cada página pública recebe
HTML semântico, metadados, conteúdo real e recursos HTTP estáveis (imagens públicas,
avatares e quadros finais de replays). Nenhum dado privado é consultado aqui.
"""
import asyncio
import hashlib
import html
import json
import re
from collections import OrderedDict
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import quote

from aiohttp import web

from . import system
from .config import STATIC
from .export_render import render_png
from .migrate import key
from .services import SERVICES
from .static_cache import versioned_assets, versioned_page
from .util import now

PUBLIC_CACHE = "public, max-age=0, must-revalidate"
IMAGE_CACHE = "public, max-age=300, must-revalidate"
REPLAY_TOKEN = re.compile(r"^[A-Za-z0-9_-]{24,64}$")
_IMAGE_CACHE = OrderedDict()
_MAX_IMAGE_CACHE = 128


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def origin_of(request):
    return request.app[SERVICES].settings.origin.rstrip("/")


def absolute_url(request, path):
    if path.startswith(("http://", "https://")):
        return path
    if not path.startswith("/"):
        path = "/" + path
    return origin_of(request) + path


def fmt_date(stamp):
    if not stamp:
        return ""
    return datetime.fromtimestamp(stamp / 1000, timezone.utc).strftime("%d/%m/%Y %H:%M UTC")


def fmt_day(stamp):
    if not stamp:
        return ""
    return datetime.fromtimestamp(stamp / 1000, timezone.utc).strftime("%d/%m/%Y")


def meta_tags(request, title, description, canonical_path=None, *, og_type="website", og_image=None,
              og_title=None, noindex=False, include_title=True):
    canonical = absolute_url(request, canonical_path or request.path)
    image = absolute_url(request, og_image) if og_image else None
    tags = [
        f'<title>{esc(title)}</title>' if include_title else "",
        f'<meta name="description" content="{esc(description)}">',
        f'<link rel="canonical" href="{esc(canonical)}">',
        f'<meta property="og:site_name" content="Re:Art">',
        f'<meta property="og:locale" content="pt_BR">',
        f'<meta property="og:type" content="{esc(og_type)}">',
        f'<meta property="og:title" content="{esc(og_title or title)}">',
        f'<meta property="og:description" content="{esc(description)}">',
        f'<meta property="og:url" content="{esc(canonical)}">',
    ]
    if image:
        tags.append(f'<meta property="og:image" content="{esc(image)}">')
    tags.append('<meta name="robots" content="' + ("noindex, nofollow" if noindex else "index, follow") + '">')
    return "\n  ".join(tag for tag in tags if tag)


def _later(text):
    return f'<button type="button" data-later="{esc(text)}">{esc(text)}</button>'


def _login_form():
    return f'''
  <form class="login" data-feature="Login" autocomplete="off">
    <input aria-label="Login" placeholder="Login" required pattern="[A-Za-z0-9_]{{3,18}}" title="Use 3 a 18 letras, números ou sublinhados">
    <input aria-label="Senha" type="password" autocomplete="current-password" placeholder="Senha" required maxlength="128">
    {_later('Esqueci minha senha')}
    <div><button class="orange">Login</button><a class="gray" href="/cadastro/">Cadastrar</a></div>
  </form>'''


def _search_form(art=False):
    placeholder = "Buscar no Re:Art..." if art else "Buscar..."
    return f'''
  <form class="search">
    <input type="search" placeholder="{esc(placeholder)}" aria-label="Buscar no portal" maxlength="60" required>
    <button>OK</button>
    <label><input type="radio" name="type" value="nick" {"checked" if not art else ""}> Nick</label>
    <label><input type="radio" name="type" value="art" {"checked" if art else ""}> Desenho</label>
  </form>'''


def _menu(name, items):
    return f'<details><summary>{name}</summary><div class="popup">{items}</div></details>'


def _header(home):
    logo_file = "logoHome2x.png" if home else "logoGtc10.png"
    logo_w, logo_h = (228, 82) if home else (151, 58)
    logo = (f'<a class="logo" href="/"><img src="/static/img/{logo_file}" width="{logo_w}" '
            f'height="{logo_h}" alt="Re:Art"></a>')
    jogo = "".join(_later(x) for x in ("Aprenda", "Regras", "Criar Sala", "Rank do Dia (Pontos)"))
    jogo += '<a href="/temporadas/">Temporadas</a>'
    desenhos = (_later("Criar Novo") + '<a href="/meus-desenhos/">Meus desenhos</a>'
                '<a href="/lixeira/">Lixeira</a><a href="/replays/">Meus replays</a>'
                '<a href="/mural-jogo/">Mural do Jogo</a><a href="/destaques/">Destaques do Dia</a>')
    ajude = "".join(_later(x) for x in ("Sugerir Palavras", "Reclamar Palavras", "Denunciar"))
    return f'''
    {f'<div class="mast"><div class="wrap">{logo}</div></div>' if home else ''}
    <div class="blue"><div class="wrap">
      {"" if home else logo}
      <nav aria-label="Principal">
        {'<a href="/">Home</a>' if home else ''}
        <a href="/cadastro/">Cadastro</a>
        {_menu("Jogo", jogo)}
        {_menu("Desenhos", desenhos)}
        <a href="/amigos/">Amigos <span id="friendBadge" class="nav-badge" hidden></span></a>
        <a href="/mensagens/">Mensagens <span id="msgBadge" class="nav-badge" hidden></span></a>
        <a href="/contato/">Contato</a>
        {_menu("Ajude", ajude)}
        <a href="/sobre/">Sobre</a>
      </nav>
      <div class="tools">
        {_menu('<span aria-label="Busca" role="img">⚲</span>', _search_form())}
        {"" if home else _menu("Login", _login_form())}
        <a href="https://github.com/Leafole-Labs/gartic-revival" target="_blank" rel="noopener">GitHub do Projeto</a>
      </div>
    </div></div>'''


def _footer():
    return f'''
    <div class="wrap bottom"><span>Esse é um projeto independente e não tem ligação com o Gartic da onrizon.</span>
      <a href="/contato/">Contato</a>{_later('Regras')}<button data-privacy>Privacidade</button>
      <a href="/privacidade/">Política de Privacidade</a><a href="/termos/">Termos de Serviço</a>
      <a href="/diagnostico/">Diagnóstico</a>
      <div id="connectionStatus" class="conn-status" role="status" aria-live="polite" hidden></div>
    </div>'''


def _block(name, body, extra=""):
    return (f'<section><div class="bar"><h1>{name}</h1>{extra}</div>'
            f'<div class="content">{body}</div></section>')


def _profile_link(nick):
    return f'<a href="/perfil/{quote(str(nick), safe="")}">{esc(nick)}</a>'


def _rooms_html(rooms):
    if not rooms:
        return '<p>Nenhuma sala pública disponível no momento.</p>'
    out = []
    for room in rooms:
        lock = "🔒 " if room["protected"] else ""
        out.append(
            f'<button type="button" data-room="{esc(room["publicKey"])}" aria-pressed="false" '
            f'title="{esc(room["name"])} — Espera"><b>{lock}{esc(room["name"])}</b>'
            f'<span>{int(room["occupied"])}/{int(room["capacity"])}</span></button>'
        )
    return "".join(out)


def _play_form(home, rooms):
    total = sum(int(room["occupied"]) for room in rooms)
    digits = f"{total:05d}"
    counter = "".join(f"<b>{d}</b>" for d in digits) + " Jogando agora"
    filter_input = ('<input id="filter" placeholder="Buscar Sala..." aria-label="Buscar Sala">'
                    if home else "")
    standard_label = "Salas Padrão" if home else "Padrão"
    created_label = "Salas Criadas" if home else "Criadas"
    praticar = '<button type="button" class="gray" data-later="Praticar"><i>✎</i> Praticar</button>' if home else ""
    form = f'''
  <form id="play" method="get" action="/">
    <div class="tabs">
      <input id="nick" placeholder="Nick" aria-label="Nick" required maxlength="18" pattern="[a-zA-Z0-9_]{{3,18}}" title="Use 3 a 18 letras, números ou sublinhados">
      {filter_input}
      <button type="button" aria-pressed="true" data-tab="0">{standard_label}</button>
      <button type="button" aria-pressed="false" data-tab="1">{created_label}</button>
    </div>
    <div class="room-window"><div id="rooms" aria-label="Salas">{_rooms_html(rooms)}</div></div>
    <div class="actions">
      <button type="button" class="gray" id="info"><i>i</i> Info Sala</button>
      {praticar}
      <button type="button" class="gray" data-later="Criar Sala"><i>+</i> Criar Sala</button>
      <button class="orange">Jogar</button>
    </div>
  </form>'''
    extra = (f'<span class="counter">{counter}</span>' if home else "")
    return _block("Jogue agora" if home else "Jogar", form, extra)


def _aside_internal(rooms):
    return _play_form(False, rooms)


def _aside_home(rooms, ranking):
    rank_html = _ranking_list_html(ranking) if ranking else '<p>O ranking ainda não tem partidas hoje.</p>'
    rank_html += '<p><a href="/rank/dia/">Ver ranking completo</a></p>'
    return (
        _block("Login", _login_form())
        + _block("Amigos", '<div id="friendsSummary"><p>Entre para ver seus amigos.</p></div>'
                          '<a href="/amigos/">Abrir área de amigos</a>')
        + _block("Ranking", f'<div class="ranking">{rank_html}</div>')
    )


def _document(request, *, title, description, body, aside, home=False, script="js/portal.js",
              canonical_path=None, og_type="website", og_image=None, og_title=None,
              noindex=False, status=200, cache=PUBLIC_CACHE, body_class=None, extra_head=""):
    head_meta = meta_tags(request, title, description, canonical_path, og_type=og_type,
                          og_image=og_image, og_title=og_title, noindex=noindex)
    classes = "home" if home else "internal"
    if body_class:
        classes += " " + body_class
    canonical = absolute_url(request, canonical_path or request.path)
    html_text = f'''<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  {head_meta}
  <link rel="icon" type="image/png" href="/static/img/favicon.png">
  <link rel="stylesheet" href="/static/css/portal.css">
  <link rel="stylesheet" href="/static/css/blocks.css">
  <script type="module" src="/static/{script}"></script>
  {extra_head}
</head>
<body class="{classes}">
  <header>{_header(home)}</header>
  <main class="wrap"><article data-ssr="1">{body}</article><aside aria-label="Lateral">{aside}</aside></main>
  <footer>{_footer()}</footer>
  <dialog aria-labelledby="dialog-title">
    <div class="bar"><h2 id="dialog-title"></h2><button id="close" aria-label="Fechar"><img src="/static/img/icon_foto_fechar.png" alt=""></button></div>
    <div class="content"></div>
  </dialog>
</body>
</html>'''
    return _html_response(request, html_text, cache=cache, status=status, noindex=noindex,
                          canonical=canonical)


def _html_response(request, text, *, cache=PUBLIC_CACHE, status=200, noindex=False,
                   canonical=None, extra_headers=None):
    text = versioned_assets(request, text)
    headers = {"Cache-Control": cache, "X-Content-Type-Options": "nosniff"}
    if noindex:
        headers["X-Robots-Tag"] = "noindex, nofollow"
    if canonical:
        headers["Link"] = f'<{canonical}>; rel="canonical"'
    if extra_headers:
        headers.update(extra_headers)
    if cache.startswith("public"):
        etag = '"' + hashlib.sha256(text.encode("utf8")).hexdigest()[:32] + '"'
        headers["ETag"] = etag
        incoming = request.headers.get("If-None-Match")
        if incoming:
            tokens = [token.strip() for token in incoming.split(",")]
            if "*" in tokens or etag in tokens or f"W/{etag}" in tokens:
                return web.Response(status=304, headers=headers)
    return web.Response(text=text, content_type="text/html", charset="utf-8", status=status, headers=headers)


# ---------- consultas públicas (sem sessão, sem dados privados) ----------

async def _public_posts(service, kind="all", nick_key="", q="", limit=20):
    clauses = ["p.state='visible'", "u.status='active'", "d.removedAt IS NULL",
               "d.purgedAt IS NULL", "COALESCE(pr.showPosts,1)=1"]
    params = []
    if kind == "free":
        clauses.append("d.round IS NULL")
    elif kind == "game":
        clauses.append("d.round IS NOT NULL")
    if nick_key:
        clauses.append("a.nickKey=?")
        params.append(nick_key.lower())
    term = key(q.strip()) if q else ""
    if term:
        clauses.append("instr(p.titleKey,?)>0")
        params.append(term)
    params.append(int(limit))
    sql = f"""SELECT p.id,p.title,p.publishedAt,p.drawing,p.state,a.nick,a.id authorId,d.round,
        (SELECT count(*) FROM post_likes l WHERE l.post=p.id) likes,
        (SELECT count(*) FROM comments cm WHERE cm.post=p.id AND cm.removedAt IS NULL) comments
        FROM mural_posts p JOIN drawings d ON d.id=p.drawing JOIN users u ON u.id=d.author
        JOIN principals a ON a.id=u.id LEFT JOIN user_privacy pr ON pr.user=u.id
        WHERE {' AND '.join(clauses)}
        ORDER BY p.publishedAt DESC,p.id DESC LIMIT ?"""
    return [dict(row) for row in await service.db.records(sql, params)]


async def _public_post(service, post_id):
    rows = await service.db.records("""SELECT p.id,p.title,p.publishedAt,p.drawing,p.state,a.nick,a.id authorId,d.round,
        (SELECT count(*) FROM post_likes l WHERE l.post=p.id) likes,
        (SELECT count(*) FROM comments cm WHERE cm.post=p.id AND cm.removedAt IS NULL) comments
        FROM mural_posts p JOIN drawings d ON d.id=p.drawing JOIN users u ON u.id=d.author
        JOIN principals a ON a.id=u.id LEFT JOIN user_privacy pr ON pr.user=u.id
        WHERE p.id=? AND p.state='visible' AND u.status='active' AND d.removedAt IS NULL
          AND d.purgedAt IS NULL AND COALESCE(pr.showPosts,1)=1""", (post_id,))
    return dict(rows[0]) if rows else None


async def _public_comments(service, post_id, limit=20):
    rows = await service.db.records("""SELECT cm.id,cm.body,cm.createdAt,a.nick
        FROM comments cm JOIN users u ON u.id=cm.author JOIN principals a ON a.id=u.id
        WHERE cm.post=? AND cm.removedAt IS NULL AND u.status='active'
        ORDER BY cm.createdAt ASC,cm.id ASC LIMIT ?""", (post_id, limit))
    return [dict(row) for row in rows]


async def _public_rooms(service):
    rows = await service.db.records("""SELECT r.publicKey,r.name,r.kind,r.visibility,
        r.passwordHash IS NOT NULL protected,r.capacity,
        (SELECT count(*) FROM room_members rm WHERE rm.room=r.id AND rm.leftAt IS NULL) occupied
        FROM rooms r WHERE r.archivedAt IS NULL AND r.visibility='public'
        ORDER BY r.kind DESC,r.id""")
    return [dict(row) for row in rows]


async def _public_profile(service, login):
    rows = await service.db.records("""SELECT p.id,p.nick,p.nickKey,p.createdAt,u.avatar IS NOT NULL avatar,
        COALESCE(pr.showOnline,1) showOnline,COALESCE(pr.showRoom,1) showRoom,
        COALESCE(pr.showActivity,1) showActivity,COALESCE(pr.showPosts,1) showPosts
        FROM users u JOIN principals p ON p.id=u.id LEFT JOIN user_privacy pr ON pr.user=u.id
        WHERE p.nickKey=? AND u.status='active'""", (login.lower(),))
    if not rows:
        return None
    profile = dict(rows[0])
    uid = profile["id"]
    stats = await service.db.query("""WITH points AS (
            SELECT game,principal,sum(points) amount FROM scores GROUP BY game,principal
        )
        SELECT coalesce(sum(coalesce(points.amount,0)),0),
            coalesce(sum(CASE WHEN g.winner=gp.principal THEN 1 ELSE 0 END),0), count(*)
        FROM game_players gp JOIN games g ON g.id=gp.game
        LEFT JOIN points ON points.game=g.id AND points.principal=gp.principal
        WHERE gp.principal=? AND g.state='finished' AND g.rankedCategory IS NOT NULL
          AND gp.abandonedAt IS NULL""", (uid,))
    profile["points"], profile["wins"], profile["games"] = stats[0]
    profile["history"] = None
    if profile["showActivity"]:
        history = await service.db.records("""WITH points AS (
                SELECT game,principal,sum(points) amount FROM scores GROUP BY game,principal
            )
            SELECT g.endedAt,g.winner=gp.principal victory,
                coalesce(json_extract(g.config,'$.name'),r.name) name,
                g.rankedCategory IS NOT NULL AND gp.abandonedAt IS NULL ranked,
                coalesce(points.amount,0) points
            FROM game_players gp JOIN games g ON g.id=gp.game JOIN rooms r ON r.id=g.room
            LEFT JOIN points ON points.game=g.id AND points.principal=gp.principal
            WHERE gp.principal=? AND g.state='finished'
              AND r.visibility='public' AND json_extract(g.config,'$.visibility')='public'
            GROUP BY g.id ORDER BY g.endedAt DESC,g.id DESC LIMIT 10""", (uid,))
        profile["history"] = [dict(row) for row in history]
    profile["achievements"] = []
    achievements = await service.db.records("""SELECT a.code,a.category,a.title,a.description,ua.unlockedAt
        FROM user_achievements ua JOIN achievements a ON a.id=ua.achievement
        WHERE ua.user=? AND a.active=1 ORDER BY ua.unlockedAt DESC,a.sortOrder,a.id""", (uid,))
    profile["achievements"] = [dict(row) for row in achievements]
    profile["posts"] = None
    if profile["showPosts"]:
        profile["posts"] = await _public_posts(service, "all", login, "", 20)
    return profile


async def _public_highlights(service):
    stamp = now()
    recent, since = stamp - 2 * 86400000, stamp - 7 * 86400000
    rows = await service.db.records("""WITH scored AS (
            SELECT p.id,p.title,p.publishedAt,p.drawing,a.nick,a.id authorId,d.round,
              (SELECT count(*) FROM post_likes l WHERE l.post=p.id) likes,
              (SELECT count(*) FROM comments cm WHERE cm.post=p.id AND cm.removedAt IS NULL) comments,
              (SELECT count(*) FROM post_likes l WHERE l.post=p.id AND l.user<>d.author) valid_likes,
              (SELECT count(*) FROM post_likes l WHERE l.post=p.id AND l.user<>d.author
                  AND l.createdAt>=?) recent_likes
            FROM mural_posts p JOIN drawings d ON d.id=p.drawing JOIN users u ON u.id=d.author
            JOIN principals a ON a.id=u.id LEFT JOIN user_privacy pr ON pr.user=u.id
            WHERE p.state='visible' AND d.removedAt IS NULL AND d.purgedAt IS NULL
              AND u.status='active' AND COALESCE(pr.showPosts,1)=1
              AND p.publishedAt>=? AND p.publishedAt<=?
        )
        SELECT *, (valid_likes*100 + recent_likes*10) score FROM scored
        WHERE valid_likes>=1 ORDER BY score DESC,publishedAt DESC,id DESC LIMIT 6""",
        (recent, since, stamp))
    return [dict(row) for row in rows]


def _ranking_sql(extra_where=""):
    return f"""WITH points AS (
        SELECT game,principal,sum(points) amount FROM scores GROUP BY game,principal
    ), totals AS (
        SELECT gp.principal,coalesce(sum(coalesce(points.amount,0)),0) points,
            coalesce(sum(CASE WHEN g.winner=gp.principal THEN 1 ELSE 0 END),0) wins,count(*) games
        FROM game_players gp JOIN games g ON g.id=gp.game
        LEFT JOIN points ON points.game=g.id AND points.principal=gp.principal
        JOIN users u ON u.id=gp.principal
        WHERE g.state='finished' AND g.rankedCategory IS NOT NULL AND gp.abandonedAt IS NULL
          AND u.status='active' {extra_where}
        GROUP BY gp.principal
    )
    SELECT p.nick,t.points,t.wins,t.games FROM totals t JOIN principals p ON p.id=t.principal"""


async def _public_ranking(service, limit=20):
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    start = int(today.timestamp() * 1000)
    rows = await service.db.records(_ranking_sql("AND g.endedAt>=?") +
        " ORDER BY t.points DESC,t.wins DESC,t.games DESC,p.nickKey LIMIT ?", (start, int(limit)))
    return [dict(row) for row in rows]


async def _public_catalog(service):
    rows = await service.db.records("""SELECT code,category,title,description,metric,threshold
        FROM achievements WHERE active=1 ORDER BY sortOrder,id""")
    groups = OrderedDict()
    for row in rows:
        item = dict(row)
        groups.setdefault(item["category"], []).append(item)
    return list(rows), groups


async def _public_seasons(service):
    rows = await service.db.records("""SELECT id,kind,key,startsAt,endsAt,state,closedAt
        FROM seasons WHERE state='active' ORDER BY kind,id""")
    result = []
    for row in rows:
        season = dict(row)
        ranking = await service.db.records(_ranking_sql("AND g.endedAt>=? AND g.endedAt<?") + """
            ORDER BY t.points DESC,t.wins DESC,t.games DESC,p.nickKey LIMIT 20""",
            (season["startsAt"], season["endsAt"]))
        season["ranking"] = [dict(item) for item in ranking]
        result.append(season)
    return result


async def _public_replay(service, token):
    if not isinstance(token, str) or not REPLAY_TOKEN.fullmatch(token):
        return None
    rows = await service.db.records("""SELECT r.id,r.round,r.game,r.visibility,r.state,r.durationMs,
        r.eventCount,r.createdAt,r.updatedAt,gr.ordinal,gr.termSnapshot word,
        coalesce(json_extract(g.config,'$.name'),rooms.name) roomName,gp.nickSnapshot artistNick
        FROM replays r JOIN game_rounds gr ON gr.id=r.round JOIN games g ON g.id=r.game
        JOIN rooms ON rooms.id=g.room
        JOIN game_players gp ON gp.game=r.game AND gp.principal=r.author
        WHERE r.shareKey=? AND r.visibility='shared'""", (token,))
    if not rows:
        return None
    replay = dict(rows[0])
    events = []
    for row in await service.db.records("""SELECT seq,atMs,kind,payload FROM replay_events
            WHERE replay=? ORDER BY seq""", (replay["id"],)):
        try:
            payload = json.loads(row["payload"])
        except (TypeError, ValueError):
            payload = {}
        events.append({"seq": row["seq"], "atMs": row["atMs"], "kind": row["kind"],
                       "payload": payload if isinstance(payload, dict) else {}})
    replay["events"] = events
    return replay


def _replay_operations(events):
    ops, redo = [], []
    for event in events:
        kind, payload = event.get("kind"), event.get("payload") or {}
        if kind == "begin":
            color, width = payload.get("color"), payload.get("width")
            pts = payload.get("points") or []
            layer = payload.get("layer")
            if isinstance(color, int) and not isinstance(color, bool) and layer in (None, "base"):
                ops.append([color, width, [list(p) for p in pts if isinstance(p, list)]])
            else:
                ops.append({"kind": "stroke", "color": color, "width": width,
                            "points": [list(p) for p in pts if isinstance(p, list)],
                            "layer": layer or "base"})
        elif kind == "points":
            pts = [list(p) for p in (payload.get("points") or []) if isinstance(p, list)]
            if ops:
                last = ops[-1]
                if isinstance(last, list):
                    last[2].extend(pts)
                elif isinstance(last, dict) and last.get("kind") == "stroke":
                    last["points"].extend(pts)
        elif kind == "fill":
            color, layer = payload.get("color"), payload.get("layer")
            pts = [list(p) for p in (payload.get("points") or []) if isinstance(p, list)]
            if isinstance(color, int) and not isinstance(color, bool) and layer in (None, "base"):
                ops.append([color, 0, pts])
            else:
                ops.append({"kind": "stroke", "color": color, "width": 0,
                            "points": pts, "layer": layer or "base"})
        elif kind == "shape":
            ops.append({"kind": "shape", "shape": payload.get("shape"),
                        "color": payload.get("color"), "width": payload.get("width"),
                        "points": [list(p) for p in (payload.get("points") or []) if isinstance(p, list)],
                        "layer": payload.get("layer") or "base"})
        elif kind == "layer":
            entry = {"kind": "layer", "action": payload.get("action")}
            for name in ("id", "name", "to", "visible", "locked"):
                if name in payload:
                    entry[name] = payload[name]
            ops.append(entry)
        elif kind == "undo":
            if ops:
                redo.append(ops.pop())
        elif kind == "redo":
            if payload.get("stroke"):
                if redo:
                    redo.pop()
                ops.append(json.loads(json.dumps(payload["stroke"])))
            elif redo:
                ops.append(redo.pop())
        elif kind == "clear":
            ops.clear()
            redo.clear()
    return ops


def _cache_get(cache_key):
    value = _IMAGE_CACHE.get(cache_key)
    if value is not None:
        _IMAGE_CACHE.move_to_end(cache_key)
    return value


def _cache_put(cache_key, value):
    _IMAGE_CACHE[cache_key] = value
    _IMAGE_CACHE.move_to_end(cache_key)
    while len(_IMAGE_CACHE) > _MAX_IMAGE_CACHE:
        _IMAGE_CACHE.popitem(last=False)


async def public_drawing_image(service, drawing_id):
    rows = await service.db.query("""SELECT d.operations,d.updatedAt FROM drawings d
        JOIN mural_posts p ON p.drawing=d.id JOIN users u ON u.id=d.author
        LEFT JOIN user_privacy pr ON pr.user=u.id
        WHERE d.id=? AND p.state='visible' AND d.removedAt IS NULL AND d.purgedAt IS NULL
          AND u.status='active' AND COALESCE(pr.showPosts,1)=1""", (drawing_id,))
    if not rows:
        return None
    operations_raw, updated = rows[0]
    cache_key = ("drawing", drawing_id, updated)
    cached = _cache_get(cache_key)
    if cached:
        return cached
    try:
        operations = json.loads(operations_raw)
    except (TypeError, ValueError):
        return None
    try:
        png = await asyncio.to_thread(render_png, operations)
    except Exception:
        return None
    etag = hashlib.sha256(png).hexdigest()
    result = (png, etag, updated)
    _cache_put(cache_key, result)
    return result


async def public_avatar_image(service, login):
    rows = await service.db.query("""SELECT u.id,u.avatar,u.revision FROM users u
        JOIN principals p ON p.id=u.id WHERE p.nickKey=? AND u.status='active'
        AND p.nickKey!=? AND u.avatar IS NOT NULL""", (login.lower(), system.NICK_KEY))
    if not rows:
        return None
    uid, avatar, revision = rows[0]
    cache_key = ("avatar", uid, revision)
    cached = _cache_get(cache_key)
    if cached:
        return cached
    etag = hashlib.sha256(avatar).hexdigest()
    result = (avatar, etag, None)
    _cache_put(cache_key, result)
    return result


async def public_replay_image(service, token):
    replay = await _public_replay(service, token)
    if not replay:
        return None
    cache_key = ("replay", token, replay["updatedAt"], replay["eventCount"])
    cached = _cache_get(cache_key)
    if cached:
        return cached
    operations = _replay_operations(replay["events"])
    try:
        png = await asyncio.to_thread(render_png, operations)
    except Exception:
        return None
    etag = hashlib.sha256(png).hexdigest()
    result = (png, etag, replay["updatedAt"])
    _cache_put(cache_key, result)
    return result


def binary_response(request, result, filename=None):
    if not result:
        raise web.HTTPNotFound()
    body, etag, modified = result
    headers = {"ETag": f'"{etag}"', "Cache-Control": IMAGE_CACHE,
               "X-Content-Type-Options": "nosniff"}
    if modified:
        last_modified = datetime.fromtimestamp(modified / 1000, timezone.utc)
        headers["Last-Modified"] = format_datetime(last_modified, usegmt=True)
    incoming = request.headers.get("If-None-Match")
    if incoming:
        tokens = [token.strip() for token in incoming.split(",")]
        if "*" in tokens or f'"{etag}"' in tokens or f'W/"{etag}"' in tokens:
            return web.Response(status=304, headers=headers)
    if filename:
        headers["Content-Disposition"] = f'inline; filename="{filename}"'
    return web.Response(body=body, content_type="image/png", headers=headers)


# ---------- componentes visuais ----------

def _post_cards(posts, empty_message="Sem desenhos publicados."):
    if not posts:
        return f'<p>{esc(empty_message)}</p>'
    cards = []
    for item in posts:
        title = item.get("title") or "Sem título"
        cards.append(
            f'<a class="post-card" href="/mural/{int(item["id"])}" data-post="{int(item["id"])}">'
            f'<b>{esc(title)}</b>'
            f'<img src="/desenho/{int(item["drawing"])}.png" width="640" height="480" loading="lazy" '
            f'alt="{esc(title)} — desenho de {esc(item["nick"])}">'
            f'<span>{esc(item["nick"])} <span class="likes" aria-label="Curtidas">♥ {int(item.get("likes") or 0)}</span></span>'
            f'</a>'
        )
    return "".join(cards)


def _ranking_list_html(rows):
    if not rows:
        return '<p>Sem resultados neste filtro.</p>'
    return '<ol>' + "".join(
        f'<li><span>{int(row["points"])} pts · {int(row["wins"])} vit.</span>{_profile_link(row["nick"])}</li>'
        for row in rows
    ) + '</ol>'


def _not_found_page(request, title, message, *, login=None):
    body = _block(title, f'<div class="intro"><p>{esc(message)}</p>'
                         f'<p><a href="/">Voltar ao portal</a></p></div>')
    rooms = []
    return _document(request, title=f"{title} — Re:Art", description=message, body=body,
                     aside=_aside_internal(rooms), noindex=True, status=404, cache="no-store")


def notice_path(path):
    """Páginas públicas cujo HTML inicial é preservado até a API responder."""
    return (path == "/" or path == "/sobre/" or path.startswith("/perfil/")
            or path.startswith("/mural/") or path in ("/destaques/", "/mural-jogo/",
            "/rank/dia/", "/conquistas/", "/temporadas/"))


# ---------- páginas ----------

async def render_home(request):
    service = request.app[SERVICES]
    rooms = await _public_rooms(service)
    highlights = await _public_highlights(service)
    free_posts = await _public_posts(service, "free", "", "", 9)
    game_posts = await _public_posts(service, "game", "", "", 12)
    ranking = await _public_ranking(service, 5)
    sections = [
        _play_form(True, rooms),
        _search_form(True),
        _block("Destaques da Semana",
               f'<div id="highlights" class="gallery highlights" aria-live="polite">'
               f'{_post_cards(highlights, "Ainda não há destaques esta semana. Publique um desenho e receba curtidas para participar.")}'
               f'</div>', '<a href="/destaques/">Ver mais</a>'),
        _block("Mural Livre",
               f'<div class="gallery" data-kind="free">{_post_cards(free_posts)}</div>',
               '<a href="/destaques/">+ Ver mais</a>'),
        _block("Mural do Jogo",
               f'<div class="gallery game" data-kind="game">{_post_cards(game_posts)}</div>',
               '<a href="/mural-jogo/">+ Ver mais</a>'),
    ]
    body = "".join(sections)
    aside = _aside_home(rooms, ranking)
    return _document(request, title="Re:Art — O portal de desenhos online",
                     description="Re:Art é um portal independente de desenho e adivinhação: jogue em salas multiplayer, veja murais de desenhos, perfis, rankings e replays.",
                     body=body, aside=aside, home=True, canonical_path="/",
                     og_image="/static/img/logoHome2x.png")


async def render_about(request):
    body = '''
    <div class="topics about-topics"><a href="#sobre">Sobre</a><a href="#origem">Origem</a><a href="#projeto">Projeto</a><a href="#legado">Legado</a><a href="#tecnologia">Tecnologia</a><a href="#independencia">Independência</a></div>
    <div class="text about">
      <p class="about-lead" id="sobre">O Re:Art é um projeto independente de desenho e adivinhação, feito para jogar com outras pessoas, compartilhar criações e conversar em salas como antigamente. A história começa em novembro de 2026, quando o Gartic original encerrou suas atividades, da vontade de não deixar aquela experiência desaparecer. A inspiração vem de lá; o código, as escolhas e os recursos daqui são próprios.</p>
      <h2 id="origem">Como tudo começou</h2>
      <p>Em novembro de 2026, o Gartic original chegou ao fim. Foi o tipo de notícia que mexe com quem passou tempo naquelas salas: os desenhos apressados, os palpites errados, a conversa que acontecia enquanto todo mundo tentava adivinhar. De repente, aquela parte da internet brasileira tinha data para acabar.</p>
      <p>Foi desse incômodo que surgiu a vontade de fazer alguma coisa. Não para fingir que nada tinha mudado, nem para copiar o site antigo de fora a fora, mas para tentar manter viva a sensação de entrar em uma sala, desenhar, conversar e jogar com outras pessoas. Foi dessa vontade que nasceu a ideia do revival.</p>
      <p>Quando o original acabou, ficou a vontade de continuar. Em vez de apenas sentir falta, decidimos construir.</p>
      <h2 id="projeto">Uma ideia que virou projeto</h2>
      <p>O Re:Art começou como uma mistura de nostalgia e curiosidade técnica. A proposta inicial era simples: devolver o gosto de jogar em salas multiplayer, com desenho e adivinhação no mesmo lugar. Para isso, não bastava montar uma tela parecida com a antiga; era preciso refazer a base do zero, com escolhas próprias e espaço para que o projeto pudesse crescer.</p>
      <h2 id="legado">O legado do Gartic</h2>
      <p>O Gartic original foi criado pelos amigos Henrique e Rafael e colocado no ar em 7 de março de 2008, depois de cerca de seis meses de desenvolvimento. A primeira divulgação foi feita entre os usuários do ThothGame. Em agosto de 2008, o portal ganhou cadastros, rankings, perfis e murais de desenhos, ajudando a firmar a experiência multiplayer de desenhar e adivinhar que ficou conhecida no Brasil.</p>
      <p>O crescimento trouxe sobrecarga nos servidores e dificuldades técnicas e financeiras. Mesmo assim, o jogo continuou sendo desenvolvido e chegou a novos públicos, tornando-se parte da memória de muita gente que jogava e desenhava na internet. A página histórica do Gartic também destacava o uso de Ajax para a comunicação entre os participantes e do Canvas do HTML5 para exibir desenhos no navegador, sem Flash ou Silverlight. O original encerrou suas atividades em novembro de 2026.</p>
      <p class="about-note">O Gartic original e sua equipe têm sua própria história. Para conhecê-la, a referência histórica é o site da <a href="https://onrizon.com.br/#equipe-link" target="_blank" rel="noopener">Onrizon</a>.</p>
      <h2 id="tecnologia">Tecnologia e funcionalidades</h2>
      <p>Por trás da interface, o Re:Art é uma aplicação própria em Python, com servidor aiohttp, banco SQLite e comunicação em tempo real. O desenho acontece no canvas do navegador, e o foco continua sendo a experiência de jogar e conversar sem sair da página.</p>
      <p>Hoje, a plataforma reúne:</p>
      <ul class="about-features">
        <li><b>Salas e partidas</b><span>Salas multiplayer com partidas de desenho e adivinhação em tempo real.</span></li>
        <li><b>Contas e perfis</b><span>Cadastro, login, perfil público, avatar e configurações de privacidade.</span></li>
        <li><b>Amigos e mensagens</b><span>Amizades, presença online e mensagens privadas entre usuários.</span></li>
        <li><b>Publicações e comentários</b><span>Murais de desenhos, curtidas, comentários, destaques e interações sociais.</span></li>
        <li><b>Editor de desenho</b><span>Ferramentas de pintura, camadas, formas geométricas, paleta personalizada e exportação de imagens.</span></li>
        <li><b>Replays</b><span>Gravação e reprodução das rodadas com linha do tempo e compartilhamento por link.</span></li>
        <li><b>Modo espectador</b><span>Acompanhamento de partidas públicas em andamento sem ocupar vaga de jogador.</span></li>
        <li><b>Conquistas e temporadas</b><span>Conquistas persistentes e rankings sazonais semanais e mensais.</span></li>
        <li><b>Moderação e administração</b><span>Denúncias, moderação, administração do servidor, backups e preservação de evidências.</span></li>
      </ul>
      <p>Nada disso muda o ponto de partida: a vontade de manter viva a brincadeira de desenhar e adivinhar com outras pessoas. A diferença é que o Re:Art agora tem recursos, decisões e uma estrutura que são só dele.</p>
      <h2 id="independencia">Independência</h2>
      <p>O Re:Art é um projeto independente inspirado na experiência do Gartic original. Não é o Gartic, não é uma continuação oficial, não é um produto da Onrizon e não possui vínculo institucional com a equipe original. O desenvolvimento é feito de forma independente, buscando preservar aspectos daquela experiência e, ao mesmo tempo, criar funcionalidades próprias.</p>
      <p>A referência ao Gartic e à Onrizon nesta página existe para dar contexto histórico e reconhecer a inspiração. O que está no ar aqui foi construído à parte, com código e decisões próprias, e segue uma trajetória independente.</p>
    </div>'''
    rooms = await _public_rooms(request.app[SERVICES])
    return _document(request, title="Sobre o Re:Art — história, projeto e independência",
                     description="Conheça a história do Re:Art, projeto independente de desenho e adivinhação criado depois do fim do Gartic original em novembro de 2026.",
                     body=_block("Sobre o Re:Art", body), aside=_aside_internal(rooms),
                     canonical_path="/sobre/")


async def render_profile(request, login):
    service = request.app[SERVICES]
    nick_value = str(login or "")
    rooms = await _public_rooms(service)
    if nick_value.lower() == system.NICK_KEY:
        profile = await service.db.query("""SELECT p.nick FROM users u JOIN principals p ON p.id=u.id
            WHERE p.nickKey=? AND u.status='active'""", (system.NICK_KEY,))
        if not profile:
            return _not_found_page(request, "Perfil não encontrado", "Este perfil não está disponível.")
        body = _block("Perfil", '<p>Conta reservada do sistema para avisos de moderação.</p>')
        return _document(request, title="SISTEMA — Re:Art", description="Conta reservada do sistema.",
                         body=body, aside=_aside_internal(rooms), canonical_path=f"/perfil/{quote(nick_value)}",
                         noindex=True)
    profile = await _public_profile(service, nick_value)
    if not profile:
        return _not_found_page(request, "Perfil não encontrado",
                               "Este perfil não existe ou não está disponível.")
    avatar = (f'<img class="avatar" src="/avatar/{quote(profile["nick"], safe="")}.png" '
              f'alt="Avatar de {esc(profile["nick"])}">' if profile["avatar"] else "")
    history_html = ""
    if profile["showActivity"]:
        if profile["history"]:
            history_html = "".join(
                f'<p>{esc(fmt_date(item["endedAt"]))} · {esc(item["name"] or "Sala")} · '
                f'{int(item["points"])} pontos'
                f'{" · Classificada" if item["ranked"] else " · Fora do ranking"}'
                f'{" · Venceu" if item["victory"] else ""}</p>'
                for item in profile["history"]
            )
        else:
            history_html = '<p>Sem partidas públicas disponíveis.</p>'
    else:
        history_html = '<p>Histórico de atividades não exibido pela privacidade.</p>'
    if profile["showPosts"]:
        posts = profile["posts"] or []
        posts_html = (f'<div id="works" class="gallery">{_post_cards(posts, "Sem desenhos publicados.")}</div>')
    else:
        posts_html = '<div id="works" class="gallery"><p>Publicações ocultas.</p></div>'
    achievements_html = "".join(
        f'<div class="achievement unlocked"><h4>{esc(item["title"])}</h4>'
        f'<p>{esc(item["description"])}</p>'
        f'<small>Desbloqueada em {esc(fmt_date(item["unlockedAt"]))}</small></div>'
        for item in profile["achievements"]
    ) or '<p>Nenhuma conquista desbloqueada.</p>'
    body_content = f'''
    {avatar}
    <p>Desde {esc(fmt_date(profile["createdAt"]))}</p>
    <p>{int(profile["points"])} pontos · {int(profile["wins"])} vitórias · {int(profile["games"])} partidas classificadas</p>
    <h3>Últimas partidas públicas</h3>
    {history_html}
    <h3>Desenhos</h3>
    {posts_html}
    <h3>Conquistas</h3>
    <div id="profileAchievements" class="achievement-grid">{achievements_html}</div>
    <p><a href="/conquistas/">Ver todas as conquistas</a></p>'''
    canonical = f"/perfil/{quote(profile['nick'], safe='')}"
    og_image = f"/avatar/{quote(profile['nick'], safe='')}.png" if profile["avatar"] else None
    description = (f'Perfil de {profile["nick"]} no Re:Art: {int(profile["points"])} pontos, '
                   f'{int(profile["wins"])} vitórias e {int(profile["games"])} partidas classificadas.')
    return _document(request, title=f'{profile["nick"]} — perfil — Re:Art', description=description,
                     body=_block(esc(profile["nick"]), body_content), aside=_aside_internal(rooms),
                     canonical_path=canonical, og_type="profile", og_image=og_image)


async def render_post(request, number):
    service = request.app[SERVICES]
    try:
        post_id = int(number)
    except (TypeError, ValueError):
        post_id = 0
    post = await _public_post(service, post_id) if post_id > 0 else None
    if not post:
        return _not_found_page(request, "Publicação não encontrada",
                               "Esta publicação não existe ou não está disponível.")
    comments = await _public_comments(service, post_id)
    rooms = await _public_rooms(service)
    comments_html = "".join(
        f'<div class="comment"><p><b>{_profile_link(item["nick"])}</b> '
        f'<small>{esc(fmt_date(item["createdAt"]))}</small></p>'
        f'<p class="comment-body">{esc(item["body"])}</p></div>'
        for item in comments
    ) or '<p>Nenhum comentário ainda.</p>'
    body_content = f'''
    <p>Por {_profile_link(post["nick"])} · {esc(fmt_date(post["publishedAt"]))}</p>
    <p><img class="post-image" src="/desenho/{int(post["drawing"])}.png" width="640" height="480"
        alt="{esc(post["title"])} — desenho de {esc(post["nick"])}"></p>
    <p>{int(post["likes"])} curtida(s) · {int(post["comments"])} comentário(s)</p>
    <h3>Comentários</h3>
    <div id="commentsList">{comments_html}</div>
    <p><a href="/destaques/">Ver mais desenhos</a></p>'''
    canonical = f"/mural/{int(post['id'])}"
    description = f'{post["title"]}, desenho de {post["nick"]} no mural do Re:Art.'
    return _document(request, title=f'{post["title"]} — Re:Art', description=description,
                     body=_block(esc(post["title"]), body_content), aside=_aside_internal(rooms),
                     canonical_path=canonical, og_type="article",
                     og_image=f"/desenho/{int(post['drawing'])}.png")


async def render_gallery(request, game):
    service = request.app[SERVICES]
    rooms = await _public_rooms(service)
    kind = "game" if game else "free"
    title = "Mural do Jogo" if game else "Mural Livre"
    posts = await _public_posts(service, kind, "", "", 20)
    body = _block(title, f'<div class="gallery {"game" if game else ""}" data-kind="{kind}">'
                         f'{_post_cards(posts, "Sem desenhos publicados.")}</div>')
    path = "/mural-jogo/" if game else "/destaques/"
    return _document(request, title=f"{title} — Re:Art",
                     description=f"{title} do Re:Art: desenhos públicos criados pela comunidade.",
                     body=body, aside=_aside_internal(rooms), canonical_path=path)


async def render_ranking_page(request):
    service = request.app[SERVICES]
    rooms = await _public_rooms(service)
    rows = await _public_ranking(service, 20)
    title = "Ranking do Dia (Pontos)"
    body = _block("Ranking", f'<div class="ranking"><h3>Ranking do dia</h3>'
                             f'{_ranking_list_html(rows)}</div>')
    return _document(request, title=f"{title} — Re:Art",
                     description="Ranking diário de pontos do Re:Art: jogadores com mais pontos em partidas classificadas hoje.",
                     body=body, aside=_aside_internal(rooms), canonical_path="/rank/dia/")


async def render_achievements_page(request):
    service = request.app[SERVICES]
    rooms = await _public_rooms(service)
    rows, groups = await _public_catalog(service)
    metric_labels = {
        "games_finished": "Partidas concluídas", "drawings_created": "Desenhos realizados",
        "correct_guesses": "Acertos em partidas", "published_drawings": "Desenhos publicados no mural",
        "comments_created": "Comentários publicados", "friends_accepted": "Amizades aceitas",
    }
    groups_html = "".join(
        f'<h3>{esc(category)}</h3><div class="achievement-grid">' + "".join(
            f'<article class="achievement locked" data-achievement="{esc(item["code"])}">'
            f'<h4>{esc(item["title"])}</h4><p>{esc(item["description"])}</p>'
            f'<small>Meta: {esc(metric_labels.get(item["metric"], item["metric"]))} · {int(item["threshold"])}</small>'
            f'</article>' for item in items
        ) + '</div>' for category, items in groups.items()
    )
    inner = (f'<p class="achievement-summary">0 de {len(rows)} conquistas desbloqueadas. '
             f'Entre em uma conta para desbloquear e acompanhar suas conquistas.</p>{groups_html}')
    body = _block("Conquistas", f'<div id="achievements">{inner}</div>')
    return _document(request, title="Conquistas — Re:Art",
                     description="Conheça as conquistas do Re:Art: participe de partidas, crie e publique desenhos, comente e faça amizades.",
                     body=body, aside=_aside_internal(rooms), canonical_path="/conquistas/")


async def render_seasons_page(request):
    service = request.app[SERVICES]
    rooms = await _public_rooms(service)
    seasons = await _public_seasons(service)
    blocks = []
    for season in seasons:
        label = "Semanal" if season["kind"] == "weekly" else "Mensal"
        blocks.append(
            f'<h3>{label} — {esc(season["key"])}</h3>'
            f'<p><small>{esc(fmt_date(season["startsAt"]))} até {esc(fmt_date(season["endsAt"]))}</small></p>'
            f'{_ranking_list_html(season["ranking"])}'
        )
    inner = "".join(blocks) or '<p>Sem temporadas ativas no momento.</p>'
    inner = (f'<div class="intro"><p>Rankings sazonais semanais e mensais do Re:Art. '
             f'Pontuam apenas partidas finalizadas e classificadas dentro do período.</p></div>{inner}')
    body = _block("Rankings sazonais", f'<div id="seasonsPage">{inner}</div>')
    return _document(request, title="Rankings sazonais — Re:Art",
                     description="Temporadas semanais e mensais do Re:Art com ranking por pontos de partidas classificadas.",
                     body=body, aside=_aside_internal(rooms), canonical_path="/temporadas/")


async def render_replay(request, token):
    service = request.app[SERVICES]
    replay = await _public_replay(service, str(token or ""))
    base_html = (STATIC / "replay.html").read_text(encoding="utf8")
    if not replay:
        title = "Replay indisponível — Re:Art"
        tags = meta_tags(request, title, "Replay indisponível ou link revogado.", request.path,
                         noindex=True, include_title=False)
        html_text = base_html.replace("<!--HEAD_META-->", tags)
        html_text = html_text.replace("<!--REPLAY_CONTENT-->",
            '<p class="form-error" role="alert">Replay indisponível ou link revogado.</p>'
            '<p><a href="/">Voltar ao portal</a></p>')
        return _html_response(request, html_text, cache="no-store", status=404, noindex=True)
    events = replay["events"]
    word = replay.get("word")
    title_word = f"Replay: {word}" if word else "Replay compartilhado"
    title = f"{title_word} — Re:Art"
    state_label = "Concluído" if replay["state"] == "complete" else "Interrompido"
    content = f'''
    <div class="replay-meta">
      <h2>{esc(f"Rodada: {word}" if word else "Replay da rodada")}</h2>
      <p>Artista: <b>{esc(replay["artistNick"])}</b> · Rodada {int(replay["ordinal"])} · Sala {esc(replay["roomName"] or "Sala")}</p>
      <p><small>{esc(fmt_date(replay["createdAt"]))} · {len(events)} evento(s) · {int(replay["durationMs"]) / 1000:.1f} s · {state_label}</small></p>
      {f'<p class="replay-incomplete">Rodada interrompida: este replay pode estar incompleto.</p>' if replay["state"] != "complete" else ''}
      {f'<p><img class="replay-final" src="/replay/{quote(str(token), safe="")}/imagem.png" width="640" height="480" alt="Quadro final do replay de {esc(replay["artistNick"])}"></p>' if events else '<p>Nenhum evento de desenho registrado neste replay.</p>'}
      <p>O player interativo reconstrói o quadro em movimento quando JavaScript está disponível; esta página também exibe os dados e o quadro final sem depender de WebSocket.</p>
      <p><a href="/">Voltar ao portal</a> · <a href="/destaques/">Ver desenhos públicos</a></p>
    </div>'''
    description = (f"Replay de {word or 'rodada'} por {replay['artistNick']} no Re:Art: "
                   f"{state_label}, {len(events)} evento(s), {int(replay['durationMs']) / 1000:.1f} s.")
    tags = meta_tags(request, f"{title_word} — Re:Art", description, request.path, og_type="article",
                     og_image=f"/replay/{quote(str(token), safe='')}/imagem.png" if events else None,
                     include_title=False)
    html_text = base_html.replace("<!--HEAD_META-->", tags)
    html_text = html_text.replace("<!--REPLAY_CONTENT-->", content)
    return _html_response(request, html_text, cache=PUBLIC_CACHE)


async def render_private_placeholder(request, title, message=None):
    body = _block(title, f'<div class="intro"><p>{esc(message or "Entre em uma conta para acessar esta área.")}</p>'
                         f'<p><a href="/">Voltar ao portal</a> · <a href="/cadastro/">Criar conta</a></p></div>')
    return _document(request, title=f"{title} — Re:Art",
                     description=f"{title} do Re:Art.", body=body, aside=_aside_internal([]),
                     canonical_path=None, noindex=True, cache="no-store")


async def render_generic_page(request, title, description, content, *, path=None):
    body = _block(esc(title), content)
    return _document(request, title=f"{title} — Re:Art", description=description,
                     body=body, aside=_aside_internal([]), canonical_path=path or request.path)


async def render_legal(request, filename, title, description):
    tags = meta_tags(request, title, description, request.path, include_title=False)
    return versioned_page(request, filename, head_extra=tags, cache=PUBLIC_CACHE)


async def robots_response(request):
    origin = origin_of(request)
    text = "\n".join([
        "User-agent: *",
        "Allow: /",
        "Disallow: /admin/",
        "Disallow: /moderacao/",
        "Disallow: /configuracoes/",
        "Disallow: /amigos/",
        "Disallow: /mensagens/",
        "Disallow: /meus-desenhos/",
        "Disallow: /lixeira/",
        "Disallow: /replays/",
        "Disallow: /api/v1/admin/",
        "Disallow: /api/v1/friends",
        "Disallow: /api/v1/messages",
        "Disallow: /api/v1/trash",
        "Disallow: /api/v1/exports",
        "Disallow: /api/v1/notifications",
        "Disallow: /api/v1/me",
        "Disallow: /api/v1/session",
        "",
        f"Sitemap: {origin}/sitemap.xml",
        "",
    ])
    return web.Response(text=text, content_type="text/plain", charset="utf-8",
                        headers={"Cache-Control": "public, max-age=3600"})


async def sitemap_response(request):
    service = request.app[SERVICES]
    origin = origin_of(request)
    urls = ["/", "/sobre/", "/destaques/", "/mural-jogo/", "/rank/dia/", "/temporadas/",
            "/conquistas/", "/termos/", "/privacidade/", "/contato/"]
    try:
        profiles = await service.db.query("""SELECT p.nick FROM users u JOIN principals p ON p.id=u.id
            WHERE u.status='active' AND p.nickKey!=? ORDER BY p.nickKey LIMIT 1000""", (system.NICK_KEY,))
        urls.extend("/perfil/" + quote(nick, safe="") for (nick,) in profiles)
        posts = await service.db.query("""SELECT p.id FROM mural_posts p JOIN drawings d ON d.id=p.drawing
            JOIN users u ON u.id=d.author LEFT JOIN user_privacy pr ON pr.user=u.id
            WHERE p.state='visible' AND u.status='active' AND d.removedAt IS NULL AND d.purgedAt IS NULL
              AND COALESCE(pr.showPosts,1)=1 ORDER BY p.id DESC LIMIT 1000""")
        urls.extend(f"/mural/{post_id}" for (post_id,) in posts)
    except Exception:
        pass
    items = "".join(f"<url><loc>{esc(origin + path)}</loc></url>" for path in urls)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
           f'{items}</urlset>\n')
    return web.Response(text=xml, content_type="application/xml", charset="utf-8",
                        headers={"Cache-Control": "public, max-age=3600"})
