"""Text for the offline cards: measured before it is drawn, so that it can be as large as its card
allows.

A letter that a font lacks comes from another one. A letter that no font has, and a text that fits
in no size, raise `ValueError`: the cards are drawn in advance, so somebody can still correct them.
"""

import collections.abc
import functools
import itertools
import pathlib
import re
import typing

import PIL.ImageDraw

from jana.drawing import canvas
from jana.drawing.canvas import Font

type Pen = PIL.ImageDraw.ImageDraw
type Align = typing.Literal["left", "center"]

#: For Persian words in another text.
NASKH = "NotoNaskhArabic-Regular.ttf"
#: For Persian verse. Its name says Urdu, but it has every Persian letter.
NASTALIQ = "NotoNastaliqUrdu-Regular.ttf"
#: Letters of Naskh look smaller than ours of the same size.
_GROWN = {NASKH: 1.25}


# --- a line ----------------------------------------------------------------------------------


def _runs(text: str, face: Font) -> list[tuple[str, Font]]:
    """The text cut where the font changes. Every word takes the first font with all its letters;
    neighbors in one font stay together, so that a phrase in Persian keeps its direction. A space
    between two fonts belongs to neither, or it would end up on the wrong side of the Persian."""
    runs: list[tuple[str, str]] = []
    own = pathlib.Path(str(face.path)).name
    for space, word in re.findall(r"(\s*)(\S+)|\s+$", text):
        for name in (own, NASKH, canvas.SYMBOLS):
            if all(canvas.has(name, char) for char in word):
                break
        else:
            raise ValueError(f"no font has all letters of {word!r}")
        if runs and runs[-1][1] == name:
            runs[-1] = (runs[-1][0] + space + word, name)
        else:
            runs += [(space, own), (word, name)] if space else [(word, name)]
    return [(run, canvas.font(name, round(face.size * _GROWN.get(name, 1)))) for run, name in runs]


@functools.lru_cache(50_000)
def length(text: str, face: Font) -> float:
    """The width of a line of text."""
    return sum(one.getlength(run) for run, one in _runs(text, face))


def write(
    pen: Pen, x: float, baseline: float, text: str, face: Font, align: Align = "left", fill: int = 0
) -> None:
    """One line of text; `x` is its left end or its center."""
    if align == "center":
        x -= length(text, face) / 2
    for run, one in _runs(text, face):
        pen.text((x, baseline), run, font=one, fill=fill, anchor="ls")
        x += one.getlength(run)


def write_persian(
    pen: Pen, right: float, baseline: float, text: str, face: Font, width: float
) -> None:
    """One half of a Persian verse, from `right` to the left, stretched to `width` by its spaces.

    The font joins the letters by itself. Do not tell it that the language is Persian ("fa"): then
    it puts the small mark of the Arabic kaf into the last letter of words such as "یک".
    """
    words = text.replace("\u00a0", " ").split(" ")
    lengths = [face.getlength(word) for word in words]
    space = (width - sum(lengths)) / max(1, len(words) - 1)
    for word, long in zip(words, lengths, strict=True):
        pen.text((right, baseline), word, font=face, fill=0, anchor="rs", direction="rtl")
        right -= long + space


# --- a block of lines ------------------------------------------------------------------------

#: Before the rest of a line of a poem.
INDENT = "\N{EM SPACE}"
#: A number that is no year, before a word.
_COUNTED = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d+)?) (?=[^\W\d_])")
#: A line may end after a space, or after the hyphen of a long compound.
_BREAKS = re.compile(r"(?<= )|(?<=[^\W\d_]{5}-)(?=[^\W\d_]{5})")


def _wrap(text: str, face: Font, width: float) -> list[str]:
    lines = [""]
    for word in _BREAKS.split(text):
        if lines[-1] and length((lines[-1] + word).rstrip(" "), face) > width:
            lines.append("")
        lines[-1] += word
    return [line.strip(" ") for line in lines]


