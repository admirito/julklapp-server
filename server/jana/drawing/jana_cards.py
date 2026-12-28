"""The cards in Jana's voice: the gift card, the start, the goodbye, "please charge me", and the
picture for the Kindle's Library. Drawings only, no photos."""

import urllib.parse

import PIL.Image
import PIL.ImageDraw

from jana import texts
from jana.drawing import canvas, icons, typeset
from jana.models import LANGS, Lang

MARGIN = 100
TEXT_WIDTH = canvas.WIDTH - 2 * MARGIN
MIDDLE = canvas.WIDTH // 2

type Pen = PIL.ImageDraw.ImageDraw


# --- drawings --------------------------------------------------------------------------------


def _gift(pen: Pen, x: float, top: float, size: float) -> None:
    """A wrapped present around `x`: paper with dots, a ribbon and a bow."""

    def box(left: float, upper: float, right: float, lower: float) -> list[float]:
        return [x + left * size, top + upper * size, x + right * size, top + lower * size]

    line = max(3, round(size * 0.016))
    pen.rounded_rectangle(
        box(-0.42, 0.46, 0.42, 1.0), radius=size * 0.02, fill=canvas.WHITE, outline=0, width=line
    )
    for row in range(3):
        for column in range(-3, 4):
            dot_x = (column + (row % 2) * 0.5) * 0.12
            if 0.1 < abs(dot_x) < 0.39:
                y = 0.585 + row * 0.14
                pen.ellipse(box(dot_x - 0.017, y - 0.017, dot_x + 0.017, y + 0.017), fill=0)
    pen.rectangle(box(-0.07, 0.46, 0.07, 1.0), fill=0)
    pen.rounded_rectangle(
        box(-0.47, 0.3, 0.47, 0.46), radius=size * 0.02, fill=canvas.LIGHT, outline=0, width=line
    )
    pen.rectangle(box(-0.07, 0.3, 0.07, 0.46), fill=0)
    for side in (-1, 1):
        loop = [(0, 0.27), (side * 0.12, 0.06), (side * 0.3, 0.04), (side * 0.31, 0.2), (0, 0.29)]
        thick = size * 0.025
        for dot_x, dot_y in _curve([(x + a * size, top + b * size) for a, b in loop]):
            pen.ellipse([dot_x - thick, dot_y - thick, dot_x + thick, dot_y + thick], fill=0)
    pen.ellipse(box(-0.06, 0.2, 0.06, 0.32), fill=0)


