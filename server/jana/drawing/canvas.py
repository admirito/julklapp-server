"""Fonts, text and PNG output shared by every page and card."""

import collections.abc
import functools
import io
import pathlib
import typing

import PIL.Image
import PIL.ImageDraw
import PIL.ImageFont
import qrcode

from jana import config

#: The Kindle in portrait, 300 pixels per inch.
WIDTH, HEIGHT = 1264, 1680
#: The bottom of every picture stays white; the Kindle writes its own short notes there.
STRIP = 60
#: The last row a picture may use.
BOTTOM = HEIGHT - STRIP
#: Left and right margin of pages and cards.
MARGIN = 60

WHITE, BLACK = 255, 0
#: For second-rank text. Darker than it looks on a monitor: e-ink has little contrast.
GRAY = 68
LIGHT = 187

#: The fonts KOReader uses too, so our pages and the Kindle's own screens look alike.
SANS = "NotoSans-Regular.ttf"
SANS_BOLD = "NotoSans-Bold.ttf"
SERIF = "NotoSerif-Regular.ttf"
SERIF_BOLD = "NotoSerif-Bold.ttf"
SERIF_ITALIC = "NotoSerif-Italic.ttf"
#: Has chess pieces and arrows.
SYMBOLS = "DejaVuSans.ttf"

type Font = PIL.ImageFont.FreeTypeFont
type Align = typing.Literal["left", "center", "right"]

_ANCHORS: dict[Align, str] = {"left": "la", "center": "ma", "right": "ra"}


@functools.cache
def font(name: str, size: int) -> Font:
    """A bundled font at a size in pixels."""
    return PIL.ImageFont.truetype(str(config.PACKAGE / "fonts" / name), size=size)


@functools.cache
def has(name: str, char: str) -> bool:
    """Whether a font can draw a character, instead of an empty box."""
    face = font(name, 40)
    return char.isspace() or bytes(face.getmask(char)) != bytes(face.getmask("\uffff"))


def writable(text: str, name: str) -> tuple[str, str]:
    """(text, font) for a text that somebody typed. Letters that our font lacks, such as Farsi,
    move the whole text to the font that has most of them; pictures such as emoji are dropped."""
    if not all(has(name, char) for char in text):
        name = SYMBOLS
        text = "".join(char for char in text if has(name, char))
    return " ".join(text.split()), name


def blank() -> tuple[PIL.Image.Image, PIL.ImageDraw.ImageDraw]:
    """A white page and the pen for it."""
    image = PIL.Image.new("L", (WIDTH, HEIGHT), WHITE)
    return image, PIL.ImageDraw.Draw(image)


def wrap(text: str, face: Font, width: int) -> list[str]:
    """Lines no wider than `width`. Line breaks of the text stay."""
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            longer = f"{line} {word}" if line else word
            if line and face.getlength(longer) > width:
                lines.append(line)
                line = word
            else:
                line = longer
        lines.append(line)
    return lines


def shorten(text: str, face: Font, width: float) -> str:
    """The text, cut with "…" if it is wider than `width`."""
    if face.getlength(text) <= width:
        return text
    while text and face.getlength(text + "…") > width:
        text = text[:-1].rstrip(" ,/-(")
    return text + "…"


def paragraph(
    pen: PIL.ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    face: Font,
    width: int,
    *,
    spacing: float = 1.35,
    align: Align = "left",
    fill: int = BLACK,
) -> int:
    """Wrapped text whose top left, center or right is `xy`; returns the y below it."""
    x, y = xy
    for line in wrap(text, face, width):
        pen.text((x, y), line, font=face, fill=fill, anchor=_ANCHORS[align])
        y += round(face.size * spacing)
    return y


def largest_font(
    text: str, name: str, box: tuple[int, int], sizes: collections.abc.Iterable[int], spacing: float
) -> Font:
    """The first of `sizes` whose wrapped text fits the box; the last one if none does."""
    face = None
    for size in sizes:
        face = font(name, size)
        lines = wrap(text, face, box[0])
        wide = any(face.getlength(line) > box[0] for line in lines)  # one long word
        if not wide and len(lines) * size * spacing <= box[1]:
            return face
    assert face is not None
    return face


def line(text: str) -> PIL.Image.Image:
    """One line of text for a phone page, three times as large as it is shown there."""
    face = font(SANS, 54)
    image = PIL.Image.new("L", (round(face.getlength(text)) + 4, 78), WHITE)
    PIL.ImageDraw.Draw(image).text((2, 58), text, font=face, fill=BLACK, anchor="ls")
    return image


def qr_code(data: str, module: int, border: int = 4) -> PIL.Image.Image:
    """A QR code with `module` pixels per square and its white border."""
    code = qrcode.QRCode(error_correction=qrcode.ERROR_CORRECT_M, box_size=module, border=border)
    code.add_data(data)
    return code.make_image().get_image().convert("L")


def photo_size(file: pathlib.Path, box: tuple[int, int]) -> tuple[int, int]:
    """How large a picture from a file becomes in a box."""
    with PIL.Image.open(file) as opened:
        width, height = opened.size
    scale = min(box[0] / width, box[1] / height)
    return round(width * scale), round(height * scale)


def photo(file: pathlib.Path, box: tuple[int, int]) -> PIL.Image.Image:
    """A picture from a file, as large as the box allows, dithered to the panel's 16 levels."""
    with PIL.Image.open(file) as opened:
        picture = opened.convert("L")
    levels = PIL.Image.new("P", (1, 1))
    levels.putpalette([level * 17 for level in range(16) for _ in range(3)])
    large = picture.resize(photo_size(file, box), PIL.Image.Resampling.LANCZOS).convert("RGB")
    return large.quantize(palette=levels, dither=PIL.Image.Dither.FLOYDSTEINBERG).convert("L")


def png(image: PIL.Image.Image) -> bytes:
    """The page as the Kindle wants it: 8-bit gray in the panel's 16 levels, the strip white.
    Text is rounded to the nearest level, which keeps its edges crisp."""
    if image.size != (WIDTH, HEIGHT):
        raise ValueError(f"a page must be {WIDTH}x{HEIGHT}, not {image.size}")
    image = image.point([round(level / 17) * 17 for level in range(256)])
    PIL.ImageDraw.Draw(image).rectangle((0, BOTTOM, WIDTH, HEIGHT), fill=WHITE)
    return small_png(image)


def small_png(image: PIL.Image.Image) -> bytes:
    """Any picture as PNG bytes. `optimize` would save 8% and take five times as long."""
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()
