import json
import re

from .api import integer, require

WIDTHS = (2, 4, 8, 16, 32)
SHAPES = ("line", "rect", "rectfill", "circle", "circlefill", "ellipse")
LAYER_ID = re.compile(r'^[A-Za-z0-9_-]{1,32}$')
HEX_COLOR = re.compile(r'^#[0-9a-fA-F]{6}$')


def points(batch, maximum):
    require(isinstance(batch, list) and 1 <= len(batch) <= maximum)
    for point in batch:
        require(isinstance(point, list) and len(point) == 2 and all(type(i) is int for i in point))
        integer(point[0], 0, 639)
        integer(point[1], 0, 479)


def valid_color(value):
    if type(value) is int:
        return 0 <= value < 20
    return isinstance(value, str) and bool(HEX_COLOR.fullmatch(value))


def valid_layer(value):
    return isinstance(value, str) and bool(LAYER_ID.fullmatch(value))


def valid_name(value):
    return (isinstance(value, str) and 1 <= len(value.strip()) <= 40
            and not re.search(r'[\x00-\x08\x0b-\x1f\ud800-\udfff]', value))


def _legacy_stroke(stroke):
    require(isinstance(stroke, list) and len(stroke) == 3)
    require(type(stroke[0]) is int and 0 <= stroke[0] < 20)
    require(type(stroke[1]) is int and (stroke[1] in WIDTHS or stroke[1] == 0))
    points(stroke[2], 20000)
    if stroke[1] == 0:
        require(len(stroke[2]) == 1)
    return len(stroke[2])


def _object_entry(entry, layer_id):
    require(isinstance(entry, dict) and isinstance(entry.get("kind"), str))
    kind = entry["kind"]
    if kind == "layer":
        action = entry.get("action")
        require(isinstance(action, str) and action in ("add", "delete", "move", "rename", "visibility", "lock"))
        allowed = {"kind", "action", "id"}
        if action == "add":
            allowed |= {"name"}
            require("name" in entry and valid_name(entry["name"]))
        elif action == "delete":
            require(entry.get("id") != "base")
        elif action == "move":
            allowed |= {"to"}
            require(type(entry.get("to")) is int and 0 <= entry["to"] <= 31)
        elif action == "rename":
            allowed |= {"name"}
            require("name" in entry and valid_name(entry["name"]))
        elif action == "visibility":
            allowed |= {"visible"}
            require(type(entry.get("visible")) is bool)
        elif action == "lock":
            allowed |= {"locked"}
            require(type(entry.get("locked")) is bool)
        require(set(entry) == allowed)
        require(valid_layer(entry.get("id")))
        return "layer", 0
    if kind == "shape":
        allowed = {"kind", "shape", "color", "width", "points"} | ({"layer"} if "layer" in entry else set())
        require(set(entry) == allowed)
        require(entry.get("shape") in SHAPES)
        require(valid_color(entry.get("color")))
        require(type(entry.get("width")) is int and entry["width"] in WIDTHS)
        points(entry.get("points"), 2)
        require(len(entry["points"]) == 2)
        if "layer" in entry:
            require(valid_layer(entry["layer"]))
        return "shape", 2
    if kind == "stroke":
        allowed = {"kind", "color", "width", "points"} | ({"layer"} if "layer" in entry else set())
        require(set(entry) == allowed)
        require(valid_color(entry.get("color")))
        require(type(entry.get("width")) is int and (entry["width"] in WIDTHS or entry["width"] == 0))
        points(entry.get("points"), 20000)
        if entry["width"] == 0:
            require(len(entry["points"]) == 1)
        if "layer" in entry:
            require(valid_layer(entry["layer"]))
        return "stroke", len(entry["points"])
    raise ValueError("Operação inválida")


def validate(ops):
    require(isinstance(ops, list) and len(ops) > 0)
    mixed = any(isinstance(entry, dict) for entry in ops)
    if not mixed:
        require(len(ops) <= 500)
        count = 0
        for stroke in ops:
            count += _legacy_stroke(stroke)
        data = json.dumps(ops, separators=(',', ':')).encode()
        require(count <= 20000 and len(data) <= 524288)
        return data
    require(len(ops) <= 1000)
    count = 0
    visual = 0
    layer_commands = 0
    for entry in ops:
        if isinstance(entry, dict):
            kind, added = _object_entry(entry, None)
            count += added
            if kind == "layer":
                layer_commands += 1
            else:
                visual += 1
        else:
            count += _legacy_stroke(entry)
            visual += 1
    require(visual <= 500 and layer_commands <= 200 and count <= 20000)
    data = json.dumps(ops, separators=(',', ':')).encode()
    require(len(data) <= 524288)
    return data