def _curve(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """A smooth line through the points (Catmull-Rom)."""
    padded = [points[0], *points, points[-1]]
    smooth = []
    for before, start, end, after in zip(padded, padded[1:], padded[2:], padded[3:], strict=False):
        for step in range(41):
            t = step / 40
            smooth.append(
                tuple(
                    0.5
                    * (
                        2 * b
                        + (c - a) * t
                        + (2 * a - 5 * b + 4 * c - d) * t * t
                        + (3 * b - a - 3 * c + d) * t**3
                    )
                    for a, b, c, d in zip(before, start, end, after, strict=True)
                )
            )
    return [(point[0], point[1]) for point in smooth]


def _tree(pen: Pen, x: float, top: float, size: float) -> None:
    """A Christmas tree around `x` with a star on top and a few candles of light."""

    def at(dx: float, dy: float) -> tuple[float, float]:
        return x + dx * size, top + dy * size

    pen.rectangle([*at(-0.05, 0.86), *at(0.05, 1.0)], fill=0)
    for upper, lower, half in ((0.5, 0.88, 0.38), (0.3, 0.66, 0.3), (0.12, 0.44, 0.21)):
        pen.polygon(
            [at(0, upper), at(-half, lower), at(half, lower)], fill=0, outline=canvas.WHITE, width=5
        )
    baubles = ((-0.05, 0.34), (0.1, 0.4), (-0.15, 0.56), (0.07, 0.58), (-0.22, 0.79), (0.0, 0.76),
               (0.21, 0.81))  # fmt: skip
    for dx, dy in baubles:
        left, upper = at(dx - 0.024, dy - 0.024)
        right, lower = at(dx + 0.024, dy + 0.024)
        pen.ellipse([left, upper, right, lower], fill=canvas.WHITE)
    icons.star(pen, *at(0, 0.08), size * 0.1)


def _sky(pen: Pen, stars: tuple[tuple[int, int, int], ...]) -> None:
    for x, y, r in stars:
        icons.star(pen, x, y, r)


def _signature(pen: Pen, lang: Lang) -> None:
    face = canvas.font(canvas.SERIF_ITALIC, 64)
    position = (canvas.WIDTH - MARGIN, canvas.BOTTOM - 130)
    pen.text(position, texts.t("from_jana", lang), font=face, fill=0, anchor="ra")


# --- cards -----------------------------------------------------------------------------------


def gift_card() -> PIL.Image.Image:
    """The first thing anybody sees: the sleep screen of the Kindle in its box, in both
    languages, because nobody knows yet who wins it."""
    image, pen = canvas.blank()
    face = canvas.font(canvas.SERIF_BOLD, 92)
    pen.text((MIDDLE, 70), texts.t("site", "de"), font=face, fill=0, anchor="ma")
    _gift(pen, MIDDLE, 220, 430)
    _sky(pen, ((230, 330, 34), (1030, 300, 26), (170, 560, 22), (1090, 580, 38)))

    y = 720
    for lang in LANGS:
        face = canvas.font(canvas.SERIF if lang == "de" else canvas.SERIF_ITALIC, 50)
        story = texts.t("gift_story", lang)
        y = canvas.paragraph(pen, (MARGIN, y), story, face, TEXT_WIDTH)
        bold = canvas.font(canvas.SERIF_BOLD, 50)
        y = canvas.paragraph(pen, (MARGIN, y + 8), texts.t("gift_press", lang), bold, TEXT_WIDTH)
        if lang == "de":
            pen.line([(MARGIN, y + 22), (canvas.WIDTH - MARGIN, y + 22)], fill=0, width=3)
            y += 44
    return image


def stamped(card: PIL.Image.Image) -> PIL.Image.Image:
    """The gift card of the Zweitschrift: the same card with a stamp across the present."""
    # Twice as large as on the card, so that it stays smooth when it is turned.
    width, height = 940, 600
    stamp = PIL.Image.new("LA", (width, height))
    pen = PIL.ImageDraw.Draw(stamp)
    paper, ink = (canvas.WHITE, 255), (canvas.BLACK, 255)
    pen.rounded_rectangle((0, 0, width - 1, height - 1), radius=80, fill=paper)
    pen.rounded_rectangle((6, 6, width - 7, height - 7), radius=72, outline=ink, width=14)
    pen.rounded_rectangle((36, 36, width - 36, height - 36), radius=52, outline=ink, width=4)
    pen.line((120, 436, width - 120, 436), fill=ink, width=4)
    looks = ((canvas.SANS_BOLD, 100, 156), (canvas.SERIF_ITALIC, 76, 248),
             (typeset.NASKH, 116, 380), (canvas.SERIF, 68, 520))  # fmt: skip
    for text, (font, size, baseline) in zip(texts.STAMP, looks, strict=True):
        face = canvas.font(font, size)
        pen.text((width / 2, baseline), text, font=face, fill=ink, anchor="ms")

    stamp = stamp.rotate(9, expand=True, resample=PIL.Image.Resampling.BICUBIC)
    stamp = stamp.resize((stamp.width // 2, stamp.height // 2), PIL.Image.Resampling.LANCZOS)
    result = card.copy()
    result.paste(stamp, (canvas.WIDTH - stamp.width - 28, 330), stamp)
    return result


def starter(code: str, public_url: str, christmas: bool, lang: Lang) -> PIL.Image.Image:
    """How to set the Kindle up: scan the code, or type the short address."""
    image, pen = canvas.blank()
    greeting = texts.t("starter_christmas" if christmas else "starter_welcome", lang)
    pen.text((MIDDLE, 46), greeting, font=canvas.font(canvas.SERIF_BOLD, 108), fill=0, anchor="ma")
    _tree(pen, 235, 236, 400)
    _sky(pen, ((90, 300, 18), (400, 330, 24), (92, 470, 24)))
    face = canvas.font(canvas.SANS, 48)
    steps = texts.t("starter_steps", lang) + "\n" + texts.t("starter_why", lang)
    canvas.paragraph(pen, (470, 226), steps, face, 740, spacing=1.45)

    qr = canvas.qr_code(f"{public_url}/s/{code}", module=20, border=2)
    if qr.width > 680:  # a long development address
        qr = canvas.qr_code(f"{public_url}/s/{code}", module=16, border=2)
    image.paste(qr, (MIDDLE - qr.width // 2, 680))
    y = 680 + qr.height + 10
    small = canvas.font(canvas.SANS, 40)
    pen.text((MIDDLE, y), texts.t("starter_or", lang), font=small, fill=0, anchor="ma")
    bold = canvas.font(canvas.SANS_BOLD, 56)
    address = urllib.parse.urlsplit(public_url).netloc
    pen.text((MIDDLE, y + 56), address, font=bold, fill=0, anchor="ma")
    shown = texts.t("starter_code", lang, code=f"{code[:4]}-{code[4:]}")
    pen.text((MIDDLE, y + 134), shown, font=bold, fill=0, anchor="ma")
    return image


def farewell(lang: Lang) -> PIL.Image.Image:
    """The goodbye of the online part."""
    image, pen = canvas.blank()
    title = canvas.font(canvas.SERIF_BOLD, 140)
    pen.text((MIDDLE, 120), texts.t("farewell_title", lang), font=title, fill=0, anchor="ma")
    _gift(pen, MIDDLE, 370, 470)
    _sky(pen, ((220, 480, 36), (1040, 450, 28), (160, 750, 24), (1100, 770, 40)))
    face = canvas.font(canvas.SERIF, 60)
    canvas.paragraph(pen, (MARGIN, 930), texts.t("farewell", lang), face, TEXT_WIDTH, spacing=1.45)
    _signature(pen, lang)
    return image


def charge(lang: Lang) -> PIL.Image.Image:
    """An almost empty battery: the last picture before the Kindle goes flat."""
    image, pen = canvas.blank()
    left, top, right, bottom = 342, 330, 882, 630
    pen.rounded_rectangle((left, top, right, bottom), radius=44, outline=0, width=18)
    pen.rounded_rectangle((right + 10, top + 90, right + 56, bottom - 90), radius=14, fill=0)
    pen.rounded_rectangle((left + 44, top + 44, left + 104, bottom - 44), radius=12, fill=0)
    title = canvas.font(canvas.SERIF_BOLD, 96)
    pen.text((MIDDLE, 790), texts.t("charge_title", lang), font=title, fill=0, anchor="ma")
    face = canvas.font(canvas.SERIF, 60)
    canvas.paragraph(pen, (MARGIN, 980), texts.t("charge", lang), face, TEXT_WIDTH, spacing=1.45)
    _signature(pen, lang)
    return image


def library_icon() -> PIL.Image.Image:
    """The cover in the Kindle's Library, 600x800."""
    image = PIL.Image.new("L", (600, 800), canvas.WHITE)
    pen = PIL.ImageDraw.Draw(image)
    pen.rectangle((0, 0, 599, 799), outline=0, width=8)
    _gift(pen, 300, 70, 400)
    _sky(pen, ((86, 150, 26), (520, 130, 20), (530, 330, 14)))
    pen.text((300, 490), "Jana", font=canvas.font(canvas.SERIF_BOLD, 150), fill=0, anchor="ma")
    face = canvas.font(canvas.SANS, 44)
    pen.text((300, 690), "Tippen · Tap", font=face, fill=0, anchor="ma")
    return image
