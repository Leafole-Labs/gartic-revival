"""Cache HTTP de recursos estáticos com ETag forte, Last-Modified e fingerprint opcional."""
import hashlib
import mimetypes
import re
from datetime import datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime

from aiohttp import web

from .config import STATIC

ASSETS = web.AppKey("assets", dict)
SUFFIXES = {".js", ".css", ".png", ".svg", ".gif"}
IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "public, max-age=0, must-revalidate"


def load_assets(static=STATIC):
    assets = {}
    for path in static.rglob("*"):
        if not path.is_file() or path.suffix not in SUFFIXES:
            continue
        try:
            resolved = path.resolve()
            if not resolved.is_relative_to(static.resolve()):
                continue
        except OSError:
            continue
        data = path.read_bytes()
        content_type = {
            ".js": "text/javascript", ".css": "text/css",
            ".png": "image/png", ".svg": "image/svg+xml", ".gif": "image/gif",
        }.get(path.suffix, mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        assets[path.relative_to(static).as_posix()] = {
            "data": data, "etag": hashlib.sha256(data).hexdigest(),
            "lastModified": int(path.stat().st_mtime),
            "contentType": content_type,
        }
    return assets


def versioned_assets(request, text):
    assets = request.app.get(ASSETS, {})
    def replace(match):
        attr, relative = match.group(1), match.group(2)
        asset = assets.get(relative)
        if not asset:
            return match.group(0)
        return f'{attr}="/static/{relative}?v={asset["etag"][:12]}"'
    return re.sub(r'(src|href)="/static/([^"?#]+)"', replace, text)


def versioned_page(request, filename, *, head_extra="", replacements=None, cache="no-store", status=200):
    text = (STATIC / filename).read_text(encoding="utf8")
    for old, new in (replacements or {}).items():
        text = text.replace(old, new)
    if head_extra:
        text = text.replace("</head>", head_extra + "\n</head>", 1)
    text = versioned_assets(request, text)
    headers = {"Cache-Control": cache}
    if cache.startswith("public"):
        etag = '"' + hashlib.sha256(text.encode("utf8")).hexdigest()[:32] + '"'
        headers["ETag"] = etag
        incoming = request.headers.get("If-None-Match")
        if incoming:
            tokens = [token.strip() for token in incoming.split(",")]
            if "*" in tokens or etag in tokens or f"W/{etag}" in tokens:
                return web.Response(status=304, headers=headers)
    return web.Response(text=text, content_type="text/html", status=status, headers=headers)


async def asset_response(request):
    filename = request.match_info["filename"]
    assets = request.app[ASSETS]
    asset = assets.get(filename)
    if asset is None:
        raise web.HTTPNotFound()
    etag = f'"{asset["etag"]}"'
    last_modified = format_datetime(
        datetime.fromtimestamp(asset["lastModified"], timezone.utc), usegmt=True)
    fingerprint = request.query.get("v")
    cache = (IMMUTABLE if fingerprint and fingerprint in
             (asset["etag"], asset["etag"][:12], asset["etag"][:16]) else REVALIDATE)
    headers = {"ETag": etag, "Last-Modified": last_modified, "Cache-Control": cache}
    incoming = request.headers.get("If-None-Match")
    if incoming:
        tokens = [token.strip() for token in incoming.split(",")]
        if "*" in tokens or etag in tokens or f"W/{etag}" in tokens:
            return web.Response(status=304, headers=headers)
    else:
        since = request.headers.get("If-Modified-Since")
        if since:
            try:
                moment = parsedate_to_datetime(since)
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=timezone.utc)
                if int(moment.timestamp()) >= asset["lastModified"]:
                    return web.Response(status=304, headers=headers)
            except (TypeError, ValueError, OverflowError):
                pass
    content_type = asset["contentType"]
    charset = "utf-8" if content_type.startswith("text/") or content_type in (
        "application/javascript", "application/json") else None
    return web.Response(body=asset["data"], content_type=content_type, charset=charset, headers=headers)
