"""Verificação de compatibilidade, teclado e XSS em navegadores Chromium instalados.

Executar da raiz: python validacao/compatibilidade.py
Usa servidor, banco, caixa e porta temporários. Requer Playwright e Chrome/Edge.
"""
import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

try:
    from apoio import bootstrap_admin_http
except ImportError:
    from validacao.apoio import bootstrap_admin_http

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")


def wait_health(origin, process):
    for _ in range(80):
        if process.poll() is not None:
            raise RuntimeError("Servidor temporário encerrou")
        try:
            with urlopen(origin + "/health", timeout=.25) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(.1)
    raise RuntimeError("Servidor temporário indisponível")


def verify_with_token(browser, origin, box, tag):
    context = browser.new_context()
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(8000)
    page.goto(origin)
    page.wait_for_selector("[data-room]")
    assert page.locator('a[href*="gartic.io"]').count() == 0
    footer_text = page.locator("footer").inner_text()
    assert "Gartic.com.br" not in footer_text
    assert "Esse é um projeto independente e não tem ligação com o Gartic da onrizon." in footer_text
    for removed in ("Notícias do acervo", "Jogue também", "Gartic Phone", "StopotS"):
        assert removed not in page.locator("body").inner_text()
    assert page.locator('a[href*="stopots.com"], a[href*="garticphone.com"]').count() == 0
    assert page.locator('a[href="https://github.com/Leafole-Labs/gartic-revival"]').count() == 1
    assert "Nossos Apps" not in page.locator("header").inner_text()
    assert "Nosso Canal" not in page.locator("header").inner_text()
    assert page.locator('[data-later="Esqueci minha senha"]').count() == 0
    page.locator("footer [data-privacy]").click()
    page.wait_for_selector("dialog[open]")
    privacy = page.locator("dialog").inner_text()
    assert "caixa do operador local" not in privacy
    assert "caixa de entrada" not in privacy
    page.keyboard.press("Escape")
    page.wait_for_function("!document.querySelector('dialog').open")
    profile_payload = '<img src=x onerror="window.__xss=1">'
    title_payload = '<img src=x onerror="window.__xss=2">'
    nickname = "Xss" + tag
    address = tag + "@example.org"

    def api_call(path, data=None, method=None):
        return page.evaluate("""async ({path, data, method}) => {
          const tokenFromCookie = () => (document.cookie.match(/(?:^|; )csrf=([^;]+)/) || [])[1] || '';
          const response = await fetch('/api/v1/' + path, {
            method: method || (data === undefined ? 'GET' : 'POST'),
            headers: {'Content-Type': 'application/json', 'X-CSRF': tokenFromCookie()},
            body: data === undefined ? undefined : JSON.stringify(data)
          });
          const body = await response.json().catch(() => ({}));
          return {status: response.status, body};
        }""", {"path": path, "data": data, "method": method})

    registered = api_call("users", dict(nick=nickname, email=address, confirmEmail=address,
                                        name=profile_payload, password="password-test",
                                        confirmPassword="password-test", accepted=True))
    assert registered["status"] == 200, registered
    assert api_call("sessions", dict(nick=nickname, password="password-test"))["status"] == 200
    assert api_call("me", dict(name=profile_payload, current="password-test"), "PATCH")["status"] == 200
    drawing = api_call("drawings", dict(operations=[[1, 4, [[0, 0]]]]))
    assert drawing["status"] == 200, drawing
    assert api_call("posts", dict(drawing=drawing["body"]["id"], title=title_payload))["status"] == 200

    page.goto(origin + "/perfil/" + nickname)
    page.wait_for_selector("#edit")
    assert page.locator('img[src="x"]').count() == 0
    assert profile_payload in page.inner_text("article")
    page.goto(origin + "/destaques/")
    page.wait_for_selector(".gallery button")
    assert page.locator('.gallery img[src="x"]').count() == 0
    assert page.locator(".gallery b").first.text_content() == title_payload
    page.locator(".tools details:has(form.search) summary").click()
    page.fill(".tools form.search input[type=search]", "<img src=x onerror='window.__xss=3'>")
    page.click(".tools form.search button")
    page.wait_for_selector("dialog[open]")
    assert page.locator('img[src="x"]').count() == 0
    assert page.evaluate("window.__xss") is None
    page.keyboard.press("Escape")
    page.wait_for_function("!document.querySelector('dialog').open")
    # Teclado em menu e modal.
    summary = page.locator("nav summary").nth(1)
    summary.focus()
    page.keyboard.press("Enter")
    assert summary.evaluate("el => el.parentElement.open")
    page.keyboard.press("Escape")
    assert not summary.evaluate("el => el.parentElement.open")
    page.goto(origin + "/cadastro/")
    page.locator("form.fields input").first.wait_for()
    page.click(".fields .orange")
    assert page.url.endswith("/cadastro/")
    assert page.locator("form.fields").evaluate("f => !f.checkValidity()")
    page.locator("form.fields input[type=email]").first.fill("a@example.org")
    page.locator("#confirmEmail").fill("b@example.org")
    assert page.locator("#confirmEmail").evaluate("el => el.validationMessage.length > 0")
    assert not errors, errors
    context.close()


