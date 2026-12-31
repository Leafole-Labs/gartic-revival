import asyncio
import json
import hashlib
import secrets
from collections import deque
from contextlib import suppress

from aiohttp import WSMsgType, web

from .services import SERVICES
from .api import Invalid
from .util import now, origin_matches

PING = 10
TIMEOUT = 20


async def monitor(ws, sessions, session, pong):
    while not ws.closed:
        await asyncio.sleep(PING)
        if not await sessions.lookup(session.secret, touch=False):
            await ws.close(code=1008)
            return
        pong.clear()
        await ws.ping()
        try:
            await asyncio.wait_for(pong.wait(), TIMEOUT)
        except TimeoutError:
            await ws.close(code=1001)
            return


def decode(msg):
    if msg.type != WSMsgType.TEXT:
        return None
    try:
        obj = json.loads(msg.data)
    except (ValueError, RecursionError):
        return None
    if not isinstance(obj, dict) or type(obj.get("v")) is not int or obj["v"] != 1:
        return None
    return obj


async def socket(request):
    services = request.app[SERVICES]
    if services.maintaining:
        raise web.HTTPServiceUnavailable()
    if not origin_matches(request, request.headers.get("Origin"), services.settings):
        raise web.HTTPForbidden()
    secret = request.cookies.get("sid")
    if not await services.sessions.lookup(secret, touch=False):
        raise web.HTTPUnauthorized()
    ws = web.WebSocketResponse(max_msg_size=8192, autoping=False, compress=False, timeout=2)
    await ws.prepare(request)
    try:
        hello = decode(await ws.receive(timeout=5))
    except TimeoutError:
        hello = None
    if (not hello or set(hello) - {"v", "type", "csrf", "room"} or hello.get("type") != "sync"
            or not isinstance(hello.get("csrf"), str)):
        await ws.close(code=1008)
        return ws
    session = await services.sessions.lookup(secret, hello["csrf"])
    if not session:
        await ws.close(code=1008)
        return ws

    social = "room" not in hello
    was_online = await services.is_online(session.principal)
    services.clients[session.id].add(ws)
    if social:
        services.social_clients[session.id].add(ws)
    pong = asyncio.Event()
    watcher = asyncio.create_task(monitor(ws, services.sessions, session, pong))
    recent = deque()
    errors = 0
    match = None
    receipts = {}
    announced = False
    try:
        if "room" in hello:
            code = hello["room"]
            match = services.games.get(code) if isinstance(code,str) else None
            if not match or not match.can_attach(session):
                await ws.close(code=1008)
                return ws
            # Revalidar bloqueios e restri??es da sala tamb?m na reconex?o direta.
            blocked = await services.db.query(
                "SELECT 1 FROM room_blocks WHERE room=? AND principal=? AND until>?",
                (match.id, session.principal, now()))
            if blocked:
                await ws.close(code=1008)
                return ws
            if match.spectating(session):
                room_state = await services.db.query(
                    "SELECT visibility,archivedAt FROM rooms WHERE id=?", (match.id,))
                if not room_state or room_state[0][1] is not None or room_state[0][0] != "public":
                    await ws.close(code=1008)
                    return ws
            try:
                await match.attach(session,ws)
            except Invalid:
                await ws.close(code=1008)
                return ws
        await ws.send_json({"v": 1, "type": "ready", "client": secrets.token_hex(16)})
        if not was_online:
            announced = True
            await services.notify_presence(session.principal)
        async for msg in ws:
            if msg.type == WSMsgType.PONG:
                pong.set()
                continue
            if msg.type == WSMsgType.PING:
                await ws.pong(msg.data)
                continue
            if msg.type == WSMsgType.ERROR:
                break
            stamp = asyncio.get_running_loop().time()
            while recent and recent[0] <= stamp - 1:
                recent.popleft()
            if len(recent) >= (55 if match else 10):
                await ws.close(code=1008)
                break
            recent.append(stamp)
            event = decode(msg)
            if match and event:
                try:
                    seq = event.get("seq")
                    payload = hashlib.sha256(msg.data.encode()).digest()
                    if type(seq) is int and receipts.get(seq) == payload:
                        await ws.send_json({"type":"ack","seq":seq})
                        continue
                    await match.command(session.principal,ws,event)
                    receipts[seq] = payload
                    if len(receipts)>128:
                        receipts.pop(next(iter(receipts)))
                    await ws.send_json({"type":"ack","seq":seq})
                except Invalid as exc:
                    await ws.send_json({"type":"error","code":str(exc)})
                continue
            if event != {"v": 1, "type": "ping"}:
                errors += 1
                await ws.send_json({"v": 1, "type": "error", "code": "invalid_message"})
                if errors >= 3:
                    await ws.close(code=1008)
                    break
                continue
            await ws.send_json({"v": 1, "type": "pong"})
    finally:
        if match:
            await match.detach(session.principal,ws)
        sockets = services.clients[session.id]
        sockets.discard(ws)
        if not sockets:
            del services.clients[session.id]
        if social:
            socials = services.social_clients[session.id]
            socials.discard(ws)
            if not socials:
                del services.social_clients[session.id]
        watcher.cancel()
        with suppress(asyncio.CancelledError, ConnectionError):
            await watcher
        await ws.close()
        if was_online or announced:
            try:
                if not await services.is_online(session.principal):
                    await services.notify_presence(session.principal)
            except Exception:
                pass
    return ws
