"""Apoio aos testes: cria a primeira conta administrativa via API de setup."""

from aiohttp import ClientSession, CookieJar


async def bootstrap_admin(server, settings, nick="ZzAdminSetup"):
    base = server.make_url("/") if hasattr(server, "make_url") else server
    client = ClientSession(base_url=base, cookie_jar=CookieJar(unsafe=True))
    origin = getattr(settings, "origin", settings)
    try:
        response = await client.get("/api/v1/session")
        body = await response.json()
        headers = {"Origin": origin, "X-CSRF": body["csrf"]}
        address = "admin-setup@example.invalid"
        fields = dict(nick=nick, name="Administração", email=address, confirmEmail=address,
                      password="password-test", confirmPassword="password-test", accepted=True)
        response = await client.post("/api/v1/setup", json=fields, headers=headers)
        created = await response.json()
        assert response.status == 200, (response.status, created)
        return created
    finally:
        await client.close()
