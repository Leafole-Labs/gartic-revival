import json

from .api import integer, require

WIDTHS = (2, 4, 8, 16, 32)


def points(batch, maximum):
    require(isinstance(batch, list) and 1 <= len(batch) <= maximum)
    for point in batch:
        require(isinstance(point, list) and len(point) == 2 and all(type(i) is int for i in point))
        integer(point[0], 0, 639)
        integer(point[1], 0, 479)


def validate(ops):
    require(isinstance(ops, list) and 1 <= len(ops) <= 500)
    count = 0
    for stroke in ops:
        require(isinstance(stroke, list) and len(stroke) == 3)
        require(type(stroke[0]) is int and 0 <= stroke[0] < 20)
        require(type(stroke[1]) is int and (stroke[1] in WIDTHS or stroke[1] == 0))
        points(stroke[2], 20000)
        if stroke[1] == 0:
            require(len(stroke[2]) == 1)
        count += len(stroke[2])
    data = json.dumps(ops, separators=(',', ':')).encode()
    require(count <= 20000 and len(data) <= 524288)
    return data
