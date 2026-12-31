"""Renderização server-side dos desenhos para a exportação de dados pessoais.

Reproduz o formato misto usado pelo editor do Re:Art (traços legados,
objetos de traço/forma e comandos de camada) com Pillow, sem depender de
navegador, para gerar PNGs durante o processamento em segundo plano.
"""
from io import BytesIO

from PIL import Image, ImageDraw

COLORS = (
    "#111111", "#555555", "#aaaaaa", "#ffffff", "#834429", "#ed201a",
    "#ff8800", "#ffdc00", "#388920", "#1874dd", "#93143c", "#ff8373",
    "#f356af", "#fbd3a8", "#a0db19", "#075830", "#1be5ec", "#82cafa",
    "#11258b", "#7826b8",
)
WIDTH, HEIGHT = 640, 480
SCALE = 2
DEFAULT_COLOR = COLORS[0]


def _hex_color(value):
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < len(COLORS):
        return COLORS[value]
    if isinstance(value, str) and len(value) == 7 and value.startswith("#"):
        try:
            int(value[1:], 16)
            return value.lower()
        except ValueError:
            pass
    return DEFAULT_COLOR


def _rgb(hex_color):
    value = int(hex_color[1:], 16)
    return value >> 16 & 255, value >> 8 & 255, value & 255


def _flood_fill(image, px, py, hex_color):
    width, height = image.size
    px = max(0, min(width - 1, int(px * SCALE)))
    py = max(0, min(height - 1, int(py * SCALE)))
    rgba = image.convert("RGBA")
    data = bytearray(rgba.tobytes())
    start = (py * width + px) * 4
    sr, sg, sb, sa = data[start], data[start + 1], data[start + 2], data[start + 3]
    fr, fg, fb = _rgb(hex_color)
    if abs(sr - fr) <= 24 and abs(sg - fg) <= 24 and abs(sb - fb) <= 24 and sa == 255:
        return

    def matches(index):
        return (abs(data[index] - sr) <= 24 and abs(data[index + 1] - sg) <= 24
                and abs(data[index + 2] - sb) <= 24 and abs(data[index + 3] - sa) <= 24)

    stack = [(px, py)]
    while stack:
        x, y = stack.pop()
        row = y * width
        if not matches((row + x) * 4):
            continue
        left = x
        right = x
        while left > 0 and matches((row + left - 1) * 4):
            left -= 1
        while right < width - 1 and matches((row + right + 1) * 4):
            right += 1
        for cx in range(left, right + 1):
            index = (row + cx) * 4
            data[index], data[index + 1], data[index + 2], data[index + 3] = fr, fg, fb, 255
        for ny in (y - 1, y + 1):
            if ny < 0 or ny >= height:
                continue
            nx = left
            while nx <= right:
                if matches((ny * width + nx) * 4):
                    stack.append((nx, ny))
                    while nx <= right and matches((ny * width + nx) * 4):
                        nx += 1
                else:
                    nx += 1
    image.paste(Image.frombytes("RGBA", (width, height), bytes(data)), (0, 0))


def _draw_stroke(draw, image, color, width, points):
    if not isinstance(points, list) or not points:
        return
    hex_color = _hex_color(color)
    if width == 0:
        x, y = points[0]
        _flood_fill(image, x, y, hex_color)
        return
    if not isinstance(width, int) or width <= 0:
        width = 2
    scaled = [(int(p[0] * SCALE), int(p[1] * SCALE)) for p in points
              if isinstance(p, list) and len(p) == 2]
    if not scaled:
        return
    line_width = max(1, int(round(width * SCALE)))
    radius = line_width / 2
    if len(scaled) > 1:
        draw.line(scaled, fill=hex_color, width=line_width, joint="curve")
    for x, y in (scaled[0], scaled[-1]) if len(scaled) > 1 else scaled:
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=hex_color)


