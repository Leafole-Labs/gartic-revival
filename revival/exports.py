"""Exportação privada de dados pessoais do Re:Art.

Cada solicitação vira uma linha em `data_exports`. Um único worker em thread
dedicada monta o ZIP fora do event loop, lendo um snapshot consistente do
SQLite em modo somente leitura. O download só é liberado após a verificação
do pacote; arquivos prontos expiram e são removidos automaticamente.
"""
import asyncio
import hashlib
import html
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from aiohttp import web

from .api import endpoint, integer, limit, require
from .config import private_path
from .database import connect
from .export_render import render_png
from .util import Invalid, log, now

FORMAT_VERSION = "1.0"
EXPORT_TTL_MS = 24 * 60 * 60 * 1000
CLEANUP_INTERVAL = 60
MAX_ZIP_BYTES = 100 * 1024 * 1024
MAX_SOURCE_BYTES = 200 * 1024 * 1024
MAX_FILES = 5000
REQUEST_LIMIT_COUNT = 5
REQUEST_LIMIT_WINDOW = 3600

STATUS_LABELS = {
    "queued": "Na fila",
    "processing": "Em processamento",
    "ready": "Disponível para download",
    "failed": "Falhou",
    "expired": "Expirada",
}
STAGE_LABELS = {
    "queued": "Aguardando na fila",
    "preparing": "Preparando a exportação",
    "collecting": "Reunindo os dados da conta",
    "rendering": "Renderizando desenhos e páginas",
    "packaging": "Montando o arquivo ZIP",
    "verifying": "Verificando a integridade do pacote",
    "ready": "Pronto para download",
    "failed": "Falhou",
    "expired": "Expirada",
}
ERROR_MESSAGES = {
    "too_large": "A exportação excedeu o limite de tamanho.",
    "verification_failed": "Não foi possível verificar a integridade do arquivo.",
    "storage_error": "Não foi possível armazenar o arquivo de exportação.",
    "generation_failed": "Não foi possível gerar a exportação.",
    "file_missing": "O arquivo de exportação não está mais disponível.",
}
LIMITATIONS = [
    "Senhas, hashes de senha, tokens, cookies, sessões e chaves secretas não são exportados.",
    "Dados internos de infraestrutura, backups, caixa de e-mail, auditoria administrativa e evidências de denúncias não fazem parte do pacote.",
    "Mensagens privadas incluem apenas as enviadas ou recebidas pela conta exportada, com identificação mínima dos participantes.",
    "Mensagens de sala incluem apenas as escritas pela própria conta; mensagens de outros participantes não são exportadas.",
    "O Re:Art não possui relação persistente de seguidores/seguindo; por isso não existem arquivos followers.json ou following.json.",
    "O perfil não possui campo de biografia nesta versão; o campo biography é exportado como nulo.",
    "Preferências de notificações não são armazenadas nesta versão; apenas a paleta de cores e as configurações de privacidade existentes são exportadas.",
    "Replays são exportados apenas quando a própria conta é autora (artista da rodada); palavras ocultas e tokens de link compartilhado não são incluídos. Replays interrompidos aparecem marcados como interrupted.",
    "As páginas HTML são estáticas e funcionam offline; recursos dinâmicos do portal, como curtidas, comentários de terceiros e navegação autenticada, não são reproduzidos.",
    "O ZIP pronto fica disponível por 24 horas e depois é removido; apenas metadados mínimos da solicitação permanecem no histórico.",
]


class ExportError(Exception):
    code = "generation_failed"


class ExportTooLarge(ExportError):
    code = "too_large"


class ExportVerificationError(ExportError):
    code = "verification_failed"


def iso(stamp):
    if stamp is None:
        return None
    return datetime.fromtimestamp(stamp / 1000, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _as_datetime(stamp):
    if stamp is None:
        return None
    if isinstance(stamp, str):
        try:
            moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone.utc)
            return moment.astimezone(timezone.utc)
        except ValueError:
            return None
    return datetime.fromtimestamp(stamp / 1000, timezone.utc)


def date_text(stamp):
    moment = _as_datetime(stamp)
    if moment is None:
        return "—" if stamp is None else str(stamp)
    return moment.strftime("%d/%m/%Y %H:%M UTC")


def short_date(stamp):
    moment = _as_datetime(stamp)
    if moment is None:
        return "—" if stamp is None else str(stamp)
    return moment.strftime("%d/%m/%Y")


def epoch_or_none(value):
    if value is None:
        return None
    try:
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)
    except (ValueError, AttributeError):
        return value


def _export_root(service):
    root = private_path(service.settings.db.parent / "exports")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def _chmod(path, mode):
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _safe_rel(rel):
    value = PurePosixPath(rel)
    if value.is_absolute() or ".." in value.parts or not value.parts:
        raise ExportVerificationError("Caminho inválido no pacote")
    return value


def _file_path(root, uid, export_id):
    base = root.resolve()
    path = (base / f"u{int(uid)}" / f"e{int(export_id)}.zip").resolve()
    if base not in path.parents:
        raise ExportVerificationError("Caminho de exportação inválido")
    return path


def _download_name(requested_at):
    day = datetime.fromtimestamp(requested_at / 1000, timezone.utc).strftime("%Y-%m-%d")
    return f"reart-export-{day}.zip"


def _remove_file(root, uid, export_id):
    try:
        path = _file_path(root, uid, export_id)
    except Exception:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        parent = path.parent
        if parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass


def _clean_tmp(root):
    tmp = root / "tmp"
    if not tmp.is_dir():
        return
    for item in list(tmp.iterdir()):
        try:
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            else:
                item.unlink(missing_ok=True)
        except OSError:
            pass


