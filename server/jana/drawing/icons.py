"""Weather pictures as clean black-and-white drawings, at any size."""

import collections.abc
import functools
import math

import PIL.Image
import PIL.ImageDraw

from jana import models
from jana.drawing import canvas

#: Icons are drawn on a 100x100 grid, this many times larger than needed, then scaled down.
OVERSAMPLE = 4

#: Left, top, right, bottom of the cloud's three bumps, and its flat base.
CLOUD = ((8, 38, 48, 78), (28, 18, 74, 64), (56, 36, 94, 78))
CLOUD_BASE = (28, 54, 75, 78)

type Pen = PIL.ImageDraw.ImageDraw
type Scale = collections.abc.Callable[[float], float]


def _cloud(pen: Pen, s: Scale, dx: float, dy: float, size: float, fill: int) -> None:
    line = 2.6
    for grow, color in ((line, canvas.BLACK), (-line, fill)):
        for left, top, right, bottom in CLOUD:
            pen.ellipse(
                (
                    s(dx + left * size - grow),
                    s(dy + top * size - grow),
                    s(dx + right * size + grow),
                    s(dy + bottom * size + grow),
                ),
                fill=color,
            )
        left, top, right, bottom = CLOUD_BASE
        base = (dx + left * size, dy + top * size, dx + right * size, dy + bottom * size + grow)
        pen.rectangle([s(value) for value in base], fill=color)


def _sun(pen: Pen, s: Scale, x: float, y: float, r: float) -> None:
    for i in range(8):
        angle = i * math.pi / 4
        ray = [
            (s(x + math.cos(angle) * r * reach), s(y + math.sin(angle) * r * reach))
            for reach in (1.45, 2.0)
        ]
        pen.line(ray, fill=canvas.BLACK, width=round(s(5.2)))
    pen.ellipse((s(x - r), s(y - r), s(x + r), s(y + r)), fill=canvas.BLACK)
    inner = r - 5.2
    pen.ellipse((s(x - inner), s(y - inner), s(x + inner), s(y + inner)), fill=canvas.WHITE)


def _moon(pen: Pen, s: Scale, x: float, y: float, r: float) -> None:
    pen.ellipse((s(x - r), s(y - r), s(x + r), s(y + r)), fill=canvas.BLACK)
    cut = r * 0.86
    x, y = x + r * 0.45, y - r * 0.3
    pen.ellipse((s(x - cut), s(y - cut), s(x + cut), s(y + cut)), fill=canvas.WHITE)


def _drops(pen: Pen, s: Scale, columns: tuple[int, ...], length: float, width: float) -> None:
    for i, x in enumerate(columns):
        top = 73 + (i % 2) * 5
        pen.line(
            [(s(x), s(top)), (s(x - length * 0.35), s(top + length))],
            fill=canvas.BLACK,
            width=round(s(width)),
        )


def _flakes(pen: Pen, s: Scale) -> None:
    for x, y in ((28, 79), (50, 86), (72, 79)):
        for i in range(3):
            angle = i * math.pi / 3
            dx, dy = math.cos(angle) * 7.5, math.sin(angle) * 7.5
            pen.line(
                [(s(x - dx), s(y - dy)), (s(x + dx), s(y + dy))],
                fill=canvas.BLACK,
                width=round(s(3.2)),
            )


@functools.lru_cache(maxsize=64)
def weather(sky: models.Sky, is_day: bool, size: int) -> PIL.Image.Image:
    """The picture of a sky, `size` pixels square."""
    image = PIL.Image.new("L", (size * OVERSAMPLE, size * OVERSAMPLE), canvas.WHITE)
    pen = PIL.ImageDraw.Draw(image)
    factor = size * OVERSAMPLE / 100

    def s(value: float) -> float:
        return value * factor

    if sky == "clear":
        _sun(pen, s, 50, 50, 22) if is_day else _moon(pen, s, 50, 50, 32)
    elif sky == "partly":
        _sun(pen, s, 66, 34, 15) if is_day else _moon(pen, s, 70, 32, 20)
        _cloud(pen, s, 2, 16, 0.82, canvas.WHITE)
    elif sky == "cloudy":
        _cloud(pen, s, 34, 2, 0.62, canvas.LIGHT)
        _cloud(pen, s, 2, 16, 0.82, canvas.WHITE)
    elif sky == "fog":
        _cloud(pen, s, 9, -10, 0.82, canvas.WHITE)
        for i, (left, right) in enumerate(((10, 80), (22, 92), (10, 74))):
            y = 68 + i * 11
            pen.line([(s(left), s(y)), (s(right), s(y))], fill=canvas.BLACK, width=round(s(4.4)))
    else:
        dark = sky in ("heavy_rain", "thunder")
        _cloud(pen, s, 5, -9, 0.9, canvas.LIGHT if dark else canvas.WHITE)
        if sky == "drizzle":
            _drops(pen, s, (36, 56, 76), 11, 3.6)
        elif sky == "rain":
            _drops(pen, s, (30, 48, 66, 84), 18, 4.4)
        elif sky == "heavy_rain":
            _drops(pen, s, (26, 40, 54, 68, 82), 21, 5.4)
        elif sky == "ice":
            _drops(pen, s, (34, 60), 18, 4.4)
            for x in (46, 74):
                pen.ellipse((s(x - 5), s(80), s(x + 5), s(90)), fill=canvas.BLACK)
        elif sky == "snow":
            _flakes(pen, s)
        elif sky == "thunder":
            bolt = ((56, 58), (38, 80), (50, 80), (43, 98), (66, 73), (53, 73), (62, 58))
            pen.polygon([(s(x), s(y)) for x, y in bolt], fill=canvas.BLACK)
    return image.resize((size, size), PIL.Image.Resampling.LANCZOS)


def star(pen: Pen, x: float, y: float, r: float, fill: int = canvas.BLACK) -> None:
    """A five-pointed star around a point."""
    points = []
    for i in range(10):
        reach = r if i % 2 == 0 else r * 0.45
        angle = -math.pi / 2 + i * math.pi / 5
        points.append((x + reach * math.cos(angle), y + reach * math.sin(angle)))
    pen.polygon(points, fill=fill)
