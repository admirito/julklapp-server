"""Whether a change already reached the Kindle, so the phone page can tell the truth.

The server knows it when the Kindle has downloaded every picture of an answer. What is on its way
is kept in memory only: after a restart the Kindle's next poll starts it again.
"""

import datetime
import math
import threading
import typing

import pydantic

from jana import models, store, texts

#: A phone page counts as open this long after its last sign of life.
PHONE_OPEN_S = 300
#: The Kindle polls with up to 10% jitter, and a poll takes some seconds.
LATE_S = 25

type State = typing.Literal["waiting", "done", "sleeping", "silent"]


class Status(pydantic.BaseModel):
    """What the phone page says about the Kindle."""

    state: State
    #: One short line.
    headline: str
    #: What happens next, or what to do.
    detail: str


class _Delivery(typing.NamedTuple):
    rev: int
    missing: set[str]


_deliveries: dict[str, _Delivery] = {}
_phones: dict[str, int] = {}
_lock = threading.Lock()


def phone_seen(device_id: str, now: int) -> None:
    """The settings page is open on a phone."""
    _phones[device_id] = now


def phone_open(device_id: str, now: int) -> bool:
    """Whether somebody is looking at the settings page, so the Kindle should hurry."""
    return now - _phones.get(device_id, 0) < PHONE_OPEN_S


def answered(device: models.Device, pictures: set[str], have: set[str]) -> None:
    """An answer left for the Kindle; it holds the pictures in `have` already."""
    with _lock:
        _deliveries[device.id] = _Delivery(device.rev, pictures - have)
    _finish(device.id)


def downloaded(device_id: str, sha256: str) -> None:
    """The Kindle fetched a picture."""
    with _lock:
        delivery = _deliveries.get(device_id)
        if delivery:
            delivery.missing.discard(sha256)
    _finish(device_id)


def _finish(device_id: str) -> None:
    with _lock:
        delivery = _deliveries.get(device_id)
        if delivery is None or delivery.missing:
            return
        del _deliveries[device_id]
    with store.editing(device_id) as device:
        device.shown_rev = delivery.rev
        if device.shown_rev == device.rev:
            device.old_setup_code = None


def status(device: models.Device, now: int, lang: models.Lang) -> Status:
    """The truth about the Kindle, in words for its owner."""
    if device.last_poll is None:
        return _say("silent", "status_never", lang)
    local_now = datetime.datetime.fromtimestamp(now, device.zone)
    heard = texts.moment(
        datetime.datetime.fromtimestamp(device.last_poll, device.zone), local_now, lang
    )
    on_battery = device.report.power.source == "battery"
    awake = device.next_due is not None and not _overdue(device.next_due, device.last_poll, now)
    if device.shown_rev == device.rev:
        overslept = device.wakes_at and _overdue(device.wakes_at, device.last_poll, now)
        if not awake and (overslept or not on_battery):
            return _say("silent", "status_silent", lang, time=heard)
        key = "status_done_battery" if on_battery else "status_done"
        return _say("done", key, lang, time=heard)
    if awake:
        seconds = max(5, (device.next_due or now) - now)
        return _say("waiting", "status_soon", lang, n=math.ceil(seconds / 5) * 5)
    if not on_battery:
        return _say("silent", "status_silent", lang, time=heard)
    if device.wakes_at and device.wakes_at > now:
        clock = datetime.datetime.fromtimestamp(device.wakes_at, device.zone)
        return _say("sleeping", "status_sleeping_until", lang, time=f"{clock:%H:%M}")
    return _say("sleeping", "status_sleeping", lang)


def _overdue(due: int, last_poll: int, now: int) -> bool:
    return now > due + max(LATE_S, (due - last_poll) // 5)


def _say(state: State, key: str, lang: models.Lang, **values: object) -> Status:
    return Status(
        state=state,
        headline=texts.t(key, lang, **values),
        detail=texts.t(f"{key}_detail", lang, **values),
    )