class ExportBuilder:
    def __init__(self, root_dir):
        self.root = root_dir
        self.files = []
        self.total = 0

    def _prepare(self, rel):
        path_rel = _safe_rel(rel)
        if len(self.files) >= MAX_FILES:
            raise ExportTooLarge("Limite de arquivos excedido")
        target = self.root.joinpath(*path_rel.parts)
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        return path_rel, target

    def _count(self, amount):
        if self.total + amount > MAX_SOURCE_BYTES:
            raise ExportTooLarge("Limite de dados excedido")
        self.total += amount

    def write_bytes(self, rel, data):
        path_rel, target = self._prepare(rel)
        self._count(len(data))
        target.write_bytes(data)
        _chmod(target, 0o600)
        self.files.append(str(path_rel))

    def write_text(self, rel, text):
        self.write_bytes(rel, text.encode("utf8"))

    def write_json(self, rel, obj):
        self.write_text(rel, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")

    def write_chunks(self, rel, chunks):
        path_rel, target = self._prepare(rel)
        written = 0
        with open(target, "wb") as handle:
            for chunk in chunks:
                data = chunk.encode("utf8") if isinstance(chunk, str) else chunk
                written += len(data)
                if self.total + written > MAX_SOURCE_BYTES:
                    raise ExportTooLarge("Limite de dados excedido")
                handle.write(data)
        self.total += written
        _chmod(target, 0o600)
        self.files.append(str(path_rel))


PROFILE_CSS = """:root{--din:"PF DIN Text Cond Pro","Arial Narrow","Liberation Sans Narrow",Arial,sans-serif}
*{box-sizing:border-box}body{margin:0;font:14px/1.55 Arial,sans-serif;color:#333;background:#e8e8e8 radial-gradient(#0000000a .7px,transparent .9px) 0 0/4px 4px}
a{color:#0069a7;text-decoration:none}a:hover{text-decoration:underline}
.top{background:linear-gradient(#1499dd,#0074bb 50%,#0064a5 51%,#007bbe);color:#fff;padding:16px 20px;border-bottom:1px solid #00528a}
.top h1{margin:0;font:bold 26px var(--din);text-transform:uppercase;letter-spacing:.3px;text-shadow:0 1px #004276}
.wrap{width:min(900px,100%);margin:0 auto;padding:20px 16px 28px}
.card{background:linear-gradient(#fff,#f7f7f7);border:1px solid #acacac;border-radius:8px;box-shadow:0 2px 3px #0003;padding:18px;margin-bottom:14px}
.profile-head{display:flex;gap:16px;align-items:flex-start;flex-wrap:wrap}
.avatar{width:112px;height:112px;object-fit:cover;border:3px solid #fff;border-radius:5px;box-shadow:0 1px 4px #777;background:#fff}
.no-avatar{width:112px;height:112px;display:flex;align-items:center;justify-content:center;border:3px solid #fff;border-radius:5px;box-shadow:0 1px 4px #777;background:#dce8ef;color:#00528a;font:bold 34px var(--din)}
h2{font:bold 19px var(--din);color:#0069a7;text-transform:uppercase;border-bottom:1px dotted #aaa;padding-bottom:5px;margin:0 0 10px}
h3{margin:14px 0 6px;font-size:15px;color:#00528a}
.muted{color:#666;font-size:12px}.stats{font-weight:bold;color:#004c86}
.gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:12px}
.art{border:1px solid #bbb;border-radius:5px;background:#fff;padding:8px;text-align:center}
.art img{display:block;width:100%;height:auto;border:1px solid #aaa;background:#fff}
.art b{display:block;margin:7px 0 2px;font:bold 15px var(--din);color:#00528a;text-transform:uppercase}
.art small{color:#666}
.ach-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:8px}
.ach{border:1px solid #d9a12b;background:linear-gradient(#fff,#fff5d8);border-radius:5px;padding:8px}
.ach b{display:block;color:#00528a}
ul{padding-left:22px}li{margin:4px 0}
.notice{border:1px dotted #999;background:#fff;padding:10px 12px;border-radius:4px;margin-top:10px}
.footer{text-align:center;color:#555;font-size:12px;margin-top:18px}
@media(max-width:520px){.wrap{padding:12px}.card{padding:12px}.gallery{grid-template-columns:1fr 1fr}}
"""

GALLERY_CSS = """:root{--din:"PF DIN Text Cond Pro","Arial Narrow","Liberation Sans Narrow",Arial,sans-serif}
*{box-sizing:border-box}body{margin:0;font:14px/1.55 Arial,sans-serif;color:#333;background:#e8e8e8 radial-gradient(#0000000a .7px,transparent .9px) 0 0/4px 4px}
a{color:#0069a7;text-decoration:none}a:hover{text-decoration:underline}
.top{background:linear-gradient(#1499dd,#0074bb 50%,#0064a5 51%,#007bbe);color:#fff;padding:16px 20px;border-bottom:1px solid #00528a}
.top h1{margin:0;font:bold 26px var(--din);text-transform:uppercase;letter-spacing:.3px;text-shadow:0 1px #004276}
.wrap{width:min(1000px,100%);margin:0 auto;padding:20px 16px 28px}
.card{background:linear-gradient(#fff,#f7f7f7);border:1px solid #acacac;border-radius:8px;box-shadow:0 2px 3px #0003;padding:16px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:14px}
figure{margin:0;background:#fff;border:1px solid #bbb;border-radius:5px;padding:8px;text-align:center}
figure img{display:block;width:100%;height:auto;border:1px solid #aaa;background:#fff}
figcaption{margin-top:7px}figcaption b{display:block;font:bold 16px var(--din);color:#00528a;text-transform:uppercase}
figcaption small{color:#666}.top nav{margin-top:6px;font:bold 13px var(--din);text-transform:uppercase}
.top nav a{color:#fff;margin-right:12px}.footer{text-align:center;color:#555;font-size:12px;margin-top:18px}
@media(max-width:520px){.wrap{padding:12px}.grid{grid-template-columns:1fr 1fr}}
"""

README_CSS = """:root{--din:"PF DIN Text Cond Pro","Arial Narrow","Liberation Sans Narrow",Arial,sans-serif}
*{box-sizing:border-box}body{margin:0;font:14px/1.6 Arial,sans-serif;color:#333;background:#e8e8e8}
a{color:#0069a7;text-decoration:none}a:hover{text-decoration:underline}
.top{background:linear-gradient(#1499dd,#0074bb 50%,#0064a5 51%,#007bbe);color:#fff;padding:18px 20px;border-bottom:1px solid #00528a}
.top h1{margin:0;font:bold 26px var(--din);text-transform:uppercase;text-shadow:0 1px #004276}
.wrap{width:min(920px,100%);margin:0 auto;padding:20px 16px 30px}
.card{background:#fff;border:1px solid #acacac;border-radius:8px;box-shadow:0 2px 3px #0003;padding:16px 18px;margin-bottom:14px}
h2{font:bold 19px var(--din);color:#0069a7;text-transform:uppercase;border-bottom:1px dotted #aaa;padding-bottom:5px;margin:0 0 10px}
code{background:#eef3f7;border:1px solid #cddbe5;border-radius:3px;padding:1px 4px}
table{border-collapse:collapse;width:100%}th,td{border-bottom:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}th{background:#f1f6f9;color:#00528a}
ul{padding-left:22px}li{margin:4px 0}.notice{border:1px dotted #999;background:#fff8e4;padding:10px 12px;border-radius:4px}
@media(max-width:520px){.wrap{padding:12px}.card{padding:12px}}
"""


def _esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def _points(stamp):
    return short_date(stamp)


def _profile_html(profile_data, posts, drawings, avatar_name):
    nick = _esc(profile_data["nick"])
    name = _esc(profile_data.get("name") or profile_data["nick"])
    avatar = (f'<img class="avatar" src="assets/{_esc(avatar_name)}" alt="Avatar de {nick}">'
              if avatar_name else f'<div class="no-avatar">{_esc(profile_data["nick"][:1].upper())}</div>')
    stats = profile_data["statistics"]
    history = profile_data.get("recentGames") or []
    achievements = profile_data.get("achievements") or []
    history_html = "".join(
        f"<li>{_esc(date_text(item.get('endedAt')))} — {_esc(item.get('roomName') or 'Sala')} — "
        f"{_esc(item.get('points', 0))} pontos"
        f"{' — Classificada' if item.get('ranked') else ' — Fora do ranking'}"
        f"{' — Venceu' if item.get('victory') else ''}</li>" for item in history
    ) or "<li>Sem partidas registradas.</li>"
    if posts:
        cards = []
        for item in posts:
            image = item.get("drawingImage")
            asset = image or ""
            if asset:
                image_html = f'<a href="../drawings/{_esc(asset)}"><img src="../drawings/{_esc(asset)}" alt="{_esc(item.get("title") or "Desenho")}" loading="lazy"></a>'
            else:
                image_html = '<p class="muted">Imagem indisponível.</p>'
            cards.append(
                f'<article class="art">{image_html}<b>{_esc(item.get("title") or "Sem título")}</b>'
                f'<small>Publicado em {_esc(date_text(item.get("publishedAt")))} · '
                f'{_esc(item.get("likes", 0))} curtida(s)</small></article>'
            )
        posts_html = f'<div class="gallery">{"".join(cards)}</div>'
        gallery_link = '<p><a href="../drawings/index.html">Abrir galeria completa de desenhos</a></p>' if drawings else ""
    else:
        posts_html = '<p class="muted">Nenhuma publicação visível no momento.</p>'
        gallery_link = '<p><a href="../drawings/index.html">Abrir galeria de desenhos</a></p>' if drawings else ""
    ach_html = "".join(
        f'<div class="ach"><b>{_esc(item.get("title"))}</b><span>{_esc(item.get("description"))}</span>'
        f'<br><small>Desbloqueada em {_esc(date_text(item.get("unlockedAt")))}</small></div>'
        for item in achievements
    ) or '<p class="muted">Nenhuma conquista desbloqueada.</p>'
    created = profile_data.get("createdAt")
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{nick} — perfil exportado — Re:Art</title><link rel="stylesheet" href="assets/profile.css"></head>
<body><header class="top"><div class="wrap" style="padding:0"><h1>{nick}</h1></div></header>
<main class="wrap">
<section class="card"><div class="profile-head">{avatar}<div>
<h2 style="border:0;padding:0;margin:0 0 4px">{nick}</h2>
<p style="margin:0 0 4px"><b>{name}</b></p>
<p class="muted" style="margin:0 0 6px">Desde {_esc(date_text(created))}</p>
<p class="stats" style="margin:0">{_esc(stats["points"])} pontos · {_esc(stats["wins"])} vitórias · {_esc(stats["games"])} partidas classificadas</p>
<p class="muted" style="margin:6px 0 0">Versão estática exportada do perfil público.</p>
</div></div></section>
<section class="card"><h2>Últimas partidas</h2><ul>{history_html}</ul></section>
<section class="card"><h2>Publicações e desenhos</h2>{posts_html}{gallery_link}</section>
<section class="card"><h2>Conquistas</h2><div class="ach-grid">{ach_html}</div></section>
<p class="footer">Arquivo offline do Re:Art. Este perfil foi gerado no momento da exportação e não busca dados da internet.</p>
</main></body></html>
"""


def _gallery_html(nick, drawings, exported_at):
    if not drawings:
        content = '<p class="muted">Nenhum desenho armazenado para esta conta no momento da exportação.</p>'
    else:
        cards = []
        for item in drawings:
            image = item.get("image")
            if image:
                img_html = f'<a href="{_esc(image)}"><img src="{_esc(image)}" alt="{_esc(item.get("title") or "Desenho")}" loading="lazy"></a>'
            else:
                img_html = '<p class="muted">PNG indisponível.</p>'
            title = item.get("title") or ("Desenho de partida" if item.get("round") is not None else "Desenho livre")
            meta = [f"#{item['id']}", f"Criado em {date_text(item.get('createdAt'))}"]
            if item.get("inTrash"):
                meta.append("Na lixeira")
            if item.get("postState") and item.get("postState") != "visible":
                meta.append(f"Publicação: {item.get('postState')}")
            cards.append(
                f'<figure>{img_html}<figcaption><b>{_esc(title)}</b>'
                f'<small>{" · ".join(_esc(x) for x in meta)}</small></figcaption></figure>'
            )
        content = f'<div class="grid">{"".join(cards)}</div>'
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Desenhos de {_esc(nick)} — Re:Art</title><style>{GALLERY_CSS}</style></head>
<body><header class="top"><div class="wrap" style="padding:0"><h1>Desenhos de {_esc(nick)}</h1>
<nav><a href="../profile/index.html">Perfil</a><a href="../README.html">Ajuda do pacote</a><a href="drawings.json">Dados JSON</a></nav></div></header>
<main class="wrap"><section class="card"><p class="muted">Exportado em {_esc(date_text(exported_at))}. Clique em uma imagem para abri-la no tamanho original.</p>{content}</section>
<p class="footer">Galeria estática offline do Re:Art.</p></main></body></html>
"""


def _readme_html(nick, exported_at, category_rows, limitations):
    rows = "".join(
        f"<tr><td><b>{_esc(name)}</b></td><td>{_esc(records)}</td><td>{_esc(description)}</td></tr>"
        for name, records, description in category_rows
    )
    limits = "".join(f"<li>{_esc(item)}</li>" for item in limitations)
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Exportação de dados — Re:Art</title><style>{README_CSS}</style></head>
<body><header class="top"><div class="wrap" style="padding:0"><h1>Exportação de dados — Re:Art</h1></div></header>
<main class="wrap">
<section class="card"><h2>Seu pacote</h2>
<p>Este pacote foi gerado para <b>{_esc(nick)}</b> em <b>{_esc(date_text(exported_at))}</b> (horários em UTC).</p>
<p>Abra <a href="profile/index.html">profile/index.html</a> para ver o perfil estático e <a href="drawings/index.html">drawings/index.html</a> para navegar pela galeria de desenhos. Tudo funciona sem internet e sem login.</p>
<p class="notice">O arquivo contém informações pessoais. Guarde-o com cuidado e não o compartilhe sem necessidade. O ZIP pronto é removido pelo servidor após 24 horas.</p></section>
<section class="card"><h2>Conteúdo incluído</h2><table><thead><tr><th>Categoria</th><th>Registros</th><th>Arquivos e descrição</th></tr></thead><tbody>{rows}</tbody></table></section>
<section class="card"><h2>Arquivos principais</h2><ul>
<li><a href="account/account.json">account/account.json</a> — dados da conta e do perfil;</li>
<li><a href="account/privacy-settings.json">account/privacy-settings.json</a> e <a href="account/preferences.json">account/preferences.json</a> — privacidade e preferências disponíveis;</li>
<li><a href="profile/index.html">profile/index.html</a> — versão offline do perfil;</li>
<li><a href="drawings/index.html">drawings/index.html</a> e <a href="drawings/drawings.json">drawings/drawings.json</a> — galeria, PNGs e operações originais;</li>
<li><a href="posts/posts.json">posts/posts.json</a> e <a href="comments/comments.json">comments/comments.json</a> — publicações e comentários próprios;</li>
<li><a href="messages/direct-messages.json">messages/direct-messages.json</a> e <a href="messages/room-messages.json">messages/room-messages.json</a> — mensagens da própria conta;</li>
<li><a href="friendships/friends.json">friendships/friends.json</a> — amizades e solicitações;</li>
<li><a href="achievements/achievements.json">achievements/achievements.json</a> e <a href="achievements/seasons.json">achievements/seasons.json</a> — conquistas e temporadas;</li>
<li><a href="replays/replays.json">replays/replays.json</a> — replays autorais;</li>
<li><a href="manifest.json">manifest.json</a>, <a href="metadata/export-info.json">metadata/export-info.json</a> e <a href="metadata/checksums.json">metadata/checksums.json</a> — estrutura, versão e integridade.</li>
</ul></section>
<section class="card"><h2>Integridade</h2><p>Os arquivos do pacote têm SHA-256 registrado em <code>metadata/checksums.json</code>, exceto o próprio arquivo de checksums. O manifest.json também lista todos os arquivos incluídos.</p></section>
<section class="card"><h2>Limitações e privacidade</h2><ul>{limits}</ul></section>
</main></body></html>
"""


def _readme_txt(nick, exported_at, category_rows, limitations):
    lines = [
        "Re:Art — Exportação de dados pessoais",
        "=" * 42,
        f"Conta: {nick}",
        f"Gerado em: {date_text(exported_at)} (UTC)",
        f"Versão do formato: {FORMAT_VERSION}",
        "",
        "COMO ABRIR",
        "----------",
        "Abra profile/index.html para ver o perfil estático e drawings/index.html",
        "para navegar pela galeria de desenhos. As páginas são locais e funcionam offline.",
        "O arquivo contém informações pessoais; guarde-o com cuidado.",
        "O ZIP pronto é removido pelo servidor após 24 horas.",
        "",
        "CONTEÚDO INCLUÍDO",
        "-----------------",
    ]
    for name, records, description in category_rows:
        lines.append(f"- {name}: {records} registro(s) — {description}")
    lines += [
        "",
        "ARQUIVOS PRINCIPAIS",
        "-------------------",
        "account/account.json, account/profile.json, account/privacy-settings.json, account/preferences.json, account/account-history.json",
        "profile/index.html, profile/profile.json e profile/assets/",
        "drawings/index.html, drawings/drawings.json e drawings/drawing-XXXX.png",
        "posts/posts.json, posts/assets/ e comments/comments.json",
        "messages/direct-messages.json e messages/room-messages.json",
        "friendships/friends.json (e blocked.json, se houver bloqueios)",
        "achievements/achievements.json e achievements/seasons.json",
        "replays/replays.json e replays/replay-XXXX.json",
        "README.html, README.txt, manifest.json, metadata/export-info.json e metadata/checksums.json",
        "",
        "INTEGRIDADE",
        "-----------",
        "metadata/checksums.json contém SHA-256 e tamanho dos arquivos exportados,",
        "exceto o próprio checksums.json. manifest.json lista os arquivos e categorias.",
        "",
        "LIMITAÇÕES E PRIVACIDADE",
        "------------------------",
    ]
    lines += [f"- {item}" for item in LIMITATIONS]
    lines.append("")
    return "\n".join(lines)


def _safe_payload(payload):
    try:
        value = json.loads(payload) if isinstance(payload, str) else payload
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _build_export_sync(root, db_path, uid, export_id, requested_at, progress, snapshot_ready=None):
    """Executa em thread dedicada; lê um snapshot consistente em modo ro."""
    root = Path(root)
    tmp_root = root / "tmp"
    tmp_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    build_dir = Path(tempfile.mkdtemp(prefix=f"e{export_id}-", dir=tmp_root))
    _chmod(build_dir, 0o700)
    builder = ExportBuilder(build_dir)
    category_counts = {}
    category_files = {}
    category_desc = {}
    temp_zip = None
    try:
        progress(5, "preparing")
        with closing(connect(Path(db_path), True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            try:
                # A primeira leitura fixa o snapshot WAL desta exportação.
                db.execute("SELECT 1 FROM users WHERE id=?", (uid,)).fetchone()
                if snapshot_ready:
                    snapshot_ready()
                user = db.execute("""SELECT u.id,p.nick,p.createdAt principalCreatedAt,u.name,u.email,u.role,u.status,
                        u.acceptedAt,u.policyVersion,u.verifiedAt,u.until,u.revision
                    FROM users u JOIN principals p ON p.id=u.id WHERE u.id=?""", (uid,)).fetchone()
                if not user:
                    raise ExportError("Conta indisponível para exportação.")
                avatar_row = db.execute("SELECT avatar FROM users WHERE id=?", (uid,)).fetchone()
                avatar = avatar_row[0] if avatar_row else None
                progress(10, "collecting")

                def add_count(category, amount=1, description=""):
                    category_counts[category] = category_counts.get(category, 0) + amount
                    if description:
                        category_desc[category] = description

                def note_file(category, rel):
                    category_files.setdefault(category, set()).add(str(rel))

                account = {
                    "id": user["id"],
                    "nick": user["nick"],
                    "name": user["name"],
                    "email": user["email"],
                    "role": user["role"],
                    "status": user["status"],
                    "createdAt": iso(user["principalCreatedAt"]),
                    "acceptedAt": iso(user["acceptedAt"]),
                    "policyVersion": user["policyVersion"],
                    "verifiedAt": iso(user["verifiedAt"]),
                    "suspendedUntil": iso(user["until"]),
                    "revision": user["revision"],
                }
                rel = "account/account.json"
                builder.write_json(rel, account)
                note_file("account", rel)
                add_count("account", 1, "Conta, cadastro e situação")

                stats = db.execute("""WITH points AS (
                        SELECT game,principal,sum(points) amount FROM scores GROUP BY game,principal
                    )
                    SELECT coalesce(sum(coalesce(points.amount,0)),0) points,
                        coalesce(sum(CASE WHEN g.winner=gp.principal THEN 1 ELSE 0 END),0) wins,
                        count(*) games
                    FROM game_players gp JOIN games g ON g.id=gp.game
                    LEFT JOIN points ON points.game=g.id AND points.principal=gp.principal
                    WHERE gp.principal=? AND g.state='finished' AND g.rankedCategory IS NOT NULL
                      AND gp.abandonedAt IS NULL""", (uid,)).fetchone()
                stats = {"points": stats["points"], "wins": stats["wins"], "games": stats["games"]}

                history_rows = db.execute("""WITH points AS (
                        SELECT game,principal,sum(points) amount FROM scores GROUP BY game,principal
                    )
                    SELECT g.id,g.state,g.startedAt,g.endedAt,g.winner=gp.principal victory,
                        coalesce(json_extract(g.config,'$.name'),r.name) roomName,
                        coalesce(json_extract(g.config,'$.visibility'),r.visibility) roomVisibility,
                        g.rankedCategory IS NOT NULL AND gp.abandonedAt IS NULL ranked,
                        gp.abandonedAt,coalesce(points.amount,0) points
                    FROM game_players gp JOIN games g ON g.id=gp.game JOIN rooms r ON r.id=g.room
                    LEFT JOIN points ON points.game=g.id AND points.principal=gp.principal
                    WHERE gp.principal=? AND g.state IN ('finished','interrupted')
                    ORDER BY coalesce(g.endedAt,g.startedAt) DESC,g.id DESC""", (uid,)).fetchall()
                history = [{
                    "gameId": row["id"], "state": row["state"],
                    "startedAt": iso(row["startedAt"]), "endedAt": iso(row["endedAt"]),
                    "roomName": row["roomName"], "roomVisibility": row["roomVisibility"],
                    "victory": bool(row["victory"]), "ranked": bool(row["ranked"]),
                    "abandonedAt": iso(row["abandonedAt"]), "points": row["points"],
                } for row in history_rows]
                rooms_created = [{
                    "id": row["id"], "name": row["name"], "visibility": row["visibility"],
                    "createdAt": iso(row["createdAt"]), "archivedAt": iso(row["archivedAt"]),
                } for row in db.execute("""SELECT id,name,visibility,createdAt,archivedAt
                    FROM rooms WHERE owner=? ORDER BY createdAt,id""", (uid,)).fetchall()]
                rel = "account/account-history.json"
                builder.write_json(rel, {"exportedAt": iso(requested_at), "games": history,
                                         "createdRooms": rooms_created})
                note_file("account", rel)
                add_count("accountHistory", len(history), "Histórico de partidas e salas criadas")

                privacy_row = db.execute("""SELECT showOnline,showRoom,friendRequests,directMessages,
                        showActivity,showPosts,updatedAt FROM user_privacy WHERE user=?""", (uid,)).fetchone()
                privacy = {
                    "showOnline": bool(privacy_row["showOnline"]) if privacy_row else True,
                    "showRoom": bool(privacy_row["showRoom"]) if privacy_row else True,
                    "friendRequests": privacy_row["friendRequests"] if privacy_row else "everyone",
                    "directMessages": privacy_row["directMessages"] if privacy_row else "everyone",
                    "showActivity": bool(privacy_row["showActivity"]) if privacy_row else True,
                    "showPosts": bool(privacy_row["showPosts"]) if privacy_row else True,
                    "updatedAt": iso(privacy_row["updatedAt"]) if privacy_row else None,
                }
                rel = "account/privacy-settings.json"
                builder.write_json(rel, privacy)
                note_file("account", rel)
                add_count("privacy", 1, "Configurações de privacidade")

                palette_row = db.execute("SELECT colors,updatedAt FROM user_palettes WHERE user=?", (uid,)).fetchone()
                try:
                    palette = json.loads(palette_row["colors"]) if palette_row else []
                except (TypeError, ValueError):
                    palette = []
                if not isinstance(palette, list):
                    palette = []
                rel = "account/preferences.json"
                builder.write_json(rel, {"paletteColors": palette,
                                         "paletteUpdatedAt": iso(palette_row["updatedAt"]) if palette_row else None})
                note_file("account", rel)
                add_count("preferences", 1, "Preferências de interface disponíveis (paleta)")

                achievements_rows = db.execute("""SELECT a.code,a.category,a.title,a.description,a.metric,
                        a.threshold,ua.unlockedAt FROM user_achievements ua
                    JOIN achievements a ON a.id=ua.achievement
                    WHERE ua.user=? AND a.active=1 ORDER BY ua.unlockedAt DESC,a.sortOrder,a.id""",
                                               (uid,)).fetchall()
                achievements = [{
                    "code": row["code"], "category": row["category"], "title": row["title"],
                    "description": row["description"], "metric": row["metric"],
                    "threshold": row["threshold"], "unlockedAt": iso(row["unlockedAt"]),
                } for row in achievements_rows]
                rel = "achievements/achievements.json"
                builder.write_json(rel, {"exportedAt": iso(requested_at), "unlocked": achievements,
                                         "totalUnlocked": len(achievements)})
                note_file("achievements", rel)
                add_count("achievements", len(achievements), "Conquistas desbloqueadas")

                # Participação em temporadas/rankings: apenas partidas classificadas finalizadas.
                participation = []
                seasons_rows = db.execute("""SELECT id,kind,key,startsAt,endsAt,state,closedAt
                    FROM seasons ORDER BY startsAt DESC,id DESC""").fetchall()
                for season in seasons_rows:
                    start, end = season["startsAt"], season["endsAt"]
                    mine = db.execute("""WITH totals AS (
                            SELECT gp.principal,
                                coalesce(sum(s.points),0) points,
                                sum(CASE WHEN g.winner=gp.principal THEN 1 ELSE 0 END) wins,
                                count(DISTINCT g.id) games
                            FROM game_players gp JOIN games g ON g.id=gp.game
                            JOIN users u ON u.id=gp.principal
                            LEFT JOIN scores s ON s.game=g.id AND s.principal=gp.principal
                            WHERE g.state='finished' AND g.rankedCategory IS NOT NULL
                              AND g.endedAt>=? AND g.endedAt<? AND gp.abandonedAt IS NULL
                              AND u.status='active'
                            GROUP BY gp.principal
                        ), ranked AS (
                            SELECT principal,points,wins,games,
                                RANK() OVER (ORDER BY points DESC) position FROM totals
                        )
                        SELECT position,points,wins,games FROM ranked WHERE principal=?""",
                                         (start, end, uid)).fetchone()
                    if mine and mine["games"]:
                        participation.append({
                            "season": {"id": season["id"], "kind": season["kind"], "key": season["key"],
                                       "startsAt": iso(start), "endsAt": iso(end), "state": season["state"],
                                       "closedAt": iso(season["closedAt"])},
                            "position": mine["position"], "points": mine["points"],
                            "wins": mine["wins"], "games": mine["games"],
                        })
                rel = "achievements/seasons.json"
                builder.write_json(rel, {"exportedAt": iso(requested_at),
                                         "participations": participation,
                                         "rules": "Somente partidas finalizadas, classificadas e não abandonadas contam; posição por RANK() de pontos."})
                note_file("achievements", rel)
                add_count("seasons", len(participation), "Participação em temporadas e rankings")

                profile_data = {
                    "id": uid, "nick": user["nick"], "name": user["name"],
                    "biography": None, "createdAt": iso(user["principalCreatedAt"]),
                    "avatar": "assets/avatar.png" if avatar else None,
                    "statistics": stats,
                    "recentGames": history[:10],
                    "achievements": achievements,
                }

                profile_css_rel = "profile/assets/profile.css"
                builder.write_text(profile_css_rel, PROFILE_CSS)
                note_file("profile", profile_css_rel)
                if avatar:
                    rel = "profile/assets/avatar.png"
                    builder.write_bytes(rel, avatar)
                    note_file("profile", rel)

                # Publicações (todas as do autor; a página pública usa apenas as visíveis).
                post_rows = db.execute("""SELECT p.id,p.drawing,p.title,p.state,p.publishedAt,p.updatedAt,
                        (SELECT count(*) FROM post_likes l WHERE l.post=p.id) likes,
                        EXISTS(SELECT 1 FROM post_likes l WHERE l.post=p.id AND l.user=?) liked,
                        (SELECT count(*) FROM comments cm WHERE cm.post=p.id AND cm.removedAt IS NULL) comments
                    FROM mural_posts p JOIN drawings d ON d.id=p.drawing
                    WHERE d.author=? ORDER BY p.publishedAt DESC,p.id DESC""", (uid, uid)).fetchall()
                post_by_drawing = {row["drawing"]: row for row in post_rows}

                progress(20, "rendering")
                drawing_summaries = []
                drawing_files = {}
                drawing_meta_list = []
                cursor = db.execute("""SELECT d.id,d.round,d.operations,d.createdAt,d.updatedAt,d.removedAt
                    FROM drawings d WHERE d.author=? AND d.purgedAt IS NULL ORDER BY d.id""", (uid,))
                def drawing_chunks():
                    yield '{\n  "exportedAt": ' + json.dumps(iso(requested_at)) + ',\n  "drawings": [\n'
                    index = 0
                    first = True
                    while True:
                        rows = cursor.fetchmany(8)
                        if not rows:
                            break
                        for row in rows:
                            index += 1
                            try:
                                operations = json.loads(row["operations"])
                            except (TypeError, ValueError):
                                operations = []
                            png_name = None
                            try:
                                png_data = render_png(operations)
                                png_name = f"drawing-{index:04d}.png"
                                rel_png = f"drawings/{png_name}"
                                builder.write_bytes(rel_png, png_data)
                                note_file("drawings", rel_png)
                                drawing_files[row["id"]] = png_name
                            except Exception as exc:
                                log("export_drawing_render_failed", export=export_id,
                                    drawing=row["id"], kind=type(exc).__name__)
                            post = post_by_drawing.get(row["id"])
                            meta = {
                                "id": row["id"], "createdAt": iso(row["createdAt"]),
                                "updatedAt": iso(row["updatedAt"]),
                                "title": post["title"] if post else None,
                                "description": None,
                                "source": "game" if row["round"] is not None else "practice",
                                "round": row["round"],
                                "post": {"id": post["id"], "state": post["state"]} if post else None,
                                "inTrash": row["removedAt"] is not None,
                                "removedAt": iso(row["removedAt"]),
                                "image": f"drawings/{png_name}" if png_name else None,
                                "dimensions": {"width": 640, "height": 480},
                                "operations": operations,
                            }
                            drawing_summaries.append({
                                "id": row["id"], "title": meta["title"], "createdAt": row["createdAt"],
                                "round": row["round"], "inTrash": meta["inTrash"],
                                "postState": post["state"] if post else None,
                                "image": png_name,
                            })
                            drawing_meta_list.append(meta)
                            yield (",\n" if not first else "") + "    " + json.dumps(meta, ensure_ascii=False, separators=(",", ":"))
                            first = False
                    yield '\n  ],\n  "count": ' + str(index) + '\n}\n'
                builder.write_chunks("drawings/drawings.json", drawing_chunks())
                note_file("drawings", "drawings/drawings.json")
                note_file("drawings", "drawings/index.html")
                builder.write_text("drawings/index.html", _gallery_html(user["nick"], drawing_summaries, requested_at))
                add_count("drawings", len(drawing_summaries), "Desenhos, PNGs e operações originais")
                progress(55, "rendering")

                # Posts e seus assets (cópia do PNG já renderizado).
                posts = []
                for row in post_rows:
                    image = drawing_files.get(row["drawing"])
                    asset = None
                    if image:
                        asset = f"posts/assets/post-{row['id']}.png"
                        source = build_dir / "drawings" / image
                        if source.is_file():
                            builder.write_bytes(asset, source.read_bytes())
                            note_file("posts", asset)
                    posts.append({
                        "id": row["id"], "drawingId": row["drawing"], "title": row["title"],
                        "visibility": row["state"], "publishedAt": iso(row["publishedAt"]),
                        "updatedAt": iso(row["updatedAt"]), "likes": row["likes"],
                        "likedByMe": bool(row["liked"]), "comments": row["comments"],
                        "drawingImage": f"drawings/{image}" if image else None,
                        "asset": asset,
                    })
                rel = "posts/posts.json"
                builder.write_json(rel, {"exportedAt": iso(requested_at), "posts": posts})
                note_file("posts", rel)
                add_count("posts", len(posts), "Publicações e imagens associadas")

                comment_rows = db.execute("""SELECT c.id,c.post,c.body,c.createdAt,c.removedAt,
                        p.title postTitle,p.state postState,a.nick postAuthorNick
                    FROM comments c JOIN mural_posts p ON p.id=c.post
                    JOIN drawings d ON d.id=p.drawing JOIN principals a ON a.id=d.author
                    WHERE c.author=? ORDER BY c.createdAt,c.id""", (uid,)).fetchall()
                comments = [{
                    "id": row["id"], "postId": row["post"], "postTitle": row["postTitle"],
                    "postState": row["postState"], "postAuthorNick": row["postAuthorNick"],
                    "body": row["body"], "createdAt": iso(row["createdAt"]),
                    "removedAt": iso(row["removedAt"]),
                } for row in comment_rows]
                rel = "comments/comments.json"
                builder.write_json(rel, {"exportedAt": iso(requested_at), "comments": comments})
                note_file("comments", rel)
                add_count("comments", len(comments), "Comentários escritos pela conta")
                progress(65, "collecting")

                # Mensagens privadas (enviadas e recebidas pela própria conta).
                dm_count = db.execute("""SELECT count(*) FROM direct_messages
                    WHERE sender=? OR recipient=?""", (uid, uid)).fetchone()[0]
                dm_cursor = db.execute("""SELECT dm.id,dm.sender,dm.recipient,dm.body,dm.createdAt,dm.readAt,
                        sp.nick senderNick,rp.nick recipientNick
                    FROM direct_messages dm
                    JOIN principals sp ON sp.id=dm.sender JOIN principals rp ON rp.id=dm.recipient
                    WHERE dm.sender=? OR dm.recipient=?
                    ORDER BY dm.createdAt ASC,dm.id ASC""", (uid, uid))
                def dm_chunks():
                    yield '{\n  "exportedAt": ' + json.dumps(iso(requested_at)) + ',\n  "messages": [\n'
                    first = True
                    while True:
                        rows = dm_cursor.fetchmany(50)
                        if not rows:
                            break
                        for row in rows:
                            item = {
                                "id": row["id"], "body": row["body"],
                                "createdAt": iso(row["createdAt"]), "readAt": iso(row["readAt"]),
                                "direction": "sent" if row["sender"] == uid else "received",
                                "from": {"id": row["sender"], "nick": row["senderNick"]},
                                "to": {"id": row["recipient"], "nick": row["recipientNick"]},
                            }
                            yield (",\n" if not first else "") + "    " + json.dumps(item, ensure_ascii=False, separators=(",", ":"))
                            first = False
                    yield '\n  ],\n  "count": ' + str(dm_count) + '\n}\n'
                builder.write_chunks("messages/direct-messages.json", dm_chunks())
                note_file("messages", "messages/direct-messages.json")
                add_count("directMessages", dm_count, "Mensagens privadas enviadas e recebidas")

                # Mensagens de sala escritas pela própria conta.
                rm_count = db.execute("SELECT count(*) FROM messages WHERE principal=?", (uid,)).fetchone()[0]
                rm_cursor = db.execute("""SELECT m.id,m.body,m.createdAt,m.removedAt,m.game,
                        r.name roomName,r.visibility roomVisibility
                    FROM messages m JOIN rooms r ON r.id=m.room
                    WHERE m.principal=? ORDER BY m.createdAt,m.id""", (uid,))
                def rm_chunks():
                    yield '{\n  "exportedAt": ' + json.dumps(iso(requested_at)) + ',\n  "messages": [\n'
                    first = True
                    while True:
                        rows = rm_cursor.fetchmany(50)
                        if not rows:
                            break
                        for row in rows:
                            item = {
                                "id": row["id"], "body": row["body"],
                                "createdAt": iso(row["createdAt"]), "removedAt": iso(row["removedAt"]),
                                "room": {"name": row["roomName"], "visibility": row["roomVisibility"]},
                                "gameId": row["game"],
                            }
                            yield (",\n" if not first else "") + "    " + json.dumps(item, ensure_ascii=False, separators=(",", ":"))
                            first = False
                    yield '\n  ],\n  "count": ' + str(rm_count) + '\n}\n'
                builder.write_chunks("messages/room-messages.json", rm_chunks())
                note_file("messages", "messages/room-messages.json")
                add_count("roomMessages", rm_count, "Mensagens de sala escritas pela conta")

                # Amizades: apenas relações da própria conta, com ID e nick mínimos.
                relation_rows = db.execute("""SELECT f.lowUser,f.highUser,f.requester,f.state,f.createdAt,f.updatedAt,
                        p.nick FROM friendships f JOIN principals p ON p.id=
                        CASE WHEN f.lowUser=? THEN f.highUser ELSE f.lowUser END
                    WHERE f.lowUser=? OR f.highUser=?""", (uid, uid, uid)).fetchall()
                friends, incoming, outgoing = [], [], []
                for row in relation_rows:
                    other = row["highUser"] if row["lowUser"] == uid else row["lowUser"]
                    item = {"id": other, "nick": row["nick"], "since": iso(row["updatedAt"]),
                            "requestedAt": iso(row["createdAt"])}
                    if row["state"] == "accepted":
                        friends.append(item)
                    elif row["state"] == "pending":
                        (outgoing if row["requester"] == uid else incoming).append(item)
                friends.sort(key=lambda item: item["nick"].lower())
                incoming.sort(key=lambda item: item["nick"].lower())
                outgoing.sort(key=lambda item: item["nick"].lower())
                rel = "friendships/friends.json"
                builder.write_json(rel, {
                    "exportedAt": iso(requested_at), "friends": friends,
                    "incomingRequests": incoming, "outgoingRequests": outgoing,
                    "limitations": ["Não há relação persistente de seguidores/seguindo nesta versão."],
                })
                note_file("friendships", rel)
                add_count("friendships", len(friends) + len(incoming) + len(outgoing),
                          "Amizades e solicitações (sem seguidores/seguindo)")
                block_rows = db.execute("""SELECT b.blocked,b.createdAt,p.nick
                    FROM blocks b JOIN principals p ON p.id=b.blocked
                    WHERE b.blocker=? ORDER BY b.createdAt DESC""", (uid,)).fetchall()
                if block_rows:
                    blocked = [{"id": row["blocked"], "nick": row["nick"],
                                "blockedAt": iso(row["createdAt"])} for row in block_rows]
                    rel = "friendships/blocked.json"
                    builder.write_json(rel, {"exportedAt": iso(requested_at), "blocked": blocked})
                    note_file("friendships", rel)
                    add_count("friendships", len(blocked), "Bloqueios realizados pela conta")

                # Replays autorais: sem palavra oculta, answerKey ou token de compartilhamento.
                replay_rows = db.execute("""SELECT r.id,r.round,r.game,r.visibility,r.state,r.durationMs,
                        r.eventCount,r.createdAt,r.updatedAt,r.shareKey IS NOT NULL shared,
                        gr.ordinal,coalesce(json_extract(g.config,'$.name'),rooms.name) roomName
                    FROM replays r JOIN game_rounds gr ON gr.id=r.round
                    JOIN games g ON g.id=r.game JOIN rooms ON rooms.id=g.room
                    WHERE r.author=? ORDER BY r.createdAt DESC,r.id DESC""", (uid,)).fetchall()
                replay_index = []
                for number, row in enumerate(replay_rows, 1):
                    filename = f"replay-{number:04d}.json"
                    events = []
                    for event in db.execute("""SELECT seq,atMs,kind,payload FROM replay_events
                            WHERE replay=? ORDER BY seq""", (row["id"],)):
                        if event["kind"] not in ("begin", "points", "end", "fill", "shape", "layer",
                                                 "undo", "redo", "clear"):
                            continue
                        events.append({"seq": event["seq"], "atMs": event["atMs"],
                                       "kind": event["kind"], "payload": _safe_payload(event["payload"])})
                    meta = {
                        "id": row["id"], "round": row["round"], "game": row["game"],
                        "ordinal": row["ordinal"], "roomName": row["roomName"],
                        "visibility": row["visibility"], "state": row["state"],
                        "durationMs": row["durationMs"], "eventCount": row["eventCount"],
                        "createdAt": iso(row["createdAt"]), "updatedAt": iso(row["updatedAt"]),
                        "shared": bool(row["shared"]), "file": filename,
                    }
                    rel = f"replays/{filename}"
                    builder.write_json(rel, {"replay": meta, "events": events,
                                             "integrityNote": "Eventos de desenho; palavras ocultas e tokens de compartilhamento foram omitidos."})
                    note_file("replays", rel)
                    replay_index.append(meta)
                rel = "replays/replays.json"
                builder.write_json(rel, {"exportedAt": iso(requested_at), "replays": replay_index})
                note_file("replays", rel)
                add_count("replays", len(replay_index), "Replays autorais (metadados e eventos de desenho)")
                progress(82, "collecting")

                # Perfil estático e JSON público.
                visible_posts = []
                if privacy["showPosts"]:
                    for post in posts:
                        if post["visibility"] == "visible":
                            # Não expor publicações cujo desenho esteja na lixeira.
                            drawing_meta = next((item for item in drawing_meta_list if item["id"] == post["drawingId"]), None)
                            if drawing_meta and drawing_meta["inTrash"]:
                                continue
                            visible_posts.append({**post, "drawingImage": post["drawingImage"] and
                                                  post["drawingImage"].removeprefix("drawings/")})
                profile_data["posts"] = visible_posts
                profile_data["biography"] = None
                profile_data["publicVisibility"] = {
                    "showPosts": privacy["showPosts"], "showActivity": privacy["showActivity"],
                    "showOnline": privacy["showOnline"], "showRoom": privacy["showRoom"],
                }
                rel = "account/profile.json"
                builder.write_json(rel, profile_data)
                note_file("account", rel)
                rel = "profile/profile.json"
                builder.write_json(rel, profile_data)
                note_file("profile", rel)
                rel = "profile/index.html"
                builder.write_text(rel, _profile_html(profile_data, visible_posts, drawing_summaries,
                                                       "avatar.png" if avatar else None))
                note_file("profile", rel)
                add_count("profile", 1, "Página estática e dados públicos do perfil")
                progress(88, "packaging")

            finally:
                try:
                    db.execute("ROLLBACK")
                except sqlite3.Error:
                    pass

        # README e metadados.
        category_rows = [
            ("account", category_counts.get("account", 0), "Dados da conta, perfil, privacidade, preferências e histórico"),
            ("accountHistory", category_counts.get("accountHistory", 0), "Partidas e salas criadas (account/account-history.json)"),
            ("privacy", category_counts.get("privacy", 0), "Configurações de privacidade"),
            ("preferences", category_counts.get("preferences", 0), "Preferências de interface disponíveis (paleta)"),
            ("profile", category_counts.get("profile", 0), "Perfil estático, imagem de avatar e CSS local"),
            ("drawings", category_counts.get("drawings", 0), "Desenhos, operações originais e PNGs"),
            ("posts", category_counts.get("posts", 0), "Publicações e assets"),
            ("comments", category_counts.get("comments", 0), "Comentários próprios"),
            ("directMessages", category_counts.get("directMessages", 0), "Mensagens privadas enviadas/recebidas"),
            ("roomMessages", category_counts.get("roomMessages", 0), "Mensagens de sala próprias"),
            ("friendships", category_counts.get("friendships", 0), "Amizades, solicitações e bloqueios"),
            ("achievements", category_counts.get("achievements", 0), "Conquistas desbloqueadas"),
            ("seasons", category_counts.get("seasons", 0), "Participação em temporadas e rankings"),
            ("replays", category_counts.get("replays", 0), "Replays autorais"),
        ]
        rel = "README.txt"
        builder.write_text(rel, _readme_txt(user["nick"], requested_at, category_rows, LIMITATIONS))
        note_file("documentation", rel)
        rel = "README.html"
        builder.write_text(rel, _readme_html(user["nick"], requested_at, category_rows, LIMITATIONS))
        note_file("documentation", rel)
        rel = "metadata/export-info.json"
        builder.write_json(rel, {
            "formatVersion": FORMAT_VERSION, "exportId": export_id,
            "requestedAt": iso(requested_at), "generatedAt": iso(now()),
            "source": "Re:Art", "account": {"id": uid, "nick": user["nick"]},
            "scope": "Dados pessoais e conteúdos da própria conta no momento da exportação.",
            "includedCategories": [name for name, records, _ in category_rows if records],
            "limitations": LIMITATIONS,
            "checksums": {"algorithm": "SHA-256", "file": "metadata/checksums.json"},
            "retention": {"zipAvailableForHours": 24, "note": "O ZIP é privado e expira após o prazo."},
        })
        note_file("metadata", rel)
        # manifest final (inclui manifest.json e checksums.json na lista de arquivos).
        metadata_files = sorted(category_files.get("metadata", set()) | {"manifest.json", "metadata/checksums.json"})
        metadata_files = sorted(set(metadata_files))
        files_all = sorted(set(builder.files) | {"manifest.json", "metadata/checksums.json"})
        categories = []
        for name, records, description in category_rows:
            files_for = sorted(category_files.get(name, set()))
            if name == "account":
                files_for = sorted(set(files_for) | {"account/account.json", "account/profile.json",
                                                     "account/privacy-settings.json", "account/preferences.json",
                                                     "account/account-history.json"})
            categories.append({"name": name, "records": records, "description": description, "files": files_for})
        categories.append({"name": "documentation", "records": 2, "description": "README HTML e TXT",
                           "files": sorted(category_files.get("documentation", set()))})
        categories.append({"name": "metadata", "records": 3, "description": "Manifesto, informações da exportação e checksums",
                           "files": metadata_files})
        formats = []
        for rel in files_all:
            ext = PurePosixPath(rel).suffix.lower().lstrip(".").upper()
            label = {"HTML": "HTML", "JSON": "JSON", "PNG": "PNG", "TXT": "TXT", "CSS": "CSS"}.get(ext, ext or "OUTRO")
            if label not in formats:
                formats.append(label)
        formats = sorted(formats)
        manifest = {
            "formatVersion": FORMAT_VERSION,
            "generatedBy": "Re:Art",
            "exportedAt": iso(requested_at),
            "finishedAt": iso(now()),
            "account": {"id": uid, "nick": user["nick"]},
            "categories": categories,
            "files": files_all,
            "formats": formats,
            "totals": {"files": len(files_all), "records": sum(r for _, r, _ in category_rows)},
            "privacy": "Arquivo privado com dados pessoais; armazene com cuidado.",
        }
        builder.write_json("manifest.json", manifest)
        # checksums de todos os arquivos, exceto metadata/checksums.json.
        checksums = []
        for rel in sorted(builder.files):
            if rel == "metadata/checksums.json":
                continue
            target = build_dir.joinpath(*_safe_rel(rel).parts)
            digest = hashlib.sha256()
            with open(target, "rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 128), b""):
                    digest.update(chunk)
            checksums.append({"path": rel, "sha256": digest.hexdigest(), "sizeBytes": target.stat().st_size})
        builder.write_json("metadata/checksums.json", {"algorithm": "SHA-256", "generatedAt": iso(now()),
                                                        "files": checksums})

        # Criação e verificação do ZIP.
        progress(93, "packaging")
        temp_zip = tmp_root / f"e{export_id}-{os.getpid()}-{id(builder)}.zip"
        with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for rel in sorted(builder.files):
                archive.write(build_dir.joinpath(*_safe_rel(rel).parts), arcname=rel)
        if temp_zip.stat().st_size > MAX_ZIP_BYTES:
            raise ExportTooLarge("ZIP excedeu o limite")
        progress(96, "verifying")
        expected_checksum_map = {item["path"]: item["sha256"] for item in checksums}
        with zipfile.ZipFile(temp_zip, "r") as archive:
            if archive.testzip() is not None:
                raise ExportVerificationError("Falha no teste do ZIP")
            names = set(archive.namelist())
            if names != set(builder.files):
                raise ExportVerificationError("Arquivos do ZIP não correspondem ao manifesto")
            for rel in sorted(names):
                if rel not in expected_checksum_map:
                    continue
                digest = hashlib.sha256()
                with archive.open(rel) as handle:
                    for chunk in iter(lambda: handle.read(1024 * 128), b""):
                        digest.update(chunk)
                if digest.hexdigest() != expected_checksum_map[rel]:
                    raise ExportVerificationError("Checksum divergente")
            info = json.loads(archive.read("metadata/export-info.json").decode("utf8"))
            if info.get("formatVersion") != FORMAT_VERSION:
                raise ExportVerificationError("Versão do formato inválida")

        final_dir = root / f"u{uid}"
        final_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        _chmod(final_dir, 0o700)
        final_path = _file_path(root, uid, export_id)
        final_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.replace(temp_zip, final_path)
        _chmod(final_path, 0o600)
        temp_zip = None
        progress(99, "verifying")
        return final_path.stat().st_size
    finally:
        if temp_zip:
            try:
                os.unlink(temp_zip)
            except OSError:
                pass
        shutil.rmtree(build_dir, ignore_errors=True)


class ExportManager:
    def __init__(self, service):
        self.service = service
        self.root = _export_root(service)
        self.loop = None
        self.event = None
        self.worker_task = None
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="reart-export")
        self.progress = {}
        self.snapshot_waiters = {}
        self.closing = False

    async def start(self):
        self.loop = asyncio.get_running_loop()
        self.event = asyncio.Event()
        _clean_tmp(self.root)
        stamp = now()
        def recover(db):
            db.execute("""UPDATE data_exports SET status='queued',stage='queued',progress=0,
                startedAt=NULL WHERE status='processing'""")
            return db.execute("SELECT count(*) FROM data_exports WHERE status='queued'").fetchone()[0]
        queued = await self.service.db.write(recover)
        await self.expire_due()
        if queued:
            self.event.set()
        self.worker_task = asyncio.create_task(self._worker())

    async def stop(self):
        self.closing = True
        if self.event:
            self.event.set()
        if self.worker_task:
            self.worker_task.cancel()
            try:
                await self.worker_task
            except (asyncio.CancelledError, Exception):
                pass
        await asyncio.to_thread(self.executor.shutdown, wait=True, cancel_futures=True)

    def wake(self):
        if self.event:
            self.event.set()

    def _set_progress(self, export_id, percent, stage):
        self.progress[export_id] = (max(0, min(100, int(percent))), stage)

    def progress_for(self, export_id):
        return self.progress.get(export_id)

    def register_snapshot_waiter(self, export_id):
        event = asyncio.Event()
        self.snapshot_waiters[export_id] = event
        return event

    def drop_snapshot_waiter(self, export_id):
        self.snapshot_waiters.pop(export_id, None)

    def _signal_snapshot(self, export_id):
        event = self.snapshot_waiters.get(export_id)
        if event is not None:
            event.set()

    def signal_snapshot(self, export_id):
        if self.loop and not self.loop.is_closed():
            try:
                self.loop.call_soon_threadsafe(self._signal_snapshot, export_id)
            except RuntimeError:
                pass

    async def expire_due(self):
        stamp = now()
        def mark(db):
            rows = db.execute("""SELECT id,user FROM data_exports
                WHERE status='ready' AND expiresAt IS NOT NULL AND expiresAt<=?""", (stamp,)).fetchall()
            if rows:
                db.execute("""UPDATE data_exports SET status='expired',stage='expired',progress=100
                    WHERE status='ready' AND expiresAt IS NOT NULL AND expiresAt<=?""", (stamp,))
            return rows
        rows = await self.service.db.write(mark)
        for export_id, uid in rows:
            await asyncio.to_thread(_remove_file, self.root, uid, export_id)

    async def expire_for_user(self, uid):
        stamp = now()
        def mark(db):
            rows = db.execute("""SELECT id FROM data_exports
                WHERE user=? AND status='ready' AND expiresAt IS NOT NULL AND expiresAt<=?""", (uid, stamp)).fetchall()
            if rows:
                db.execute("""UPDATE data_exports SET status='expired',stage='expired',progress=100
                    WHERE user=? AND status='ready' AND expiresAt IS NOT NULL AND expiresAt<=?""", (uid, stamp))
            return rows
        rows = await self.service.db.write(mark)
        for (export_id,) in rows:
            await asyncio.to_thread(_remove_file, self.root, uid, export_id)

    async def _claim(self):
        def claim(db):
            row = db.execute("""SELECT id,user FROM data_exports WHERE status='queued'
                ORDER BY id LIMIT 1""").fetchone()
            if not row:
                return None
            stamp = now()
            db.execute("""UPDATE data_exports SET status='processing',progress=5,stage='preparing',
                startedAt=?,finishedAt=NULL,expiresAt=NULL,sizeBytes=NULL,errorCode=NULL WHERE id=?""",
                       (stamp, row[0]))
            return {"id": row[0], "user": row[1], "startedAt": stamp}
        return await self.service.db.write(claim)

    async def _finish(self, export_id, ok, size=0, code=None):
        stamp = now()
        def update(db):
            if ok:
                db.execute("""UPDATE data_exports SET status='ready',progress=100,stage='ready',
                    finishedAt=?,expiresAt=?,sizeBytes=?,errorCode=NULL WHERE id=?""",
                           (stamp, stamp + EXPORT_TTL_MS, int(size), export_id))
            else:
                db.execute("""UPDATE data_exports SET status='failed',progress=0,stage='failed',
                    finishedAt=?,expiresAt=NULL,sizeBytes=NULL,errorCode=? WHERE id=?""",
                           (stamp, code or "generation_failed", export_id))
        await self.service.db.write(update)

    async def _worker(self):
        while not self.closing:
            try:
                job = await self._claim()
                if not job:
                    await self.expire_due()
                    self.event.clear()
                    try:
                        await asyncio.wait_for(self.event.wait(), timeout=CLEANUP_INTERVAL)
                    except asyncio.TimeoutError:
                        pass
                    continue
                export_id, uid, started = job["id"], job["user"], job["startedAt"]
                def progress(percent, stage, eid=export_id):
                    if self.loop and not self.loop.is_closed():
                        self.loop.call_soon_threadsafe(self._set_progress, eid, percent, stage)
                try:
                    requested_at = await self.service.db.query(
                        "SELECT requestedAt FROM data_exports WHERE id=?", (export_id,))
                    requested_at = requested_at[0][0] if requested_at else started
                    size = await self.loop.run_in_executor(
                        self.executor, _build_export_sync, self.root, self.service.settings.db,
                        uid, export_id, requested_at, progress,
                        lambda eid=export_id: self.signal_snapshot(eid))
                except Exception as exc:
                    code = exc.code if isinstance(exc, ExportError) else (
                        "storage_error" if isinstance(exc, OSError) else "generation_failed")
                    try:
                        await asyncio.to_thread(_remove_file, self.root, uid, export_id)
                    except Exception:
                        pass
                    await self._finish(export_id, False, code=code)
                    log("export_failed", export=export_id, kind=type(exc).__name__, code=code)
                else:
                    await self._finish(export_id, True, size=size)
                    self.progress[export_id] = (100, "ready")
                    log("export_ready", export=export_id, bytes=int(size))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log("export_worker_error", kind=type(exc).__name__)
                await asyncio.sleep(0.5)


def serialize_export(c, row):
    status = row["status"]
    if status == "ready" and row["expiresAt"] is not None and row["expiresAt"] <= now():
        status = "expired"
    progress_value, stage = int(row["progress"] or 0), row["stage"]
    manager = getattr(c.s, "exports", None)
    live = manager.progress_for(row["id"]) if manager else None
    if status in ("queued", "processing") and live:
        progress_value, stage = live
    ready = status == "ready" and row["expiresAt"] is not None and row["expiresAt"] > now()
    failed = status == "failed"
    payload = {
        "id": row["id"], "status": status, "statusLabel": STATUS_LABELS.get(status, status),
        "stage": stage or status, "stageLabel": STAGE_LABELS.get(stage or status, status),
        "progress": progress_value,
        "requestedAt": row["requestedAt"], "startedAt": row["startedAt"],
        "finishedAt": row["finishedAt"], "expiresAt": row["expiresAt"],
        "sizeBytes": row["sizeBytes"] if ready else None,
        "downloadName": _download_name(row["requestedAt"]) if ready else None,
        "downloadUrl": f"/api/v1/exports/{row['id']}/download" if ready else None,
        "error": ERROR_MESSAGES.get(row["errorCode"], ERROR_MESSAGES["generation_failed"]) if failed else None,
        "errorCode": row["errorCode"] if failed else None,
    }
    return payload


@endpoint("GET", "/exports", "user")
async def list_exports(c, d):
    await c.s.exports.expire_for_user(c.uid)
    rows = await c.rows("""SELECT id,user,status,progress,stage,requestedAt,startedAt,finishedAt,
        expiresAt,sizeBytes,errorCode FROM data_exports WHERE user=?
        ORDER BY requestedAt DESC,id DESC LIMIT 11""", c.uid)
    latest = serialize_export(c, rows[0]) if rows else None
    history = [serialize_export(c, row) for row in rows[1:10]]
    return {"latest": latest, "history": history, "retentionHours": EXPORT_TTL_MS // 3600000,
            "maxSizeBytes": MAX_ZIP_BYTES, "requestLimitPerHour": REQUEST_LIMIT_COUNT}


@endpoint("POST", "/exports", "user")
async def request_export(c, d):
    await c.s.exports.expire_for_user(c.uid)
    active = await c.rows("""SELECT id,user,status,progress,stage,requestedAt,startedAt,finishedAt,
        expiresAt,sizeBytes,errorCode FROM data_exports WHERE user=? AND status IN ('queued','processing')
        ORDER BY id DESC LIMIT 1""", c.uid)
    if active:
        return {"export": serialize_export(c, active[0]), "created": False}
    limit(c.s, ("export-request", c.uid), REQUEST_LIMIT_COUNT, REQUEST_LIMIT_WINDOW)
    def create(db):
        row = db.execute("SELECT id FROM data_exports WHERE user=? AND status IN ('queued','processing')",
                         (c.uid,)).fetchone()
        if row:
            return row[0], False
        stamp = now()
        export_id = db.execute("""INSERT INTO data_exports(user,status,progress,stage,requestedAt)
            VALUES(?,'queued',0,'queued',?)""", (c.uid, stamp)).lastrowid
        return export_id, True
    export_id, created = await c.db.write(create)
    if created:
        waiter = c.s.exports.register_snapshot_waiter(export_id)
        c.s.exports.wake()
        try:
            await asyncio.wait_for(waiter.wait(), timeout=1.5)
        except asyncio.TimeoutError:
            pass
        finally:
            c.s.exports.drop_snapshot_waiter(export_id)
    row = await c.one("""SELECT id,user,status,progress,stage,requestedAt,startedAt,finishedAt,
        expiresAt,sizeBytes,errorCode FROM data_exports WHERE id=? AND user=?""", export_id, c.uid)
    return {"export": serialize_export(c, row), "created": created}


@endpoint("GET", "/exports/{number}", "user")
async def get_export(c, d, number):
    export_id = integer(number)
    await c.s.exports.expire_for_user(c.uid)
    row = await c.one("""SELECT id,user,status,progress,stage,requestedAt,startedAt,finishedAt,
        expiresAt,sizeBytes,errorCode FROM data_exports WHERE id=? AND user=?""", export_id, c.uid)
    return {"export": serialize_export(c, row)}


@endpoint("GET", "/exports/{number}/download", "user")
async def download_export(c, d, number):
    export_id = integer(number)
    await c.s.exports.expire_for_user(c.uid)
    row = await c.one("""SELECT id,user,status,progress,stage,requestedAt,startedAt,finishedAt,
        expiresAt,sizeBytes,errorCode FROM data_exports WHERE id=? AND user=?""", export_id, c.uid)
    require(row["status"] not in ("queued", "processing"),
            "A exportação ainda não está disponível para download.", 409)
    require(row["status"] != "failed", "A exportação falhou. Solicite uma nova exportação.", 410)
    require(row["status"] != "expired", "Exportação expirada. Solicite uma nova exportação.", 410)
    require(row["status"] == "ready", "A exportação não está disponível para download.", 409)
    require(row["expiresAt"] is not None and row["expiresAt"] > now(), "Exportação expirada. Solicite uma nova exportação.", 410)
    path = _file_path(c.s.exports.root, c.uid, export_id)
    require(path.is_file(), "Arquivo de exportação indisponível.", 410)
    require(row["sizeBytes"] is None or path.stat().st_size == row["sizeBytes"],
            "Arquivo de exportação inconsistente.", 410)
    filename = _download_name(row["requestedAt"])
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Content-Type": "application/zip", "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
    return web.FileResponse(path, headers=headers)
