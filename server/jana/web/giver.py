"""The giver's page: how each Kindle is doing, the messages, and the end of the online part."""

import base64
import datetime
import hmac

import pydantic

from jana import (
    config,
    live,
    messages,
    models,
    pictures,
    protocol,
    releases,
    signing,
    stops,
    store,
)
from jana.sources import fetch
from jana.web import http, owner


def authenticate(request: http.Request) -> None:
    """HTTP Basic with the user "admin" and the password from the keys folder. With an empty one
    nobody gets in."""
    password = (config.settings.keys / "admin-password").read_text().strip()
    expected = b"Basic " + base64.b64encode(f"admin:{password}".encode())
    given = request.headers.get("authorization", "").encode()
    if not password or not hmac.compare_digest(given, expected):
        raise protocol.Refused(401, "login required", login=True)
    http.same_site(request)


#: After this long without a poll somebody should have a look.
SILENT_S = 2 * 86400
#: A question that was written so long before it came is an old one, or the Kindle's clock is wrong.
OLD_QUESTION_S = 300
#: Less room than this on a Kindle is worth a warning. While the app runs, about 50 MB of its memory
#: disk are free. New cards need 300 MB of the storage.
LOW_MEMORY_KB = 16 * 1024
LOW_STORAGE_KB = 300 * 1024
#: So many crashes of the stock Home in a row, each after the app has tried to help it, mean that it
#: cannot. Single ones in months are nothing.
MANY_FAILED = 3
MAX_LABEL = 30


class Card(pydantic.BaseModel):
    """One Kindle on the page."""

    device: models.Device
    mode: models.Mode
    status: live.Status
    last_poll: str
    #: The last day online, and the one it gets if the giver resumes now.
    end: datetime.date
    end_if_resumed: datetime.date
    #: Hashes of the pictures drawn last, newest first.
    pictures: list[str]
    #: Problems worth a look.
    warnings: list[str]


def _span(seconds: int) -> str:
    for size, unit in ((86400, "days"), (3600, "hours"), (60, "minutes")):
        if seconds >= 2 * size:
            return f"{seconds // size} {unit}"
    return f"{seconds} seconds"


def _ago(when: int | float | None, now: int) -> str:
    return "never" if when is None else f"{_span(round(now - when))} ago"


def _size(kb: int | None) -> str:
    if kb is None:
        return "unknown"
    if kb < 1024:
        return f"{kb} KB"
    return f"{kb / 1024:.1f} MB" if kb < 10240 else f"{kb // 1024} MB"


def _warnings(device: models.Device, now: int) -> list[str]:
    report, found = device.report, []
    if _silent(device, now):
        found.append("It has been silent for days. Off, out of Wi-Fi, or an open book?")
    if report.power.battery is not None and report.power.battery <= 15:
        found.append(f"The battery is at {report.power.battery} %.")
    if report.refused_app and report.refused_app > (report.app or 0):
        found.append(f"App version {report.refused_app} did not start; it went back.")
    if report.fails:
        found.append(f"{report.fails} polls failed before this one.")
    if report.bad_sigs:
        found.append(f"{report.bad_sigs} answers had a wrong signature.")
    skew_s = report.clock_skew_s or 0
    if device.repeats:
        found.append(
            f"It is stuck: the same question has come {device.repeats + 1} times. It can neither"
            " write a new one nor keep our answer, most likely because its memory disk is full. To"
            " restart it, hold the power button for about 15 seconds, then open the app again."
        )
    elif skew_s < -OLD_QUESTION_S:
        found.append(
            f"Its last question was {_span(-skew_s)} old when it came. When the next one is as"
            " well, it is stuck and sends an old one again. Else only its clock was wrong."
        )
    elif skew_s > OLD_QUESTION_S:
        found.append(f"Its clock is {_span(skew_s)} ahead.")
    if report.disk:
        found += _full_disks(report.disk)
    if report.home and report.home.failed >= MANY_FAILED:
        found.append(
            f"Amazon's Home screen has crashed {report.home.failed} times in a row behind the app,"
            " although the app tries to help it. That costs battery and room; after ten times the"
            " app gives up. A restart of the Kindle helps: hold the power button for about 15"
            " seconds, then open the app again."
        )
    return found + _quiet_stops(device)


