"""Validação de navegador da versão 0.8.0 (editor, replay, espectador, gamificação, cache e backup).

Executar da raiz com Playwright e Chrome/Edge instalados:
    python validacao/versao_0_8.py
Usa banco, caixa e portas temporários; não toca no banco principal.
"""
import json
import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect

try:
    from apoio import bootstrap_admin_http
except ImportError:
    from validacao.apoio import bootstrap_admin_http

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
PASSWORD = "Senha_teste123"


def wait_health(origin, process):
    for _ in range(120):
        if process.poll() is not None:
            raise RuntimeError("Servidor temporário encerrou")
        try:
            with urlopen(origin + "/health", timeout=.25) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(.1)
    raise RuntimeError("Servidor temporário indisponível")


def api(page, path, data=None, method=None):
    return page.evaluate("""async ({path, data, method}) => {
      const token = (document.cookie.match(/(?:^|; )csrf=([^;]+)/) || [])[1] || '';
      const empty = data === undefined || data === null;
      const response = await fetch('/api/v1/' + path, {
        method: method || (empty ? 'GET' : 'POST'),
        headers: {'Content-Type': 'application/json', 'X-CSRF': token},
        body: empty ? undefined : JSON.stringify(data)
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.error || ('HTTP ' + response.status));
      return body;
    }""", {"path": path, "data": data, "method": method})


def register(page, origin, nick, email):
    page.goto(origin + "/cadastro/")
    page.locator("form.fields input").first.wait_for()
    fields = page.locator("form.fields input")
    for field, value in zip(fields.all(), [nick, email, email, nick, PASSWORD, PASSWORD]):
        field.fill(value)
    page.check(".accept input")
    page.click(".fields .orange")
    page.get_by_text("Cadastro realizado").wait_for()
    page.keyboard.press("Escape")


def login(page, origin, nick, password=PASSWORD):
    page.goto(origin + "/")
    page.wait_for_selector("#play")
    page.fill(".login input:first-child", nick)
    page.fill(".login input[type=password]", password)
    page.click(".login .orange")
    page.wait_for_selector("#logout")


def set_color_input(page, value):
    page.locator("#customColor").evaluate("(el, value) => { el.value = value; el.dispatchEvent(new Event('input', {bubbles:true})) }", value)


def drag(page, start_x, start_y, end_x, end_y):
    box = page.locator("#paper").bounding_box()
    page.mouse.move(box["x"] + box["width"] * start_x, box["y"] + box["height"] * start_y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * end_x, box["y"] + box["height"] * end_y, steps=8)
    page.mouse.up()


def pixel(page, x, y):
    return page.locator("#paper").evaluate("""(canvas, {x, y}) => {
      const d = canvas.getContext('2d').getImageData(x, y, 1, 1).data;
      return [d[0], d[1], d[2], d[3]];
    }""", {"x": x, "y": y})


