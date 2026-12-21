"""The frame that both dashboards share: the title with the date on top, small notes below."""

import datetime

import PIL.Image
import PIL.ImageDraw

from jana import models, texts
from jana.drawing import canvas, icons

HEADER = 188


def header(
    image: PIL.Image.Image,
    pen: PIL.ImageDraw.ImageDraw,
    title: str,
    at: datetime.datetime,
    weather: models.Hour | None,
    lang: models.Lang,
) -> int:
    """The place's name, the day and the age of the data, and the weather outside in the corner.
    Returns the y where the content starts."""
    right = canvas.WIDTH - canvas.MARGIN
    if weather:
        face = canvas.font(canvas.SANS_BOLD, 84)
        degrees = texts.degrees(weather.temperature)
        pen.text((right, 88), degrees, font=face, fill=canvas.BLACK, anchor="rm")
        right -= round(face.getlength(degrees)) + 150
        image.paste(icons.weather(weather.sky, weather.is_day, 130), (right, 22))
        right -= 30
    room = right - canvas.MARGIN
    title, name = canvas.writable(title, canvas.SANS_BOLD)
    face = canvas.largest_font(title, name, (room, 100), range(72, 46, -2), 1.3)
    title = canvas.shorten(title, face, room)
    pen.text((canvas.MARGIN, 88), title, font=face, fill=canvas.BLACK, anchor="ls")
    day = f"{texts.weekday(at.date(), lang)}, {texts.day_month(at.date(), lang)}"
    when = f"{day} · {texts.t('as_of', lang, time=f'{at:%H:%M}')}"
    face = canvas.font(canvas.SANS, 38)
    pen.text((canvas.MARGIN, 110), when, font=face, fill=canvas.BLACK)
    pen.line(
        [(canvas.MARGIN, HEADER - 14), (canvas.WIDTH - canvas.MARGIN, HEADER - 14)],
        fill=canvas.BLACK,
        width=6,
    )
    return HEADER


def footer(
    pen: PIL.ImageDraw.ImageDraw, notes: list[str], source: str, bottom: int, lang: models.Lang
) -> int:
    """Short notes that end at `bottom`, with the data's source; returns the y above them."""
    face = canvas.font(canvas.SANS, 34)
    small = canvas.font(canvas.SANS, 26)
    credit = texts.t("data_from", lang, source=source)
    right = canvas.WIDTH - canvas.MARGIN
    free = right - canvas.MARGIN - small.getlength(credit) - 20
    lines = notes or [""]
    if face.getlength(lines[-1]) > free:
        lines = [*lines, ""]
    top = bottom - len(lines) * 46 - 10
    for i, note in enumerate(lines):
        pen.text((canvas.MARGIN, top + i * 46), note, font=face, fill=canvas.BLACK)
    pen.text((right, bottom - 14), credit, font=small, fill=canvas.GRAY, anchor="rs")
    return top - 10