def _full_disks(disk: models.DiskReport) -> list[str]:
    found = []
    if disk.var_kb is not None and disk.var_kb < LOW_MEMORY_KB:
        found.append(
            f"Its memory disk is nearly full: {_size(disk.var_kb)} of 64 MB are free."
            " Something fills it, and when it is full the app does not start any more. A restart of"
            " the Kindle empties it."
        )
    if disk.us_kb is not None and disk.us_kb < LOW_STORAGE_KB:
        found.append(f"Its storage is nearly full: {_size(disk.us_kb)} are free.")
    return found


def _stuck(device: models.Device) -> bool:
    """Its questions reach us, but our answers do not reach its screen."""
    return device.repeats > 0 or (device.report.clock_skew_s or 0) < -OLD_QUESTION_S


def _silent(device: models.Device, now: int) -> bool:
    return device.last_poll is not None and now - device.last_poll > SILENT_S


def _quiet_stops(device: models.Device) -> list[str]:
    """Ticked stops without departures: normal at night, but by day the stop may be gone."""
    if device.place is None or device.place.chosen_stops is None:
        return []
    try:
        shown = stops.on_board(device.place).value
    except fetch.Unavailable:
        return []
    names = ", ".join(stop.name for stop in shown if not stop.departures)
    return [f"Nothing leaves right now from {names}. Normal at night only."] if names else []


@http.route("GET", "/admin")
def overview(request: http.Request) -> http.Response:
    """Everything on one page."""
    authenticate(request)
    now = store.now()
    cards = [
        Card(
            device=device,
            mode=device.mode_at(now),
            status=live.status(device, now, "en"),
            last_poll=_ago(device.last_poll, now),
            end=messages.last_day(device),
            end_if_resumed=messages.last_day(
                device
                if device.support_until > now
                else device.model_copy(update={"support_until": protocol.support_end(now)})
            ),
            pictures=pictures.latest(device.id),
            warnings=_warnings(device, now),
        )
        for device in store.devices()
    ]
    sources = {
        name: (_ago(state.last_ok, now), _ago(state.last_error_at, now), state.last_error)
        for name, state in fetch.states.items()
    }
    return http.page(
        "admin.html",
        "en",
        cards=cards,
        names={card.device.id: card.device.label or card.device.id for card in cards},
        max_label=MAX_LABEL,
        messages=store.messages(),
        ago=lambda when: _ago(when, now),
        size=_size,
        sources=sources,
        releases=releases.published(),
        public_url=config.settings.public_url,
    )


@http.route("GET", "/admin/picture/(d-[0-9a-f]{12})/([0-9a-f]{64})")
def picture(request: http.Request, device_id: str, sha256: str) -> http.Response:
    """A picture as the Kindle gets it."""
    authenticate(request)
    png = pictures.stored(device_id, sha256)
    if png is None:
        raise protocol.Refused(404, "no such picture")
    return http.Response(body=png, content_type="image/png")


def _device(request: http.Request, device_id: str) -> models.Device:
    authenticate(request)
    device = store.device(device_id)
    if device is None:
        raise protocol.Refused(404, "no such Kindle")
    return device


@http.route("POST", "/admin/(d-[0-9a-f]{12})/label")
def change_label(request: http.Request, device_id: str) -> http.Response:
    """Name a Kindle on this page. Its owner never sees it."""
    _device(request, device_id)
    with store.editing(device_id) as device:
        device.label = http.clean(request.field("label"), MAX_LABEL)
    return http.redirect("/admin")


