"""The layouts of the offline cards. Every function returns the pages of one card, such as a
question and its answer.

They belong to one family: a label between two stars on top, one thing in the middle, and one small
line at the bottom, which is the source, or on a question the hint where its answer is. A question
never shows its source, because that often gives the answer away.

A question with an answer and one without must not look alike: the second one is in a speech bubble.
"""

import math
import pathlib

import PIL.Image
import PIL.ImageDraw

from jana import puzzles, texts
from jana.drawing import canvas, icons, typeset
from jana.drawing.canvas import SANS, SANS_BOLD, SERIF, SERIF_BOLD, Font
from jana.drawing.typeset import Pen
from jana.models import Lang

type Page = PIL.Image.Image

MARGIN = 84
TEXT_WIDTH = canvas.WIDTH - 2 * MARGIN
MIDDLE = canvas.WIDTH // 2
#: Where a card's own content starts and ends, between its label and its bottom line.
TOP, FLOOR = 140, canvas.BOTTOM - 64

#: Text to be read while walking past, in a few steps so that the cards resemble each other.
LARGE = (132, 118, 106, 96, 86, 78, 70, 62, 56)
#: The same for a claim, below the words that ask whether it is true.
CLAIM = tuple(size for size in LARGE if size <= 96)
#: A question and an answer under a picture.
ASKED, ANSWERED = (78, 70, 62, 56, 50, 46), (56, 50, 46)
#: Text to be read with the Kindle in the hand. The last one puts 1000 characters on a page.
STORY = (70, 66, 62, 58, 54, 51, 48, 46, 44, 42)


# --- the frame -------------------------------------------------------------------------------


def _page(label: str) -> tuple[Page, Pen]:
    """An empty card with its label between two stars."""
    image, pen = canvas.blank()
    face = canvas.font(SANS, 40)
    typeset.write(pen, MIDDLE, 92, label, face, "center")
    for side in (-1, 1):
        icons.star(pen, MIDDLE + side * (typeset.length(label, face) / 2 + 42), 79, 17)
    return image, pen


def _source(pen: Pen, source: str) -> None:
    """The credit, on a second line if it is long."""
    sizes = (28, 26, 24, 22)
    lines = typeset.fit(source, SANS, (TEXT_WIDTH, 2 * 28 * 1.3), sizes, 1.3, balanced=True)
    lines.draw(pen, MIDDLE, canvas.BOTTOM - 10 - lines.height, "center", fill=canvas.GRAY)


def _hint(pen: Pen, lang: Lang, key: str = "answer_next") -> None:
    text = texts.t(key, lang)
    typeset.write(pen, MIDDLE, canvas.BOTTOM - 20, text, canvas.font(SANS, 34), "center")


def _large(pen: Pen, text: str, top: int, sizes: tuple[int, ...] = LARGE) -> None:
    """Text as large as the space below `top` allows, a little above its middle."""
    room = FLOOR - 24 - top
    block = typeset.fit(text, SERIF, (TEXT_WIDTH, room), sizes, 1.36, balanced=True)
    block.draw(pen, MIDDLE - block.width / 2, top + round((room - block.height) * 0.45))