def _balanced(text: str, face: Font, width: float) -> list[str]:
    """Wrapped into as few lines as possible, with all of them about equally long."""
    lines = _wrap(text, face, width)
    low, high = width / 2, width
    while len(lines) > 1 and high - low > 8:
        middle = (low + high) / 2
        tighter = _wrap(text, face, middle)
        if len(tighter) == len(lines) and max(length(line, face) for line in tighter) <= middle:
            lines, high = tighter, middle
        else:
            low = middle
    return lines


def _turned(line: str, face: Font, width: float) -> list[str]:
    """A line of a poem. What does not fit goes on below it, indented, as in a printed book."""
    first = _wrap(line, face, width)[0]
    rest = line[len(first) :].strip(" ")
    if not rest:
        return [first]
    return [first, *(INDENT + part for part in _wrap(rest, face, width - length(INDENT, face)))]


class Block(typing.NamedTuple):
    """Wrapped text that knows its size. An empty line is a gap of half a line."""

    lines: list[str]
    face: Font
    #: From one line to the next.
    step: int

    @property
    def height(self) -> int:
        return sum(self.step if line else self.step // 2 for line in self.lines)

    @property
    def width(self) -> float:
        return max(length(line, self.face) for line in self.lines)

    def draw(self, pen: Pen, x: float, y: int, align: Align = "left", fill: int = 0) -> int:
        """Draw it with its top at `y`; `x` is its left side or its center. Returns the y below."""
        for line in self.lines:
            if line:
                baseline = y + self.step / 2 + self.face.size * 0.36
                write(pen, x, baseline, line, self.face, align, fill)
            y += self.step if line else self.step // 2
        return y


def is_verse(text: str) -> bool:
    """Whether the line breaks are those of a poem, not of paragraphs."""
    lines = [line for line in text.split("\n") if line.strip()]
    return len(lines) > 2 and max(map(len, lines)) < 60


def block(text: str, face: Font, width: float, spacing: float, *, balanced: bool = False) -> Block:
    """Wrap a text. Paragraphs get a gap between them; a poem has one only between its stanzas."""
    # A dash stays at the end of its line, and a number with what it counts.
    text = _COUNTED.sub("\\1\u00a0", text)
    text = text.strip().replace(" – ", " – ").replace(" — ", " — ")
    parts = re.split(r"\n" if is_verse(text) else r"\n+", text)
    wrapped = _turned if is_verse(text) else _balanced if balanced else _wrap
    lines: list[str] = []
    for part in parts:
        if lines and lines[-1] and not (is_verse(text) and part.strip()):
            lines.append("")
        if part.strip():
            lines += wrapped(re.sub(" +", " ", part.strip(" ")), face, width)
    return Block(lines, face, round(face.size * spacing))


def faults(wrapped: Block, text: str) -> int:
    """How far a text is from looking good: 0 is best. In a poem, how often one of its lines goes on
    below; in any other text 1 if a short word is alone on a line."""
    if is_verse(text):
        turns = [line.startswith(INDENT) for line in wrapped.lines]
        return max(len(list(run)) if turned else 0 for turned, run in itertools.groupby(turns))
    lengths = [length(line, wrapped.face) for line in wrapped.lines if line]
    return int(min(lengths) <= wrapped.width * 0.4)


def fit(
    text: str,
    name: str,
    box: tuple[float, float],
    sizes: collections.abc.Iterable[int],
    spacing: float,
    *,
    balanced: bool = False,
) -> Block:
    """The text in the first of `sizes` that fits the box and looks good there; if none looks good,
    in the first of the best."""
    fitting = []
    for size in sizes:
        one = block(text, canvas.font(name, size), box[0], spacing, balanced=balanced)
        if one.height <= box[1] and one.width <= box[0]:
            fitting.append((faults(one, text), one))
            if not fitting[-1][0]:
                break
    if not fitting:
        raise ValueError(f"too long for its place: {text[:60]!r}")
    return min(fitting, key=lambda pair: pair[0])[1]