@http.route("POST", "/admin/(d-[0-9a-f]{12})/mode")
def change_mode(request: http.Request, device_id: str) -> http.Response:
    """Pause, resume or end the online part."""
    _device(request, device_id)
    now = store.now()
    with store.editing(device_id) as device:
        match request.field("mode"):
            case "offline":
                device.mode = "offline"
            case "ended":
                device.mode = "ended"
            case "online":
                device.mode = "online" if device.place else "setup"
                if device.support_until <= now:
                    device.support_until = protocol.support_end(now)
            case _:
                raise protocol.Refused(400, "no such mode")
        device.rev += 1
    return http.redirect("/admin")


@http.route("POST", "/admin/(d-[0-9a-f]{12})/end")
def change_end(request: http.Request, device_id: str) -> http.Response:
    """Set the last day of the online part."""
    _device(request, device_id)
    try:
        day = datetime.date.fromisoformat(request.field("day"))
    except ValueError:
        raise protocol.Refused(400, "not a date") from None
    noon = datetime.datetime.combine(day, datetime.time(12), datetime.UTC)
    with store.editing(device_id) as device:
        device.support_until = int(noon.timestamp())
    return http.redirect("/admin")


@http.route("POST", "/admin/(d-[0-9a-f]{12})/new-links")
def new_links(request: http.Request, device_id: str) -> http.Response:
    """After a leak: a new message link and setup code; every phone must scan again."""
    _device(request, device_id)
    store.end_sessions(device_id)
    with store.editing(device_id) as device:
        device.message_link = store.new_message_link()
        device.setup_code = store.new_setup_code()
        device.old_setup_code = None
    return http.redirect("/admin")


@http.route("POST", "/admin/(d-[0-9a-f]{12})/settings")
def open_settings(request: http.Request, device_id: str) -> http.Response:
    """See and change the settings as the owner does."""
    device = _device(request, device_id)
    return http.redirect("/setup", **{"Set-Cookie": owner.login_cookie(device.id)})


@http.route("POST", "/admin/(d-[0-9a-f]{12})/start-over")
def start_over(request: http.Request, device_id: str) -> http.Response:
    """Forget the place, the settings, all messages and phone logins: for wrapping, or when the
    Kindle gets a new owner."""
    protocol.start_over(_device(request, device_id), store.now())
    return http.redirect("/admin")


@http.route("POST", "/admin/(d-[0-9a-f]{12})/forget")
def forget(request: http.Request, device_id: str) -> http.Response:
    """Remove a Kindle with all its messages."""
    _device(request, device_id)
    store.forget_device(device_id)
    pictures.forget(device_id)
    return http.redirect("/admin")


@http.route("POST", "/admin/(d-[0-9a-f]{12})/delete-recent")
def delete_recent(request: http.Request, device_id: str) -> http.Response:
    """Remove everything that came today, after somebody misused the link."""
    _device(request, device_id)
    for message in store.messages():
        if message.device == device_id and message.created > store.now() - 86400:
            store.delete_message(message.id)
    return http.redirect("/admin")


@http.route("POST", "/admin/message/(m-[0-9]+)/delete")
def delete_message(request: http.Request, message_id: str) -> http.Response:
    """Remove a message, also from the Kindle."""
    authenticate(request)
    store.delete_message(message_id)
    return http.redirect("/admin")


@http.route("GET", "/health")
def health(request: http.Request) -> http.Response:
    """For a monitor: 200 while the key can sign, the database can be read and the disk written."""
    now = store.now()
    devices = store.devices()
    broken = [] if signing.has_key() else ["key"]
    if not store.copied_lately():
        broken.append("data")
    down = [
        name
        for name, state in fetch.states.items()
        if (state.last_error_at or 0) > (state.last_ok or 0) and now - (state.last_ok or 0) > 3600
    ]
    answer = {
        "ok": not broken,
        "broken": broken,
        "sources_down": down,
        "silent_kindles": sum(_silent(device, now) for device in devices),
        "stuck_kindles": sum(_stuck(device) for device in devices),
    }
    return http.as_json(answer, 503 if broken else 200)
