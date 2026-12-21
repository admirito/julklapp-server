"""The pages a Kindle gets, drawn when it asks and kept in memory.

A page that looks the same as last time is the same bytes, so the Kindle downloads nothing. If a
source is down, its cache keeps the page alive; after a restart without sources there is simply
no page, and the Kindle shows its offline cards until there is one.
"""

import collections
import contextlib
import datetime
import hashlib
import logging
import threading

import pydantic

from jana import board, config, minute, models, sources, stops, texts
from jana.drawing import board_page, canvas, jana_cards, weather_page
from jana.sources import fetch

log = logging.getLogger(__name__)

#: White pixels above the strip for the Kindle's message box.
BOX_ROOM = 300
#: Pictures kept per Kindle: what it may still download, and the last few for the giver's page.
KEEP = 16
#: Data that failed to refresh makes the page stale this much earlier at most.
MIN_STALE_S = 60
#: A board with minutes is replaced every minute. When the next one does not come, the Kindle soon
#: shows the one with clock times instead, which stays true.
MINUTES_STALE_S = 90


class NothingLeaves(Exception):
    """There is no stop for a departure board."""


class Picture(pydantic.BaseModel):
    """How the answer names a picture."""

    sha256: str
    bytes: int
    #: Seconds from the answer until the Kindle should no longer show it.
    stale_after_s: int
    room: int


class Page(Picture):
    """One dashboard of the answer."""

    kind: str
    name: str
    #: The same page for a Kindle without its charger.
    battery: Picture | None = None


_kept: dict[str, collections.OrderedDict[str, bytes]] = {}

_lock = threading.Lock()


def _keep(device_id: str, png: bytes, stale_after_s: int, room: int) -> Picture:
    sha256 = hashlib.sha256(png).hexdigest()
    with _lock:
        kept = _kept.setdefault(device_id, collections.OrderedDict())
        kept[sha256] = png
        kept.move_to_end(sha256)
        while len(kept) > KEEP:
            kept.popitem(last=False)
    return Picture(sha256=sha256, bytes=len(png), stale_after_s=stale_after_s, room=room)


def forget(device_id: str) -> None:
    """Drop what was drawn for a Kindle."""
    with _lock:
        _kept.pop(device_id, None)


def stored(device_id: str, sha256: str) -> bytes | None:
    """The PNG with this hash, if it was drawn for this Kindle."""
    with _lock:
        kept = _kept.get(device_id)
        return kept.get(sha256) if kept else None


def latest(device_id: str) -> list[str]:
    """The hashes of the last pictures of a Kindle, the newest first."""
    with _lock:
        return list(reversed(_kept.get(device_id, {})))[:4]


def _title(place: models.Place, lang: models.Lang) -> str:
    return place.name or texts.t("home", lang)


def _transit(
    device: models.Device,
    place: models.Place,
    layout: board.Layout,
    room: int,
    now: datetime.datetime,
) -> Picture:
    lang = device.language
    page = board.build(place, layout, now, lang)
    if not page.sections:
        raise NothingLeaves
    weather = None
    try:
        hours = sources.weather.forecast(place.address).value.hours
        weather = next(hour for hour in hours if now - hour.start < datetime.timedelta(hours=1))
    except fetch.Unavailable, StopIteration:
        log.info("the board goes without weather")
    image = board_page.draw(page, _title(place, lang), weather, room, sources.transit.NAME, lang)
    age = (now - page.at).total_seconds()
    fresh = MINUTES_STALE_S if page.layout == "minutes" else 3 * 3600 - age
    return _keep(device.id, canvas.png(image), max(MIN_STALE_S, round(fresh)), room)


def _weather(
    device: models.Device, place: models.Place, room: int, now: datetime.datetime, note: str
) -> Picture:
    forecast, at = sources.weather.forecast(place.address)
    image = weather_page.draw(
        forecast,
        datetime.datetime.fromtimestamp(at, now.tzinfo),
        now,
        _title(place, device.language),
        note,
        room,
        sources.weather.NAME,
        device.language,
    )
    fresh = 6 * 3600 - (now.timestamp() - at)
    return _keep(device.id, canvas.png(image), max(MIN_STALE_S, round(fresh)), room)


def read_ahead(device: models.Device) -> None:
    """Ask the sources for what the next answer needs. What fails here fails there again."""
    if device.place:
        with contextlib.suppress(Exception):
            stops.on_board(device.place)
        with contextlib.suppress(Exception):
            sources.weather.forecast(device.place.address)


def dashboards(
    device: models.Device, on_mains: bool, box: bool, now: int, ahead_s: int = 0
) -> list[Page]:
    """The dashboards in flip order, the main one first. One that cannot be drawn is left out.
    `ahead_s` is how far the Kindle's clock is ahead of ours."""
    if device.place is None:
        return []
    place = device.place
    local = datetime.datetime.fromtimestamp(now, device.zone)
    seen = datetime.datetime.fromtimestamp(minute.seen(now), device.zone)
    room = BOX_ROOM if box else 0
    pages = []
    note = ""  # why there are no departures
    for kind in sorted(models.DASHBOARDS, key=lambda kind: kind != device.main):
        try:
            if kind == "weather":  # it looks the same on battery
                shown = calm = _weather(device, place, room, local, note)
            else:
                shown = calm = _transit(device, place, "clock", room, local)
            if kind == "transit" and on_mains:
                shown = _transit(device, place, "minutes", room, seen)
                # The Kindle counts the age of a page from our time, but by its own clock.
                shown.stale_after_s += ahead_s
        except Exception as error:
            # One dashboard must never take the other one with it.
            expected = isinstance(error, fetch.Unavailable | NothingLeaves)
            level = logging.INFO if expected else logging.ERROR
            log.log(level, "no %s page for %s: %r", kind, device.id, error, exc_info=not expected)
            if not isinstance(error, NothingLeaves):
                note = texts.t("no_transit", device.language)
            elif place.chosen_stops is None:
                note = texts.t("no_stops_near", device.language)
            continue
        pages.append(
            Page(
                **shown.model_dump(),
                kind=kind,
                name=texts.t(kind, device.language),
                battery=calm if on_mains else None,
            )
        )
    return pages


def starter(device: models.Device, now: int) -> Page:
    """The page of a Kindle that is not set up yet."""
    today = datetime.datetime.fromtimestamp(now, device.zone)
    christmas = today.month == 12 or (today.month == 1 and today.day <= 6)
    image = jana_cards.starter(
        device.setup_code, config.settings.public_url, christmas, device.language
    )
    picture = _keep(device.id, canvas.png(image), 7 * 86400, 0)
    return Page(**picture.model_dump(), kind="starter", name="")


def farewell(device: models.Device) -> Page:
    """The last page, when the online part is over."""
    picture = _keep(device.id, canvas.png(jana_cards.farewell(device.language)), 30 * 86400, 0)
    return Page(**picture.model_dump(), kind="farewell", name="")