def check_email_privacy(browser, origin):
    context = browser.new_context()
    page = context.new_page()
    page.set_default_timeout(8000)
    page.goto(origin)
    page.wait_for_selector("[data-room]")
    page.locator("footer [data-privacy]").click()
    page.wait_for_selector("dialog[open]")
    text = page.locator("dialog").inner_text()
    assert "caixa de entrada (ou spam)" in text
    assert "e-mail cadastrado" in text
    assert "caixa do operador local" not in text
    page.keyboard.press("Escape")
    page.locator("[data-later='Esqueci minha senha']").click()
    page.wait_for_selector("#recover")
    assert page.locator("#recover button").text_content() == "Enviar link por e-mail"
    context.close()


def check_ranking_failure(browser, origin):
    context = browser.new_context()
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(8000)
    page.route("**/api/v1/ranking*", lambda route: route.fulfill(
        status=503, content_type="application/json", body='{"error":"http_503"}'))
    page.goto(origin)
    page.wait_for_selector("[data-room]")
    page.wait_for_selector("dialog[open]")
    assert "http_503" in page.inner_text("dialog")
    page.click("#close")
    page.locator("[data-room]").first.click()
    page.fill("#nick", "TesteFalha")
    page.click("#play .orange")
    page.wait_for_selector("#players p")
    page.click("#leave")
    page.wait_for_selector("#rooms")
    assert not errors, errors
    context.close()


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    box = Path(tmp) / "mailbox"
    env = dict(os.environ, REVIVAL_HOST="127.0.0.1", REVIVAL_PORT=str(port),
               REVIVAL_ORIGIN=origin, REVIVAL_DB=str(Path(tmp) / "test.db"),
               REVIVAL_MAILBOX=str(box), REVIVAL_ENV="development")
    process = subprocess.Popen([str(PYTHON), "-m", "revival"], cwd=ROOT, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_health(origin, process)
        bootstrap_admin_http(origin)
        with sync_playwright() as pw:
            for channel in os.getenv("REVIVAL_BROWSERS", "chrome,msedge").split(","):
                channel = channel.strip()
                if not channel:
                    continue
                try:
                    browser = pw.chromium.launch(channel=channel)
                except Exception as error:
                    print(f"{channel}: indisponível ({type(error).__name__})")
                    continue
                try:
                    verify_with_token(browser, origin, box, "".join(c for c in channel if c.isalnum()))
                    check_ranking_failure(browser, origin)
                    print(f"{channel}: compatibilidade, teclado, modal, validação, XSS e falha do ranking OK")
                finally:
                    browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    env = dict(os.environ, REVIVAL_HOST="127.0.0.1", REVIVAL_PORT=str(port),
               REVIVAL_ORIGIN=origin, REVIVAL_DB=str(Path(tmp) / "email.db"),
               REVIVAL_MAILBOX=str(Path(tmp) / "mailbox"), REVIVAL_ENV="development",
               GARTIC_EMAIL="YES", GARTIC_EMAIL_SMTP_SERVER="smtp.example.test",
               GARTIC_EMAIL_SMTP_PORT="587", GARTIC_EMAIL_SMTP_LOGIN="login@example.test",
               GARTIC_EMAIL_SMTP_PASSWORD="senha-exemplo")
    process = subprocess.Popen([str(PYTHON), "-m", "revival"], cwd=ROOT, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_health(origin, process)
        bootstrap_admin_http(origin)
        with sync_playwright() as pw:
            for channel in os.getenv("REVIVAL_BROWSERS", "chrome,msedge").split(","):
                channel = channel.strip()
                if not channel:
                    continue
                try:
                    browser = pw.chromium.launch(channel=channel)
                except Exception:
                    continue
                try:
                    check_email_privacy(browser, origin)
                    print(f"{channel}: privacidade e recuperação no modo GARTIC_EMAIL=YES OK")
                finally:
                    browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)
