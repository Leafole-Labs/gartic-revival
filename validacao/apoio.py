"""Apoio aos roteiros de validação em navegador: cria o primeiro administrador via HTTP."""
import json
from http.cookiejar import CookieJar
from urllib.request import Request, build_opener, HTTPCookieProcessor


def bootstrap_admin_http(origin, nick="ZzAdminSetup"):
    jar = CookieJar()
    opener = build_opener(HTTPCookieProcessor(jar))
    with opener.open(origin + "/api/v1/session", timeout=10) as response:
        session = json.loads(response.read().decode("utf8"))
    address = "admin-setup@example.invalid"
    payload = dict(nick=nick, name="Administração", email=address, confirmEmail=address,
                   password="password-test", confirmPassword="password-test", accepted=True)
    request = Request(origin + "/api/v1/setup", data=json.dumps(payload).encode("utf8"),
                      headers={"Content-Type": "application/json", "Origin": origin,
                               "X-CSRF": session["csrf"]}, method="POST")
    with opener.open(request, timeout=10) as response:
        result = json.loads(response.read().decode("utf8"))
    assert result.get("created") is True, result
    return result
