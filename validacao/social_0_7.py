"""Validação de navegador da etapa 0.7 com múltiplas contas e sessões reais.

Executar da raiz: python validacao/social_0_7.py
Usa banco, caixa e porta temporários e Chrome/Edge via Playwright.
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

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")


def wait_health(origin, process):
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError("Servidor temporário encerrou")
        try:
            with urlopen(origin + "/health", timeout=.25) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(.1)
    raise RuntimeError("Servidor temporário indisponível")


def fill_registration(page, origin, nick, email, name=None):
    page.goto(origin + "/cadastro/")
    page.locator("form.fields input").first.wait_for()
    fields = page.locator("form.fields input")
    for field, value in zip(fields.all(), [name or nick, email, email, nick, "Senha_teste123", "Senha_teste123"]):
        field.fill(value)
    page.check(".accept input")
    page.click(".fields .orange")
    page.get_by_text("Cadastro realizado").wait_for()
    page.keyboard.press("Escape")


def login(page, origin, nick):
    page.goto(origin + "/")
    page.wait_for_selector("#play")
    page.fill(".login input:first-child", nick)
    page.fill(".login input[type=password]", "Senha_teste123")
    page.click(".login .orange")
    page.wait_for_selector("#logout")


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


def verify(browser, origin):
    errors = []
    admin_context = browser.new_context()
    admin = admin_context.new_page()
    admin.set_default_timeout(10000)
    admin.on("pageerror", lambda error: errors.append(str(error)))
    # 1. Setup inicial obrigatório e criação da primeira administração pelo formulário.
    admin.goto(origin)
    admin.wait_for_selector("#setupForm")
    assert "configuração inicial" in admin.inner_text("body").casefold()
    admin.goto(origin + "/cadastro/")
    admin.wait_for_selector("#setupForm")
    admin.fill("#setupForm [name=name]", "Administração")
    admin.fill("#setupForm [name=nick]", "AdminWeb")
    admin.fill("#setupForm [name=email]", "adminweb@example.org")
    admin.fill("#setupForm [name=confirmEmail]", "adminweb@example.org")
    admin.fill("#setupForm [name=password]", "Senha_teste123")
    admin.fill("#setupForm [name=confirmPassword]", "Senha_teste123")
    admin.check("#setupForm [name=accepted]")
    admin.click("#setupForm button[type=submit]")
    admin.wait_for_url("**/admin/")
    admin.wait_for_selector(".admin-stats")
    expect(admin.locator("#adminOverview")).to_contain_text("Total de usuários")
    # Depois do setup o portal normal está disponível e o setup não reabre.
    admin.goto(origin)
    admin.wait_for_selector("[data-room]")
    assert admin.locator("#setupForm").count() == 0

    # 2. Duas contas independentes em contextos de navegador separados.
    context_a, context_b = browser.new_context(), browser.new_context()
    a, b = context_a.new_page(), context_b.new_page()
    for page in (a, b):
        page.set_default_timeout(10000)
        page.on("pageerror", lambda error: errors.append(str(error)))
    fill_registration(a, origin, "AnaWeb", "anaweb@example.org")
    fill_registration(b, origin, "BetoWeb", "betoweb@example.org")
    login(a, origin, "AnaWeb")
    login(b, origin, "BetoWeb")
    ana_id = api(a, "me")["id"]
    beto_id = api(b, "me")["id"]

    # 3. Amigos, busca, solicitação, aceite e presença em tempo real sem recarregar.
    a.goto(origin + "/amigos/")
    a.wait_for_selector("#friendSearch")
    a.fill("#friendSearch [name=q]", "BetoWeb")
    a.click("#friendSearch button")
    a.wait_for_selector("#friendResults button[data-friend-action=add]")
    a.click("#friendResults button[data-friend-action=add]")
    a.get_by_text("Solicitação enviada.").wait_for()
    b.goto(origin + "/amigos/")
    b.wait_for_selector("#incomingList button[data-friend-action=accept]")
    b.click("#incomingList button[data-friend-action=accept]")
    b.wait_for_selector("#friendList a:has-text('AnaWeb')")
    a.wait_for_selector("#friendList a:has-text('BetoWeb')")
    expect(a.locator("#friendList .friend-row")).to_contain_text("Online")
    b.close()
    expect(a.locator("#friendList .friend-row")).to_contain_text("Offline", timeout=8000)
    b = context_b.new_page()
    b.set_default_timeout(10000)
    b.on("pageerror", lambda error: errors.append(str(error)))
    b.goto(origin + "/amigos/")
    b.wait_for_selector("#friendList a:has-text('AnaWeb')")
    expect(a.locator("#friendList .friend-row")).to_contain_text("Online", timeout=8000)

    # 4. DMs em tempo real, lista de conversas e resposta.
    a.goto(origin + "/amigos/")
    a.click("#friendList button[data-friend-action=message]")
    a.wait_for_url("**/mensagens/?u=*")
    a.wait_for_selector("#chatForm:not([hidden])")
    a.fill("#chatForm textarea", "Oi Beto, mensagem em tempo real")
    a.click("#chatForm button")
    expect(a.locator("#chatMessages .dm.mine")).to_contain_text("Oi Beto, mensagem em tempo real")
    b.goto(origin + "/mensagens/")
    b.wait_for_selector("#conversationList .conversation")
    expect(b.locator("#chatMessages")).to_contain_text("Oi Beto, mensagem em tempo real")
    a.fill("#chatForm textarea", "Segunda mensagem sem recarregar")
    a.click("#chatForm button")
    expect(b.locator("#chatMessages")).to_contain_text("Segunda mensagem sem recarregar")
    b.fill("#chatForm textarea", "Resposta do Beto")
    b.click("#chatForm button")
    expect(a.locator("#chatMessages")).to_contain_text("Resposta do Beto")

    # 5. Galeria: curtir, comentar com payload XSS, destaques da semana e moderação.
    drawing = api(a, "drawings", {"operations": [[1, 4, [[10, 10], [60, 60], [90, 40]]]]})
    api(a, "posts", {"drawing": drawing["id"], "title": "Desenho da Ana"})
    b.goto(origin + "/destaques/")
    b.wait_for_selector(".gallery button")
    expect(b.locator(".gallery button")).to_contain_text("Desenho da Ana")
    b.click(".gallery button")
    b.wait_for_selector("dialog #like")
    b.click("dialog #like")
    expect(b.locator("#likeCount")).to_have_text("1")
    payload = '<img src=x onerror="window.__xss=1">'
    b.fill("#commentForm textarea", payload)
    b.click("#commentForm button[type=submit]")
    b.wait_for_selector("dialog .comment")
    expect(b.locator("dialog .comment-body")).to_have_text(payload)
    assert b.locator("dialog img[src=x]").count() == 0
    assert b.evaluate("window.__xss") is None
    b.keyboard.press("Escape")
    b.goto(origin)
    b.wait_for_selector("#highlights button")
    expect(b.locator("#highlights")).to_contain_text("Desenho da Ana")
    # Denunciar o comentário pela própria galeria.
    a.goto(origin + "/destaques/")
    a.click(".gallery button")
    a.wait_for_selector("dialog .comment [data-report='comment']")
    a.click("dialog .comment [data-report='comment']")
    a.wait_for_selector("#report")
    a.fill("#report textarea", "Comentário abusivo de teste")
    a.click("#report button")
    a.get_by_text("Pedido registrado").wait_for()
    a.keyboard.press("Escape")
    # Painel administrativo: moderação, evidência/auditoria e sanções pela interface.
    admin.goto(origin + "/admin/")
    admin.wait_for_selector(".admin-stats")
    admin.wait_for_selector("#adminReports .admin-report")
    report = admin.locator("#adminReports .admin-report").filter(has_text="Comentário abusivo de teste").first
    report.locator("[name=reason]").fill("Removido pela administração")
    report.locator("[data-admin-action=remove_comment]").click()
    admin.wait_for_timeout(400)
    admin.goto(origin + "/admin/")
    admin.wait_for_selector("#adminAudit")
    expect(admin.locator("#adminAudit")).to_contain_text("Comentário removido")
    a.goto(origin + "/destaques/")
    a.click(".gallery button")
    a.wait_for_selector("dialog #commentsList")
    assert a.locator("dialog .comment-body").count() == 0
    a.keyboard.press("Escape")
    # A denúncia recebeu decisão: o usuário reservado SISTEMA envia uma DM.
    a.goto(origin + "/mensagens/")
    a.wait_for_selector("#conversationList .conversation")
    expect(a.locator("#conversationList")).to_contain_text("SISTEMA")
    a.locator("#conversationList .conversation").filter(has_text="SISTEMA").first.click()
    expect(a.locator("#chatMessages")).to_contain_text("aceita")
    # Suspender e reativar usuário pela interface.
    admin.fill("#adminUserSearch [name=q]", "BetoWeb")
    admin.click("#adminUserSearch button")
    expect(admin.locator("#adminUsers .admin-user")).to_have_count(1)
    user = admin.locator("#adminUsers .admin-user").filter(has_text="BetoWeb").first
    user.locator(".admin-reason").fill("Suspensão de teste pela interface")
    user.locator("[data-user-action=suspend]").click()
    admin.wait_for_selector("#adminUsers .admin-user:has-text('BetoWeb')")
    expect(admin.locator("#adminUsers .admin-user").filter(has_text="BetoWeb").first).to_contain_text("suspended")
    user = admin.locator("#adminUsers .admin-user").filter(has_text="BetoWeb").first
    user.locator(".admin-reason").fill("Reativado após revisão")
    user.locator("[data-user-action=reactivate]").click()
    expect(admin.locator("#adminUsers .admin-user").filter(has_text="BetoWeb").first).to_contain_text("active")
    # Promover outro usuário a moderador pela interface e remover depois.
    user = admin.locator("#adminUsers .admin-user").filter(has_text="BetoWeb").first
    user.locator(".admin-reason").fill("Promovido a moderador pela interface")
    user.locator("[data-user-action=promote]").click()
    expect(admin.locator("#adminUsers .admin-user").filter(has_text="BetoWeb").first).to_contain_text("moderator")
    login(b, origin, "BetoWeb")
    b.goto(origin + "/admin/")
    b.wait_for_selector(".admin-stats")
    assert "painel administrativo" in b.inner_text("body").casefold()
    user = admin.locator("#adminUsers .admin-user").filter(has_text="BetoWeb").first
    user.locator(".admin-reason").fill("Administração removida pela interface")
    user.locator("[data-user-action=demote]").click()
    expect(admin.locator("#adminUsers .admin-user").filter(has_text="BetoWeb").first).to_contain_text("user / active")
    b.goto(origin + "/admin/")
    assert b.locator("h1").inner_text().casefold().startswith("acesso negado")
    # 6. Privacidade: desligar status online reflete no amigo sem recarregar a página.
    a.goto(origin + "/configuracoes/")
    a.wait_for_selector("#privacyForm")
    a.uncheck("#privacyForm [name=showOnline]")
    a.click("#privacyForm .orange")
    a.get_by_text("Preferências salvas").wait_for()
    a.keyboard.press("Escape")
    b.goto(origin + "/amigos/")
    b.wait_for_selector("#friendList a:has-text('AnaWeb')")
    expect(b.locator("#friendList .friend-row")).to_contain_text("Offline")
    # 7. Páginas legais reais e acessíveis pelo rodapé.
    for path, heading in (("/termos/", "termos de serviço"), ("/privacidade/", "política de privacidade")):
        admin.goto(origin + path)
        body_text = admin.inner_text("body").casefold()
        assert heading in body_text
        assert "projeto independente" in body_text
        if path == "/privacidade/":
            assert "sqlite" in body_text
    assert not errors, errors
    context_a.close()
    context_b.close()
    admin_context.close()


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    env = dict(os.environ, REVIVAL_HOST="127.0.0.1", REVIVAL_PORT=str(port),
               REVIVAL_ORIGIN=origin, REVIVAL_DB=str(Path(tmp) / "social.db"),
               REVIVAL_MAILBOX=str(Path(tmp) / "mailbox"), REVIVAL_ENV="development")
    process = subprocess.Popen([str(PYTHON), "-m", "revival"], cwd=ROOT, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_health(origin, process)
        with sync_playwright() as pw:
            channel = os.getenv("REVIVAL_BROWSER", "chrome")
            browser = pw.chromium.launch(channel=channel)
            try:
                verify(browser, origin)
                print(f"{channel}: setup, social, DMs, galeria, destaques, admin, privacidade e legal OK")
            finally:
                browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)
