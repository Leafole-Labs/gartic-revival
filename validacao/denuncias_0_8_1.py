"""Validação de navegador da versão 0.8.1: contexto e evidências de denúncias."""
import os
import socket
import sqlite3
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


def db_exec(db_path, sql, params=()):
    with sqlite3.connect(db_path, timeout=5) as db:
        cursor = db.execute(sql, params)
        rows = cursor.fetchall()
        db.commit()
        return rows


def admin_report(page, case_id):
    page.wait_for_selector(f'#adminReports .admin-report[data-case="{case_id}"]')
    report = page.locator(f'#adminReports .admin-report[data-case="{case_id}"]').first
    report.wait_for()
    return report


def verify(browser, origin, db_path):
    errors = []
    admin_context = browser.new_context()
    admin = admin_context.new_page()
    admin.set_default_timeout(15000)
    admin.on("pageerror", lambda error: errors.append("admin: " + str(error)))
    login(admin, origin, "ZzAdminSetup", "password-test")

    context_a, context_b = browser.new_context(), browser.new_context()
    a, b = context_a.new_page(), context_b.new_page()
    for page in (a, b):
        page.set_default_timeout(15000)
        page.on("pageerror", lambda error: errors.append(str(error)))
    register(a, origin, "AliceDen", "aliceden@example.org")
    register(b, origin, "BobDen", "bobden@example.org")
    login(a, origin, "AliceDen")
    login(b, origin, "BobDen")
    aid = api(a, "me")["id"]
    bid = api(b, "me")["id"]

    messages = [api(b, f"messages/{aid}", {"body": f"antes {i}"}) for i in range(1, 4)]
    payload = 'MENSAGEM SECRETA ORIGINAL <img src=x onerror="window.__xss=1">'
    original = api(b, f"messages/{aid}", {"body": payload})
    messages += [original] + [api(b, f"messages/{aid}", {"body": f"depois {i}"}) for i in range(1, 4)]
    justification = "JUSTIFICATIVA SEPARADA DA MENSAGEM"
    dm_protocol = api(a, "cases", {"kind": "report", "target": "directMessage",
                                  "id": original["id"], "body": justification})["protocol"]
    dm_case = db_exec(db_path, "SELECT id FROM cases WHERE publicKey=?", (dm_protocol,))[0][0]

    # Publicação e comentário para o fluxo de moderação e legado sem evidência.
    drawing = api(a, "drawings", {"operations": [[1, 4, [[10, 10], [55, 45]]]]})
    post = api(a, "posts", {"drawing": drawing["id"], "title": "Publicação Contexto"})
    comment = api(b, f"posts/{post['id']}/comments",
                  {"body": 'COMENTARIO ORIGINAL <img src=x onerror="window.__xss=2">'})
    comment_protocol = api(a, "cases", {"kind": "report", "target": "comment",
                                        "id": comment["id"], "body": "JUSTIFICATIVA COMENTARIO"})["protocol"]
    comment_case = db_exec(db_path, "SELECT id FROM cases WHERE publicKey=?", (comment_protocol,))[0][0]
    legacy_body = "JUSTIFICATIVA LEGADO SEM EVIDENCIA"
    db_exec(db_path, """INSERT INTO cases(publicKey,kind,author,body,state,createdAt,post)
        VALUES('legacy-browser-noev','report',?,?,'open',?,?)""",
            (aid, legacy_body, int(time.time() * 1000), post["id"]))
    legacy_case = db_exec(db_path, "SELECT id FROM cases WHERE publicKey='legacy-browser-noev'")[0][0]

    admin.goto(origin + "/admin/")
    admin.wait_for_selector(".admin-stats")
    report = admin_report(admin, dm_case)
    expect(report.locator(".reported-content")).to_contain_text("CONTEÚDO DENUNCIADO")
    expect(report.locator(".reported-content")).to_contain_text(payload)
    expect(report.locator(".reported-content")).to_contain_text("Disponível")
    expect(report.locator(".reported-content")).to_contain_text("BobDen")
    expect(report.locator(".reported-content")).to_contain_text("AliceDen")
    expect(report.locator(".report-info")).to_contain_text(justification)
    expect(report.locator(".report-info")).to_contain_text("Justificativa do denunciante")
    expect(report.locator(".reported-content")).not_to_contain_text(justification)
    expect(report.locator(".reporter-info")).to_contain_text("AliceDen")
    expect(report.locator(".report-context")).to_contain_text("antes 2")
    expect(report.locator(".report-context")).to_contain_text("antes 3")
    expect(report.locator(".report-context")).to_contain_text("depois 1")
    expect(report.locator(".report-context")).to_contain_text("depois 2")
    assert "antes 1" not in report.locator(".report-context").inner_text()
    assert "depois 3" not in report.locator(".report-context").inner_text()
    assert report.locator("img[src=x]").count() == 0
    assert admin.evaluate("window.__xss") is None
    headings = report.locator("h4").all_text_contents()
    expected_order = ["CONTEÚDO DENUNCIADO", "Informações da denúncia", "Informações do denunciante",
                      "Contexto adicional", "Ações administrativas"]
    filtered = [heading for heading in headings if heading in expected_order]
    assert filtered == expected_order, (headings, filtered)
    expect(report.locator("[data-evidence]")).to_be_visible()

    # Evidência preservada após edição: original e atual aparecem separados.
    db_exec(db_path, "UPDATE direct_messages SET body=? WHERE id=?",
            ("MENSAGEM EDITADA NO BANCO", original["id"]))
    admin.reload()
    admin.wait_for_selector(".admin-stats")
    report = admin_report(admin, dm_case)
    expect(report.locator(".reported-content")).to_contain_text("Editado")
    expect(report.locator(".evidence-block")).to_contain_text(payload)
    expect(report.locator(".current-block")).to_contain_text("MENSAGEM EDITADA NO BANCO")
    assert report.locator("img[src=x]").count() == 0
    assert admin.evaluate("window.__xss") is None

    # Evidência preservada após exclusão: estado Excluído sem apagar a cópia.
    db_exec(db_path, "DELETE FROM direct_messages WHERE id=?", (original["id"],))
    admin.reload()
    admin.wait_for_selector(".admin-stats")
    report = admin_report(admin, dm_case)
    expect(report.locator(".reported-content")).to_contain_text("Excluído")
    expect(report.locator(".evidence-block")).to_contain_text(payload)
    expect(report.locator(".report-context")).to_contain_text("antes 2")
    expect(report.locator(".reported-content")).not_to_contain_text("MENSAGEM EDITADA NO BANCO")
    assert report.locator("img[src=x]").count() == 0

    # Denúncia antiga sem evidência histórica: Indisponível, sem usar a justificativa como conteúdo.
    legacy = admin_report(admin, legacy_case)
    expect(legacy.locator(".reported-content")).to_contain_text("Indisponível")
    expect(legacy.locator(".reported-content")).to_contain_text("Não existe evidência histórica preservada")
    expect(legacy.locator(".reported-content")).not_to_contain_text(legacy_body)
    expect(legacy.locator(".report-info")).to_contain_text(legacy_body)

    # Comentário: conteúdo original, remoção e restauração preservando a evidência.
    comment_report = admin_report(admin, comment_case)
    expect(comment_report.locator(".report-info")).to_contain_text("JUSTIFICATIVA COMENTARIO")
    expect(comment_report.locator(".reported-content")).to_contain_text("Disponível")
    expect(comment_report.locator(".evidence-block")).to_contain_text("COMENTARIO ORIGINAL")
    assert comment_report.locator("img[src=x]").count() == 0
    assert admin.evaluate("window.__xss") is None
    comment_report.locator("[name=reason]").fill("Removido no teste de navegador")
    comment_report.locator("[data-admin-action=remove_comment]").click()
    admin.wait_for_selector("#adminReports .admin-report")
    admin.wait_for_timeout(500)
    admin.goto(origin + "/admin/")
    admin.wait_for_selector(".admin-stats")
    admin.select_option("#adminReportState", "all")
    comment_report = admin_report(admin, comment_case)
    expect(comment_report.locator(".reported-content")).to_contain_text("Excluído")
    expect(comment_report.locator(".evidence-block")).to_contain_text("COMENTARIO ORIGINAL")
    expect(comment_report.locator(".current-block")).to_contain_text("Comentário removido")
    expect(admin.locator("#adminAudit")).to_contain_text("Comentário removido")
    comment_report.locator("[name=reason]").fill("Restaurado no teste de navegador")
    comment_report.locator("[data-admin-action=restore_comment]").click()
    admin.wait_for_timeout(500)
    admin.goto(origin + "/admin/")
    admin.wait_for_selector(".admin-stats")
    admin.select_option("#adminReportState", "all")
    comment_report = admin_report(admin, comment_case)
    expect(comment_report.locator(".reported-content")).to_contain_text("Disponível")
    expect(comment_report.locator(".evidence-block")).to_contain_text("COMENTARIO ORIGINAL")
    assert not errors, errors
    context_a.close(); context_b.close(); admin_context.close()


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    db_path = str(Path(tmp) / "denuncias081.db")
    env = dict(os.environ, REVIVAL_HOST="127.0.0.1", REVIVAL_PORT=str(port),
               REVIVAL_ORIGIN=origin, REVIVAL_DB=db_path,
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
                verify(browser, origin, db_path)
                print(f"{channel}: conteúdo denunciado, evidência, estados, contexto, XSS e ações OK")
            finally:
                browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)
