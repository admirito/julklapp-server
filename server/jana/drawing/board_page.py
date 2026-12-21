"""The departure board on paper: one row per line and direction, the soonest on top."""

import PIL.Image
import PIL.ImageDraw

from jana import board, models, texts
from jana.drawing import canvas, layout

#: Few rows are drawn larger, so they can be read from across the kitchen.
SCALES = (1.25, 1.08, 0.92)
#: About this many rows fit at the smallest scale; the phone page tells the owner.
TYPICAL_ROWS = 11
#: Heights at scale 1, and the width of the box with the line's number.
ROW, STOP_TITLE, BADGE = 122, 84, 176
GAP = 24

type Pen = PIL.ImageDraw.ImageDraw


def _height(page: board.Board, scale: float) -> float:
    rows = sum(max(1, len(section.rows)) for section in page.sections)
    return (rows * ROW + len(page.sections) * STOP_TITLE) * scale


def fit(page: board.Board, height: int) -> float:
    """The largest scale at which the board fits. If it is too long for all of them, the longest
    list loses its last row, again and again: every stop keeps its next departures."""
    while _height(page, SCALES[-1]) > height and len(page.sections) > 1:
        longest = max(page.sections, key=lambda section: len(section.rows))
        if len(longest.rows) > 1:
            longest.rows.pop()
        else:
            page.sections.pop()  # more stops than fit, even with one row each
    while _height(page, SCALES[-1]) > height:
        page.sections[0].rows.pop()
    return next(scale for scale in SCALES if _height(page, scale) <= height)


def draw(
    page: board.Board,
    title: str,
    now_weather: models.Hour | None,
    room: int,
    source: str,
    lang: models.Lang,
) -> PIL.Image.Image:
    """The page. `room` stays white above the strip for the Kindle's message box."""
    image, pen = canvas.blank()
    top = layout.header(image, pen, title, page.at, now_weather, lang)
    notes = [] if page.live else [texts.t("only_timetable", lang)]
    if page.old_delays:
        notes = [texts.t("old_delays", lang, time=f"{page.old_delays:%H:%M}")]
    floor = layout.footer(pen, notes, source, canvas.BOTTOM - room, lang)

    page = page.model_copy(deep=True)
    scale = fit(page, floor - top)
    # A short board breathes a little, instead of crowding at the top.
    spread = scale * min(1.25, max(1.0, (floor - top) / _height(page, scale)))
    y = top
    for section in page.sections:
        _stop_title(pen, y, section, scale)
        y += round(STOP_TITLE * spread)
        for row in section.rows:
            _row(pen, y, row, scale, lang)
            y += round(ROW * spread)
        if section.note:
            face = canvas.font(canvas.SANS, round(34 * scale))
            width = canvas.WIDTH - 2 * canvas.MARGIN
            canvas.paragraph(pen, (canvas.MARGIN, y), section.note, face, width)
            y += round(ROW * spread)
    return image


def _stop_title(pen: Pen, y: int, section: board.Section, scale: float) -> None:
    """The stop's name, the walk, and a line to the edge."""
    face = canvas.font(canvas.SANS_BOLD, round(42 * scale))
    small = canvas.font(canvas.SANS, round(34 * scale))
    base = y + round(52 * scale)
    right = canvas.WIDTH - canvas.MARGIN
    name = canvas.shorten(section.title, face, 760)
    pen.text((canvas.MARGIN, base), name, font=face, fill=canvas.BLACK, anchor="ls")
    x = canvas.MARGIN + face.getlength(name) + GAP
    pen.text((x, base), section.walk, font=small, fill=canvas.GRAY, anchor="ls")
    x += small.getlength(section.walk) + GAP
    if x < right:
        pen.line([(x, base - 12), (right, base - 12)], fill=canvas.BLACK, width=2)


def _row(pen: Pen, y: int, row: board.Row, scale: float, lang: models.Lang) -> None:
    """The line and where it goes on top; when, and how sure that is, around it. The times give
    way to what must be read: first the later ones, then the end of a long name."""
    _badge(pen, y, row, scale, lang)
    left = canvas.MARGIN + round((BADGE + 28) * scale)
    right = canvas.WIDTH - canvas.MARGIN
    small = canvas.font(canvas.SANS, round(36 * scale))
    remark_face = canvas.font(canvas.SANS_BOLD if row.alarm else canvas.SANS, round(36 * scale))
    remark_width = remark_face.getlength(row.remark) + GAP if row.remark else 0
    second = y + round(102 * scale)

    if row.headline:
        bold = canvas.font(canvas.SANS_BOLD, round(58 * scale))
        pen.text((right, y - round(8 * scale)), row.headline, font=bold, fill=0, anchor="ra")
        pen.text((left, second), row.remark, font=remark_face, fill=0, anchor="ls")
        room = right - left - remark_width
        following = next(text for text in row.following if small.getlength(text) <= room)
        pen.text((right, second), following, font=small, fill=0, anchor="rs")
        taken = bold.getlength(row.headline) + GAP
    else:
        bold = canvas.font(canvas.SANS_BOLD, round(46 * scale))
        for text in row.following:
            times, _, rhythm = text.partition("\t")
            rhythm_x = left + bold.getlength(times) + GAP
            if rhythm_x + small.getlength(rhythm) <= right + (0 if rhythm else GAP):
                break
        pen.text((left, second), times, font=bold, fill=0, anchor="ls")
        pen.text((rhythm_x, second), rhythm, font=small, fill=0, anchor="ls")
        pen.text((right, y + round(10 * scale)), row.remark, font=remark_face, fill=0, anchor="ra")
        taken = remark_width

    box = (round(right - left - taken), round(80 * scale))
    face = canvas.largest_font(row.destination, canvas.SANS, box, _sizes(50, scale), 1.3)
    name = canvas.shorten(row.destination, face, box[0])
    pen.text((left, y + round(32 * scale)), name, font=face, fill=0, anchor="lm")


def _badge(pen: Pen, y: int, row: board.Row, scale: float, lang: models.Lang) -> None:
    """The line's number in a black box, and the kind of vehicle under it."""
    left, width, height = canvas.MARGIN, round(BADGE * scale), round(66 * scale)
    pen.rounded_rectangle(
        (left, y, left + width, y + height), radius=round(12 * scale), fill=canvas.BLACK
    )
    middle = left + width / 2
    box = (width - 12, height)
    face = canvas.largest_font(row.line, canvas.SANS_BOLD, box, _sizes(52, scale), 1.1)
    number = canvas.shorten(row.line, face, box[0])
    pen.text((middle, y + height / 2), number, font=face, fill=canvas.WHITE, anchor="mm")
    word = texts.t(row.vehicle, lang)
    if not row.line.startswith(word):
        face = canvas.font(canvas.SANS, round(30 * scale))
        pen.text((middle, y + height + 2), word, font=face, fill=canvas.BLACK, anchor="ma")


def _sizes(largest: int, scale: float) -> range:
    """Font sizes from the largest down to the smallest that is still easy to read."""
    return range(round(largest * scale), 31, -2)
