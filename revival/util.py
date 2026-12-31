from collections import deque
import ipaddress
import json
import logging
import time


def now():
    return time.time_ns() // 1_000_000


def log(event, **fields):
    logging.getLogger("revival").info(json.dumps(
        {"timestamp": now(), "event": event, **fields}, ensure_ascii=False))


class Invalid(Exception):
    def __init__(self, message, status=400):
        self.status = status
        super().__init__(message)


def require(condition, message="Dados inválidos", status=400):
    if not condition:
        raise Invalid(message, status)


def wildcard_host(settings):
    return not settings.production and settings.host == "0.0.0.0"


def request_origin(request, settings):
    if wildcard_host(settings):
        return f"{'https' if settings.production else 'http'}://{request.host}"
    return settings.origin


def origin_matches(request, origin, settings):
    if wildcard_host(settings):
        if origin is None:
            return False
        origin = origin.lower()
        host = request.host.lower()
        return (origin == settings.origin.lower()
                or origin in (f"http://{host}", f"https://{host}"))
    return origin == settings.origin


def client_ip(request, settings):
    peer = request.remote
    if settings.trusted_proxy and peer == settings.trusted_proxy:
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            candidate = forwarded.split(",")[-1].strip()
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                pass
    return peer


def limit(service, key, count, seconds):
    stamp = now()
    queue = service.limits.setdefault(key, deque())
    while queue and queue[0] <= stamp - seconds * 1000:
        queue.popleft()
    require(len(queue) < count, "Muitas tentativas. Aguarde.", 429)
    queue.append(stamp)