def verify(browser, origin):
    errors = []
    init_ws = "(() => { const Native=window.WebSocket; window.__wsList=[]; window.WebSocket=class extends Native{constructor(...a){super(...a);window.__wsList.push(this)}};})()"
    admin_context = browser.new_context()
    admin_context.add_init_script(init_ws)
    admin = admin_context.new_page()
    admin.set_default_timeout(12000)
    admin.on("pageerror", lambda error: errors.append("admin: " + str(error)))
    login(admin, origin, "ZzAdminSetup", "password-test")
    admin.goto(origin + "/admin/")
    admin.wait_for_selector(".admin-stats")
    admin.wait_for_selector("#adminBackups")
    if not admin.locator("#backupForm").count():
        raise AssertionError("Administrador inicial deveria ver o formulário de backup")
    initial_backups = admin.locator(".backup-row").count()
    admin.fill("#backupForm [name=reason]", "Backup validação navegador")
    admin.click("#backupForm button[type=submit]")
    expect(admin.locator(".backup-row")).to_have_count(initial_backups + 1)
    first_backup = admin.locator(".backup-row").first
    first_backup.locator("[data-backup-restore]").click()
    admin.wait_for_selector("#restoreForm")
    assert admin.locator("#restoreForm [name=confirm]").get_attribute("placeholder") == "Digite RESTAURAR"
    admin.keyboard.press("Escape")
    admin.wait_for_function("!document.querySelector('dialog').open")
    backup_count = admin.locator(".backup-row").count()
    admin.once("dialog", lambda dialog: dialog.accept())
    admin.locator(".backup-row").first.locator("[data-backup-delete]").click()
    expect(admin.locator(".backup-row")).to_have_count(backup_count - 1)

    context_a, context_b = browser.new_context(), browser.new_context()
    context_a.add_init_script(init_ws)
    context_b.add_init_script(init_ws)
    a, b = context_a.new_page(), context_b.new_page()
    for page in (a, b):
        page.set_default_timeout(12000)
        page.on("pageerror", lambda error: errors.append(str(error)))
    register(a, origin, "Editor080", "editor080@example.org")
    register(b, origin, "Jogador080", "jogador080@example.org")
    login(a, origin, "Editor080")
    login(b, origin, "Jogador080")
    expect(a.locator("#connectionStatus")).to_be_hidden()
    assert a.locator("header #connectionStatus").count() == 0
    assert a.locator("footer #connectionStatus").count() == 1

    # 1. Editor 2.0: paleta personalizada, camadas, formas, isolamento, undo/redo, persistência.
    a.goto(origin + "/praticar/")
    a.wait_for_selector("#paper")
    a.wait_for_selector("#layerPanel")
    a.wait_for_selector("#layers .layer-row")
    assert a.locator("#layers .layer-row").count() == 1
    for shape_id in ("line", "rect", "rectfill", "circle", "circlefill", "ellipse"):
        assert a.locator("#" + shape_id).count() == 1
    set_color_input(a, "#336699")
    a.click("#addFavorite")
    expect(a.locator("#paletteFavorites .fav-chip[data-fav='#336699']")).to_have_count(1)
    set_color_input(a, "#cc3344")
    a.click("#addFavorite")
    expect(a.locator("#paletteFavorites .fav-chip")).to_have_count(2)
    a.locator("#paletteFavorites [data-fav-move='1'][data-fav-direction='-1']").click()
    a.wait_for_function("() => document.querySelector('#paletteFavorites .fav-chip')?.dataset.fav === '#cc3344'")
    a.reload()
    a.wait_for_selector("#paper")
    a.wait_for_selector("#paletteFavorites .fav-chip[data-fav='#cc3344']")
    assert a.locator("#paletteFavorites .fav-chip").first.get_attribute("data-fav") == "#cc3344"
    a.click("#addLayer")
    expect(a.locator("#layers .layer-row")).to_have_count(2)
    active_input = a.locator("#layers .layer-row.active .layer-name")
    active_input.fill("Cenário")
    active_input.press("Tab")
    a.wait_for_function("() => [...document.querySelectorAll('#layers .layer-name')].some(el => el.value === 'Cenário')")
    a.locator("#layers .layer-row.active [data-layer-lock]").click()
    expect(a.locator("#layerNotice")).to_contain_text("bloqueada")
    # Camada bloqueada não recebe o desenho.
    before = pixel(a, 320, 240)
    drag(a, 0.35, 0.35, 0.65, 0.65)
    assert pixel(a, 320, 240) == before
    a.locator("#layers .layer-row.active [data-layer-lock]").click()
    # Retângulo na camada ativa com cor personalizada, desfazer/refazer e visibilidade.
    a.locator("#pencil").click()
    a.select_option("#brush select", "8")
    a.locator("#paletteFavorites .fav-chip[data-fav='#cc3344']").click()
    a.locator("#rectfill").click()
    drag(a, 0.35, 0.35, 0.65, 0.65)
    a.wait_for_function("""() => { const c=document.querySelector('#paper'); const d=c.getContext('2d').getImageData(320,240,1,1).data; return d[0]>150 && d[1]<110 && d[2]<120 }""")
    a.click("#undo")
    a.wait_for_function("""() => { const c=document.querySelector('#paper'); const d=c.getContext('2d').getImageData(320,240,1,1).data; return d[0]>240 && d[1]>240 && d[2]>240 }""")
    a.click("#redo")
    a.wait_for_function("""() => { const c=document.querySelector('#paper'); const d=c.getContext('2d').getImageData(320,240,1,1).data; return d[0]>150 && d[1]<110 && d[2]<120 }""")
    a.locator("#layers .layer-row.active [data-layer-visibility]").click()
    a.wait_for_function("""() => { const c=document.querySelector('#paper'); const d=c.getContext('2d').getImageData(320,240,1,1).data; return d[0]>240 && d[1]>240 && d[2]>240 }""")
    a.locator("#layers .layer-row.active [data-layer-visibility]").click()
    a.wait_for_function("""() => { const c=document.querySelector('#paper'); const d=c.getContext('2d').getImageData(320,240,1,1).data; return d[0]>150 && d[1]<110 && d[2]<120 }""")
    # Camada base continua isolada da camada de cima.
    a.locator("#layers .layer-row[data-layer='base'] [data-layer-select]").click()
    a.click("#circlefill")
    set_color_input(a, "#0088cc")
    a.click("#useCustom")
    drag(a, 0.15, 0.55, 0.22, 0.55)
    a.click("#save")
    a.get_by_text("Desenho salvo").wait_for()
    a.keyboard.press("Escape")
    drawings = api(a, "drawings")
    saved_id = drawings["rows"][0]["id"]
    loaded = api(a, f"drawings/{saved_id}")
    kinds = [op.get("kind") for op in loaded["operations"] if isinstance(op, dict)]
    assert "layer" in kinds and "shape" in kinds, kinds
    assert any(op.get("color") == "#cc3344" for op in loaded["operations"] if isinstance(op, dict))
    a.goto(origin + f"/praticar/?id={saved_id}")
    a.wait_for_selector("#paper")
    a.wait_for_selector("#layers .layer-row")
    expect(a.locator("#layers .layer-row")).to_have_count(2)
    a.wait_for_function("""() => { const c=document.querySelector('#paper'); const d=c.getContext('2d').getImageData(320,240,1,1).data; return d[0]>150 && d[1]<110 && d[2]<120 }""")
    # Exclusão de camada criada (com confirmação).
    a.click("#addLayer")
    expect(a.locator("#layers .layer-row")).to_have_count(3)
    a.once("dialog", lambda dialog: dialog.accept())
    a.locator("#layers .layer-row.active [data-layer-delete]").click()
    expect(a.locator("#layers .layer-row")).to_have_count(2)

    # 2. Partida real pelo navegador: forma do artista, palpite correto, replay e espectador.
    room = api(a, "rooms", {"name": "Sala Browser 08", "visibility": "public", "categories": [1],
                            "target": 50, "drawSec": 30, "intervalSec": 5, "difficulty": 0,
                            "capacity": 3, "toolkit": "full"})
    code = room["publicKey"]
    api(a, f"rooms/{code}/join", {})
    api(b, f"rooms/{code}/join", {})
    a.goto(origin + f"/jogar/{code}")
    b.goto(origin + f"/jogar/{code}")
    a.wait_for_selector("#ready:not([hidden])")
    b.wait_for_selector("#ready:not([hidden])")
    a.click("#ready")
    b.click("#ready")
    artist, guesser = None, None
    deadline = time.time() + 16
    while time.time() < deadline:
        if a.locator("#brush").is_visible():
            artist, guesser = a, b
            break
        if b.locator("#brush").is_visible():
            artist, guesser = b, a
            break
        time.sleep(.25)
    assert artist is not None, "A partida não chegou à fase de desenho"
    expect(artist.locator("#phase")).to_contain_text("Desenhando")
    parts = artist.locator("#phase").inner_text().split(" · ")
    word = parts[3]
    # Espectador em contexto independente.
    spectator_context = browser.new_context()
    spectator_context.add_init_script(init_ws)
    spectator = spectator_context.new_page()
    spectator.set_default_timeout(12000)
    spectator.on("pageerror", lambda error: errors.append("espectador: " + str(error)))
    spectator.goto(origin + f"/assistir/{code}")
    spectator.wait_for_selector("#spectator #paper")
    expect(spectator.locator("#spectatorStatus")).to_contain_text("Assistindo em tempo real")
    assert spectator.locator(".role-badge.spectator").count() >= 1
    expect(spectator.locator("#players")).to_contain_text("Jogador")
    expect(spectator.locator("#spectatorPhase")).to_contain_text("Desenhando")
    assert spectator.locator("#brush, #ready, #guess").count() == 0
    assert word not in spectator.locator("#spectator").inner_text()
    # Reconexão automática (jitter/backoff) de jogador e espectador sem perder o assento.
    socket_count = artist.evaluate("window.__wsList.length")
    artist.evaluate("window.__wsList.forEach(ws => ws.close(4000, 'teste-reconexao'))")
    try:
        artist.wait_for_function("""(before) => window.__wsList.length > before &&
          window.__wsList.filter(ws => ws.readyState === 1).length >= 2""", arg=socket_count, timeout=15000)
    except Exception:
        print("DEBUG-RECONNECT", socket_count, artist.evaluate("window.__wsList.map(ws => [ws.readyState, ws.url])"),
              artist.locator("#phase").inner_text(), artist.locator("#connectionStatus").inner_text(), errors)
        raise
    expect(artist.locator("#phase")).to_contain_text("Desenhando")
    expect(artist.locator("#brush")).to_be_visible()
    spectator_sockets = spectator.evaluate("window.__wsList.length")
    spectator.evaluate("window.__wsList.forEach(ws => ws.close(4000, 'teste-reconexao'))")
    spectator.wait_for_function("""(before) => window.__wsList.length > before &&
      window.__wsList.some(ws => ws.readyState === 1)""", arg=spectator_sockets, timeout=15000)
    expect(spectator.locator("#spectatorStatus")).to_contain_text("Assistindo em tempo real")
    # Artista desenha um retângulo; espectador recebe o quadro.
    artist.click("#rectfill")
    artist.select_option("#brush select", "8")
    artist.locator("#palette button").nth(5).click()
    drag(artist, 0.3, 0.3, 0.7, 0.7)
    spectator.wait_for_function("""() => {
      const c=document.querySelector('#spectator #paper'); const d=c.getContext('2d').getImageData(320,240,1,1).data;
      return d[0] > 180 && d[1] < 100 && d[2] < 90;
    }""")
    guesser.fill("#guess input", word)
    guesser.click("#guess button")
    deadline = time.time() + 8
    replay_items = []
    while time.time() < deadline:
        replay_items = api(artist, "replays")["rows"]
        if replay_items:
            break
        time.sleep(.25)
    assert replay_items, "Replay não foi registrado após a rodada"
    owner = artist
    owner.goto(origin + "/replays/")
    owner.wait_for_selector(".replay-row")
    owner.locator(".replay-row [data-replay-watch]").first.click()
    owner.wait_for_selector("#replayModal #replayCanvas")
    owner.wait_for_function("() => document.querySelector('.replay-player')?.dataset.playerState === 'playing'")
    owner.click("#replayPlay")
    expect(owner.locator(".replay-player")).to_have_attribute("data-player-state", "paused")
    owner.click("#replayRestart")
    expect(owner.locator(".replay-player")).to_have_attribute("data-player-state", "playing")
    owner.select_option("#replaySpeed", "2")
    owner.locator("#replayTimeline").evaluate("el => { el.value = el.max; el.dispatchEvent(new Event('input', {bubbles:true})) }")
    expect(owner.locator("#replayProgressText")).to_have_text("100%")
    owner.keyboard.press("Escape")
    owner.wait_for_function("!document.querySelector('dialog').open")
    owner.locator(".replay-row [data-replay-share]").first.click()
    owner.wait_for_selector(".replay-row input[readonly]")
    share_url = owner.locator(".replay-row input[readonly]").first.input_value()
    assert "/replay/" in share_url
    shared_context = browser.new_context()
    shared = shared_context.new_page()
    shared.set_default_timeout(12000)
    shared.on("pageerror", lambda error: errors.append("compartilhado: " + str(error)))
    shared.goto(share_url)
    shared.wait_for_selector("#replayRoot .replay-player #replayCanvas")
    assert "Replay" in shared.title()
    shared_context.close()
    owner.once("dialog", lambda dialog: dialog.accept())
    owner.locator(".replay-row [data-replay-share][data-shared='1']").first.click()
    owner.wait_for_selector(".replay-row [data-replay-share][data-shared='0']")
    shared_context = browser.new_context()
    shared = shared_context.new_page()
    shared.goto(share_url)
    shared.wait_for_selector("#replayRoot .form-error")
    expect(shared.locator("#replayRoot")).to_contain_text("Replay indisponível")
    shared_context.close()
    spectator_context.close()

    # 3. Conquistas, perfil, temporadas e logout/login (gamificação).
    a.goto(origin + "/conquistas/")
    a.wait_for_selector("#achievements .achievement")
    assert a.locator("#achievements .achievement").count() == 14
    assert a.locator("#achievements .achievement.unlocked").count() >= 1
    expect(a.locator("#achievements")).to_contain_text("Primeiro desenho")
    a.goto(origin + "/perfil/Editor080")
    a.wait_for_selector("#profileAchievements .achievement")
    expect(a.locator("#profileAchievements")).to_contain_text("Primeiro desenho")
    a.goto(origin + "/temporadas/")
    a.wait_for_selector("#seasonChoice")
    a.wait_for_function("() => [...document.querySelectorAll('#seasonChoice option')].some(o => o.value !== '')")
    assert a.locator("#seasonChoice option").count() >= 1
    a.select_option("#seasonKind", "monthly")
    a.wait_for_selector("#seasonInfo")
    assert not errors, errors
    context_a.close(); context_b.close(); admin_context.close()


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    env = dict(os.environ, REVIVAL_HOST="127.0.0.1", REVIVAL_PORT=str(port),
               REVIVAL_ORIGIN=origin, REVIVAL_DB=str(Path(tmp) / "versao08.db"),
               REVIVAL_MAILBOX=str(Path(tmp) / "mailbox"), REVIVAL_ENV="development")
    process = subprocess.Popen([str(PYTHON), "-m", "revival"], cwd=ROOT, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_health(origin, process)
        bootstrap_admin_http(origin)
        with sync_playwright() as pw:
            channel = os.getenv("REVIVAL_BROWSER", "chrome")
            browser = pw.chromium.launch(channel=channel)
            try:
                verify(browser, origin)
                print(f"{channel}: editor 2.0, replay/compartilhamento, espectador, conquistas, temporadas e backup OK")
            finally:
                browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)