def _illustrated(
    image: Page, pen: Pen, file: pathlib.Path, text: str, top: int, sizes: tuple[int, ...]
) -> None:
    """A picture with a text under it, together in the middle of the space below `top`."""
    words = typeset.fit(text, SERIF, (TEXT_WIDTH, 470), sizes, 1.36, balanced=True)
    room = FLOOR - 20 - top - words.height - 40
    photo = canvas.photo(file, (canvas.WIDTH - 2 * 40, room))
    y = top + (room - photo.height) // 2
    image.paste(photo, (MIDDLE - photo.width // 2, y))
    words.draw(pen, MIDDLE, y + photo.height + 40, "center")


# --- short texts, questions ------------------------------------------------------------------


def short(label: str, text: str, source: str) -> list[Page]:
    """A few sentences that can be read from across the room."""
    image, pen = _page(label)
    _large(pen, text, TOP)
    _source(pen, source)
    return [image]


def talk(label: str, text: str, lang: Lang) -> list[Page]:
    """A question that has no answer, in a speech bubble."""
    image, pen = _page(label)
    left, top, right, bottom = 60, 150, canvas.WIDTH - 60, 1370
    pen.rounded_rectangle((left, top, right, bottom), radius=90, outline=0, width=7)
    tail = [(300, bottom - 3), (300, bottom + 110), (470, bottom - 3)]
    pen.polygon([(304, bottom - 8), *tail, (466, bottom - 8)], fill=canvas.WHITE)
    pen.line(tail, fill=0, width=7, joint="curve")
    room = (right - left - 130, bottom - top - 120)
    block = typeset.fit(text, SERIF, room, LARGE, 1.36, balanced=True)
    block.draw(pen, MIDDLE - block.width / 2, top + (bottom - top - block.height) // 2 - 10)
    _hint(pen, lang, "no_answer")
    return [image]


def _claim(label: str, claim: str) -> tuple[Page, Pen]:
    """A claim below a label that asks whether it is true. The label is the largest thing on the
    card, so that nobody who walks past takes the claim for a fact."""
    image, pen = canvas.blank()
    asked = typeset.fit(label, SERIF_BOLD, (TEXT_WIDTH, 190), range(130, 90, -2), 1.3)
    y = asked.draw(pen, MIDDLE, 110, "center") + 40
    pen.line([(MARGIN, y), (canvas.WIDTH - MARGIN, y)], fill=0, width=6)
    _large(pen, claim, y + 40, CLAIM)
    return image, pen


def qa(
    label: str,
    asked: str,
    answer: str,
    source: str,
    lang: Lang,
    file: pathlib.Path | None = None,
    answer_file: pathlib.Path | None = None,
) -> list[Page]:
    """A question and its answer. The answer repeats the question, small."""
    if label.endswith("?") and "?" not in asked:
        first, pen = _claim(label, asked)
    else:
        first, pen = _page(label)
        if file:
            _illustrated(first, pen, file, asked, TOP, ASKED)
        else:
            _large(pen, asked, TOP)
    _hint(pen, lang)

    second, pen = _page(f"{label} · {texts.t('answer', lang)}")
    again = " ".join(asked.split("\n"))
    recall = typeset.fit(again, SERIF, (TEXT_WIDTH, 420), (50, 46, 42, 38), 1.36, balanced=True)
    top = recall.draw(pen, MIDDLE, TOP + 16, "center", fill=canvas.GRAY) + 30
    pen.line([(MIDDLE - 60, top), (MIDDLE + 60, top)], fill=0, width=4)
    top += 36
    if picture := answer_file or file:
        _illustrated(second, pen, picture, answer, top, ANSWERED)
    else:
        _large(pen, answer, top)
    _source(pen, source)
    return [first, second]


# --- Persian verse ---------------------------------------------------------------------------

#: From the edge of the page to the frame around the verse, from there to the letters, and between
#: the two halves of a verse.
FRAME, INSIDE, BETWEEN = 44, 50, 60
#: How much wider than its longest line a column is, to keep the words apart.
LOOSE = 1.07
#: The sizes of the Persian letters, and how high the frame may become.
NASTALIQ_SIZES, TALL = range(92, 36, -2), 560
#: From one line of Persian to the next, as a multiple of the size.
NASTALIQ_SPACING = 2.3

#: One line of Persian: its right end, its text and the width it is stretched to; and its row.
type Written = tuple[float, str, float, int]


def _wrapped(line: str, face: Font, width: float) -> list[str]:
    """A line of Persian prose, cut into lines of about the same length."""
    words = line.split(" ")
    count = math.ceil(face.getlength(line) * LOOSE / width)
    while True:
        target = face.getlength(line) / count
        lines = [""]
        for word in words:
            longer = f"{lines[-1]} {word}".strip()
            if len(lines) < count and lines[-1]:
                before, after = face.getlength(lines[-1]), face.getlength(longer)
                if after - target > target - before:
                    lines.append(word)
                    continue
            lines[-1] = longer
        if max(map(face.getlength, lines)) * LOOSE <= width:
            return lines
        count += 1


def _placed(lines: list[str], face: Font, room: float) -> list[Written] | None:
    """Where the lines of Persian stand; None if they are too wide.

    One line alone is prose: it is wrapped and centered. Several are the halves of verses. They
    stand side by side, the first half on the right, or the second half below the first one,
    shifted to the left.
    """
    if len(lines) == 1:
        parts = _wrapped(lines[0], face, room)
        widths = [face.getlength(part) * LOOSE for part in parts]
        return [
            (MIDDLE + width / 2, part, width, row)
            for row, (part, width) in enumerate(zip(parts, widths, strict=True))
        ]
    width = max(map(face.getlength, lines)) * LOOSE
    beside = 2 * width + BETWEEN <= room
    if not beside and width > room * 0.84:
        return None
    total = 2 * width + BETWEEN if beside else max(width * 1.2, room * 0.8)
    return [
        (
            MIDDLE + total / 2 - (total - width if number % 2 else 0),
            line,
            width,
            number // 2 if beside else number,
        )
        for number, line in enumerate(lines)
    ]


def _persian(pen: Pen, lines: list[str], top: int) -> int:
    """Persian in a frame, as in a Persian book; returns the y below it."""
    room = canvas.WIDTH - 2 * (FRAME + INSIDE)
    for size in NASTALIQ_SIZES:
        face = canvas.font(typeset.NASTALIQ, size)
        placed = _placed(lines, face, room)
        if placed and (placed[-1][3] + 1) * size * NASTALIQ_SPACING + 2 * INSIDE <= TALL:
            break
    else:
        raise ValueError(f"too long for its place: {lines[0]!r}")

    boxes = [(row, face.getbbox(line, anchor="ls")) for _, line, _, row in placed]
    first = top + INSIDE - min(box[1] for row, box in boxes if row == 0)
    step = round(size * NASTALIQ_SPACING)
    for right, line, width, row in placed:
        typeset.write_persian(pen, right, first + row * step, line, face, width)
    bottom = round(max(first + row * step + box[3] for row, box in boxes) + INSIDE)
    for inset, thick in ((0, 5), (12, 2)):
        frame = (FRAME + inset, top + inset, canvas.WIDTH - FRAME - inset, bottom - inset)
        pen.rectangle(frame, outline=0, width=thick)
    return bottom


def verse(label: str, original: str, title: str, text: str, source: str) -> list[Page]:
    """Persian verse or prose, with its translation below. `title` may be empty."""
    image, pen = _page(label)
    lines = [line.strip() for line in original.split("\n") if line.strip()]
    top = _persian(pen, lines, TOP + 10) + 20
    width = canvas.WIDTH - 2 * canvas.MARGIN
    blocks = []
    if title:
        blocks.append(typeset.fit(title, SERIF_BOLD, (width, 150), range(60, 44, -2), 1.7))
    room = FLOOR - 20 - top - sum(block.height for block in blocks)
    sizes = (84, 78, 72, 66, 62, 58, 54, 50, 47, 45, 43, 41, 39)
    blocks.append(typeset.fit(text, SERIF, (width, room), sizes, 1.42, balanced=True))
    y = top + round((room - blocks[-1].height) * 0.4)
    for block in blocks:
        y = block.draw(pen, MIDDLE - block.width / 2, y)
    _source(pen, source)
    return [image]


# --- stories ---------------------------------------------------------------------------------


def _pages(lines: list[str], step: int, first: int, room: int) -> list[list[str]]:
    """Lines cut into pages: the first has less room, because of the title."""
    pages: list[list[str]] = [[]]
    left = first
    for line in lines:
        height = step if line else step // 2
        if height > left:
            pages.append([])
            left = room
        if line or pages[-1]:
            pages[-1].append(line)
            left -= height
    return pages


def story(label: str, title: str, text: str, source: str) -> list[Page]:
    """A story on as few pages as possible, in the largest letters that fit there."""
    heading = typeset.fit(title, SERIF_BOLD, (TEXT_WIDTH, 200), range(80, 50, -2), 1.25)
    room = FLOOR - TOP
    first = room - heading.height - 28
    tries = []
    for size in STORY:
        body = typeset.block(text, canvas.font(SERIF, size), TEXT_WIDTH, 1.37)
        tries.append((body, _pages(body.lines, body.step, first, room)))
    fewest = min(len(pages) for _, pages in tries)
    tries = [one for one in tries if len(one[1]) == fewest]
    if typeset.is_verse(text):
        tries.sort(key=lambda one: typeset.faults(one[0], text))
    body, pages = tries[0]

    images = []
    for number, lines in enumerate(pages, 1):
        image, pen = _page(f"{label} · {number}/{len(pages)}" if len(pages) > 1 else label)
        part = typeset.Block(lines, body.face, body.step)
        y = TOP
        if len(pages) == 1:
            y += round((first - part.height) * 0.3)
        if number == 1:
            y = heading.draw(pen, MARGIN, y) + 28
        part.draw(pen, MARGIN, y)
        _source(pen, source)
        images.append(image)
    return images


# --- pictures --------------------------------------------------------------------------------

#: The words under a picture: as large as they can be without making the picture smaller.
CAPTION = (66, 62, 58, 54, 50, 46)
#: Between the lines of title, artist and caption.
GAP = 18


def picture(file: pathlib.Path, title: str, by: str, caption: str, source: str) -> list[Page]:
    """A picture as large as the card allows, with its title under it. `by` and `caption` may be
    empty."""
    image, pen = canvas.blank()
    for size in CAPTION:
        parts = [(title, SERIF_BOLD, 58), (by, SERIF, 40), (caption, SERIF, size)]
        blocks = [
            typeset.fit(text, name, (TEXT_WIDTH, 300), range(large, 34, -2), 1.36, balanced=True)
            for text, name, large in parts
            if text
        ]
        words = sum(block.height + GAP for block in blocks)
        box = (canvas.WIDTH - 2 * 30, canvas.BOTTOM - 60 - 30 - 24 - words)
        if canvas.photo_size(file, box)[0] == box[0]:
            break  # the picture is as wide as the card, so the words take nothing away from it
    photo = canvas.photo(file, box)
    y = 30 + (box[1] - photo.height) // 2
    image.paste(photo, (MIDDLE - photo.width // 2, y))
    y += photo.height + 24
    for block in blocks:
        y = block.draw(pen, MIDDLE, y, "center") + GAP
    _source(pen, source)
    return [image]


# --- chess -----------------------------------------------------------------------------------

BOARD = 1040


def _board(image: Page, board: puzzles.Board, white_below: bool, top: int) -> None:
    pen = PIL.ImageDraw.Draw(image)
    size = BOARD // 8
    left = (canvas.WIDTH - BOARD) // 2 + 14
    pieces = canvas.font(canvas.SYMBOLS, round(size * 0.86))
    small = canvas.font(SANS, 32)
    for row in range(8):
        rank = 8 - row if white_below else row + 1
        y = top + row * size
        pen.text((left - 28, y + size / 2), str(rank), font=small, fill=0, anchor="mm")
        for column in range(8):
            number = column if white_below else 7 - column
            x = left + column * size
            dark = (number + rank) % 2 == 1
            pen.rectangle((x, y, x + size, y + size), fill=170 if dark else canvas.WHITE)
            if row == 7:
                name = puzzles.FILES[number]
                pen.text((x + size / 2, y + size + 26), name, font=small, fill=0, anchor="mm")
            piece = board.get(f"{puzzles.FILES[number]}{rank}")
            if piece:
                kind = "KQRBNP".index(piece.upper())
                middle = (x + size / 2, y + size * 0.54)
                solid, outline = chr(0x265A + kind), chr(0x2654 + kind)
                if piece.isupper():
                    pen.text(middle, solid, font=pieces, fill=canvas.WHITE, anchor="mm")
                    pen.text(middle, outline, font=pieces, fill=0, anchor="mm")
                else:
                    pen.text(middle, solid, font=pieces, fill=0, anchor="mm")
    pen.rectangle((left, top, left + BOARD, top + BOARD), outline=0, width=4)


def chess(solved: puzzles.Solved, mate_in: int, source: str, lang: Lang) -> list[Page]:
    """A chess puzzle and its answer."""
    side = texts.t("white" if solved.white_to_move else "black", lang)
    task = texts.t("chess_mate", lang, side=side, n=mate_in)

    first, pen = _page(texts.t("chess", lang))
    words = typeset.fit(task, SANS_BOLD, (TEXT_WIDTH, 90), range(54, 36, -2), 1.4)
    words.draw(pen, MIDDLE, 200, "center")
    _board(first, solved.start, solved.white_to_move, 330)
    _hint(pen, lang)

    second, pen = _page(f"{texts.t('chess', lang)} · {texts.t('answer', lang)}")
    moves = " ".join(move.replace(" ", "\u00a0") for move in solved.moves)
    sizes = range(52, 40, -2)
    words = typeset.fit(moves, canvas.SYMBOLS, (TEXT_WIDTH, 136), sizes, 1.4, balanced=True)
    words.draw(pen, MIDDLE, 235 - words.height // 2, "center")
    _board(second, solved.end, solved.white_to_move, 330)
    _source(pen, source)
    return [first, second]
