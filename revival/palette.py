"""Paleta personalizada por conta autenticada."""
import json
import re

from .api import endpoint, limit, require
from .util import now

HEX = re.compile(r'^#[0-9a-fA-F]{6}$')
MAX_COLORS = 24


def normalize_colors(value):
    require(isinstance(value, list) and len(value) <= MAX_COLORS, "Paleta inválida.")
    result = []
    seen = set()
    for item in value:
        require(isinstance(item, str) and HEX.fullmatch(item), "Cor inválida na paleta.")
        color = item.lower()
        if color in seen:
            continue
        seen.add(color)
        result.append(color)
    return result


@endpoint("GET", "/palette", "user")
async def palette(c, d):
    rows = await c.rows("SELECT colors FROM user_palettes WHERE user=?", c.uid)
    if not rows:
        return {"colors": []}
    try:
        colors = normalize_colors(json.loads(rows[0]["colors"]))
    except Exception:
        colors = []
    return {"colors": colors}


@endpoint("PUT", "/palette", "user")
@endpoint("PATCH", "/palette", "user")
async def save_palette(c, d):
    limit(c.s, ("palette", c.uid), 60, 60)
    colors = normalize_colors(d.get("colors"))
    payload = json.dumps(colors, separators=(",", ":"))
    def store(db):
        db.execute("""INSERT INTO user_palettes(user,colors,updatedAt) VALUES(?,?,?)
            ON CONFLICT(user) DO UPDATE SET colors=excluded.colors,updatedAt=excluded.updatedAt""",
            (c.uid, payload, now()))
    await c.db.write(store)
    return {"colors": colors}


@endpoint("DELETE", "/palette", "user")
async def clear_palette(c, d):
    await c.execute("DELETE FROM user_palettes WHERE user=?", c.uid)
    return {"colors": []}