def _draw_shape(draw, op):
    points = op.get("points")
    if not isinstance(points, list) or len(points) != 2:
        return
    try:
        (ax, ay), (bx, by) = points
        ax, ay, bx, by = float(ax), float(ay), float(bx), float(by)
    except (TypeError, ValueError):
        return
    ax, ay, bx, by = ax * SCALE, ay * SCALE, bx * SCALE, by * SCALE
    shape = op.get("shape")
    color = _hex_color(op.get("color"))
    try:
        width = max(1, int(round(float(op.get("width", 2)) * SCALE)))
    except (TypeError, ValueError):
        width = 2 * SCALE
    if shape == "line":
        draw.line([(ax, ay), (bx, by)], fill=color, width=width)
        radius = width / 2
        for x, y in ((ax, ay), (bx, by)):
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)
    elif shape in ("rect", "rectfill"):
        x0, x1 = sorted((ax, bx))
        y0, y1 = sorted((ay, by))
        if shape == "rectfill":
            draw.rectangle((x0, y0, x1, y1), fill=color)
        else:
            draw.rectangle((x0, y0, x1, y1), outline=color, width=width)
    elif shape in ("circle", "circlefill"):
        radius = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
        if radius <= 0:
            return
        box = (ax - radius, ay - radius, ax + radius, ay + radius)
        if shape == "circlefill":
            draw.ellipse(box, fill=color)
        else:
            draw.ellipse(box, outline=color, width=width)
    elif shape == "ellipse":
        cx, cy = (ax + bx) / 2, (ay + by) / 2
        rx, ry = abs(bx - ax) / 2, abs(by - ay) / 2
        if rx <= 0 or ry <= 0:
            return
        draw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), outline=color, width=width)


def build_document(operations):
    layers = [{"id": "base", "name": "Camada 1", "visible": True, "locked": False, "ops": []}]
    for op in operations or []:
        if isinstance(op, list):
            layers[0]["ops"].append(op)
            continue
        if not isinstance(op, dict):
            continue
        if op.get("kind") == "layer":
            action = op.get("action")
            if action == "add":
                if not any(layer["id"] == op.get("id") for layer in layers):
                    layers.append({"id": op.get("id"), "name": op.get("name") or op.get("id"),
                                   "visible": True, "locked": False, "ops": []})
            elif action == "delete":
                index = next((i for i, layer in enumerate(layers)
                              if layer["id"] == op.get("id") and layer["id"] != "base"), -1)
                if index >= 0:
                    layers.pop(index)
            elif action == "move":
                index = next((i for i, layer in enumerate(layers)
                              if layer["id"] == op.get("id")), -1)
                if index >= 0:
                    layer = layers.pop(index)
                    to = max(0, min(len(layers), int(op.get("to", 0))))
                    layers.insert(to, layer)
            elif action == "rename":
                layer = next((item for item in layers if item["id"] == op.get("id")), None)
                if layer:
                    layer["name"] = op.get("name")
            elif action == "visibility":
                layer = next((item for item in layers if item["id"] == op.get("id")), None)
                if layer:
                    layer["visible"] = bool(op.get("visible"))
            elif action == "lock":
                layer = next((item for item in layers if item["id"] == op.get("id")), None)
                if layer:
                    layer["locked"] = bool(op.get("locked"))
            continue
        layer = next((item for item in layers if item["id"] == (op.get("layer") or "base")), None)
        if layer:
            layer["ops"].append(op)
    return layers


def render_png(operations):
    operations = operations if isinstance(operations, list) else []
    layered = any(isinstance(op, dict) for op in operations)
    size = (WIDTH * SCALE, HEIGHT * SCALE)
    if not layered:
        canvas = Image.new("RGBA", size, "#ffffff")
        draw = ImageDraw.Draw(canvas)
        for op in operations:
            if isinstance(op, list) and len(op) == 3 and isinstance(op[2], list):
                _draw_stroke(draw, canvas, op[0], op[1], op[2])
        final = canvas.convert("RGB")
    else:
        canvas = Image.new("RGBA", size, "#ffffff")
        for layer in build_document(operations):
            if not layer["visible"]:
                continue
            buffer = Image.new("RGBA", size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(buffer)
            for op in layer["ops"]:
                if isinstance(op, list) and len(op) == 3 and isinstance(op[2], list):
                    _draw_stroke(draw, buffer, op[0], op[1], op[2])
                elif isinstance(op, dict) and op.get("kind") == "stroke":
                    _draw_stroke(draw, buffer, op.get("color"), op.get("width"), op.get("points"))
                elif isinstance(op, dict) and op.get("kind") == "shape":
                    _draw_shape(draw, op)
            canvas = Image.alpha_composite(canvas, buffer)
        final = canvas.convert("RGB")
    final = final.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    output = BytesIO()
    final.save(output, "PNG", optimize=True)
    return output.getvalue()
