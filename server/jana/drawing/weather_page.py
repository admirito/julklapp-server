"""The weather on paper: now, one sentence on what comes, the next hours, the next days."""

import datetime

import PIL.Image
import PIL.ImageDraw

from jana import models, outlook, texts
from jana.drawing import canvas, icons, layout

COLUMNS = 6
HOURS_PER_COLUMN = 3
#: Heights of the parts. With a message box below, "now" gets smaller and days give way.
NOW, SENTENCE, HOURS, DAY = 390, 104, 312, 108
NOW_SCALE_WITH_BOX = 0.74
MAX_DAYS = 5
#: The hours that count for a day's weather.
AWAKE = range(7, 22)

type Pen = PIL.ImageDraw.ImageDraw


def _now(
    image: PIL.Image.Image,
    pen: Pen,
    y: int,
    scale: float,
    hour: models.Hour,
    day: models.Day,
    lang: models.Lang,
) -> None:
    """The weather outside: a large picture and temperature, and the same in words."""

    def s(value: float) -> int:
        return round(value * scale)

    image.paste(icons.weather(hour.sky, hour.is_day, s(330)), (canvas.MARGIN - s(10), y + s(16)))
    big = canvas.font(canvas.SANS_BOLD, s(240))
    degrees = texts.degrees(hour.temperature)
    left = canvas.MARGIN + s(350)
    pen.text((left, y + s(190)), degrees, font=big, fill=0, anchor="lm")
    left += round(big.getlength(degrees)) + s(34)
    sunny = hour.sky == "clear" and hour.is_day
    sun = {"rise": f"{day.sunrise:%-H:%M}", "set": f"{day.sunset:%-H:%M}"}
    lines = [
        (texts.t("sky_sunny" if sunny else f"sky_{hour.sky}", lang), canvas.SANS_BOLD, 58),
        (texts.t("feels_like", lang, t=texts.degrees(hour.feels_like)), canvas.SANS, 42),
        (
            texts.t(
                "today_from_to", lang, low=texts.degrees(day.low), high=texts.degrees(day.high)
            ),
            canvas.SANS,
            42,
        ),
        (texts.t("sun", lang, **sun), canvas.SANS, 42),
    ]
    middle = y + s(84)
    for text, name, size in lines:
        box = (canvas.WIDTH - canvas.MARGIN - left, s(size) * 2)
        face = canvas.largest_font(text, name, box, range(max(s(size), 38), 28, -2), 1.9)
        pen.text((left, middle), text, font=face, fill=0, anchor="lm")
        middle += s(72)


def _hours(
    image: PIL.Image.Image, pen: Pen, y: int, hours: list[models.Hour], lang: models.Lang
) -> None:
    """One column for every third hour: time, picture, temperature."""
    pen.line([(canvas.MARGIN, y), (canvas.WIDTH - canvas.MARGIN, y)], fill=0, width=3)
    step = (canvas.WIDTH - 2 * canvas.MARGIN) / COLUMNS
    time_font, bold = canvas.font(canvas.SANS, 38), canvas.font(canvas.SANS_BOLD, 60)
    for i, hour in enumerate(hours[::HOURS_PER_COLUMN][:COLUMNS]):
        x = round(canvas.MARGIN + (i + 0.5) * step)
        clock = texts.t("hour", lang, h=hour.start.hour) if i else texts.t("now", lang)
        pen.text((x, y + 18), clock, font=time_font, fill=0, anchor="ma")
        image.paste(icons.weather(hour.sky, hour.is_day, 130), (x - 65, y + 78))
        # Centered without the degree sign, which would push the number to the left.
        number = texts.degrees(hour.temperature)
        left = x - bold.getlength(number.removesuffix("°")) / 2
        pen.text((left, y + 212), number, font=bold, fill=0)


def _days(
    image: PIL.Image.Image,
    pen: Pen,
    y: int,
    days: list[models.Day],
    hours: list[models.Hour],
    lang: models.Lang,
) -> None:
    """One row per day: its name, a picture, the lowest and highest temperature, a word."""
    right = canvas.WIDTH - canvas.MARGIN
    name_font, bold = canvas.font(canvas.SANS, 46), canvas.font(canvas.SANS_BOLD, 46)
    word_font = canvas.font(canvas.SANS, 40)
    for i, day in enumerate(days):
        middle = y + i * DAY + DAY // 2
        top = y + i * DAY
        pen.line([(canvas.MARGIN, top), (right, top)], fill=0, width=1 if i else 3)
        name = texts.t("tomorrow", lang) if i == 0 else texts.weekday(day.date, lang)
        pen.text((canvas.MARGIN, middle), name, font=name_font, fill=0, anchor="lm")
        awake = [
            hour for hour in hours if hour.start.date() == day.date and hour.start.hour in AWAKE
        ]
        image.paste(icons.weather(outlook.sky(awake), True, 96), (420, middle - 48))
        span = texts.t("from_to", lang, low=texts.degrees(day.low), high=texts.degrees(day.high))
        pen.text((570, middle), span, font=bold, fill=0, anchor="lm")
        word = outlook.day_word(awake, lang)
        pen.text((right, middle), word, font=word_font, fill=0, anchor="rm")


def draw(
    forecast: models.Forecast,
    at: datetime.datetime,
    now: datetime.datetime,
    title: str,
    note: str,
    room: int,
    source: str,
    lang: models.Lang,
) -> PIL.Image.Image:
    """The page. `at`: when the forecast was made. `note`: something to say at the bottom, or "".
    `room` stays white above the strip for the
    Kindle's message box."""
    image, pen = canvas.blank()
    hours = outlook.steady(
        [hour for hour in forecast.hours if hour.start > now - datetime.timedelta(hours=1)]
    )
    today = next(day for day in forecast.days if day.date == now.date())
    coming = [day for day in forecast.days if day.date > now.date()]

    y = layout.header(image, pen, title, at, None, lang)
    floor = layout.footer(pen, [note] if note else [], source, canvas.BOTTOM - room, lang)

    scale = NOW_SCALE_WITH_BOX if room else 1.0
    _now(image, pen, y, scale, hours[0], today, lang)
    y += round(NOW * scale)
    sentence = outlook.sentence(hours[:24], now, lang)
    box = (canvas.WIDTH - 2 * canvas.MARGIN, 74)
    face = canvas.largest_font(sentence, canvas.SANS_BOLD, box, range(54, 34, -2), 1.3)
    pen.text((canvas.MARGIN, y), sentence, font=face, fill=0)
    y += SENTENCE
    _hours(image, pen, y, hours, lang)
    y += HOURS
    count = min(MAX_DAYS, (floor - y) // DAY)
    _days(image, pen, y, coming[:count], forecast.hours, lang)
    return image
