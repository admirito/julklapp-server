"""The phone pages of the Kindle's owner.

The first time there is one question, the address; everything else has a good default and can be
changed later, one question per page, saved with one tap.
"""

import base64
import collections.abc
import datetime
import functools
import logging
import typing
import urllib.parse

import pydantic

from jana import addresses, board, config, live, messages, models, protocol, stops, store, texts
from jana.drawing import board_page, canvas
from jana.sources import fetch
from jana.web import http

log = logging.getLogger(__name__)

COOKIE = "jana"
MAX_PLACE_NAME = 20

#: What each login typed into the address search, for as long as the server runs.
_typed: dict[str, str] = {}

type OwnerPage = collections.abc.Callable[..., http.Response]


# --- logging in ------------------------------------------------------------------------------


def login_cookie(device_id: str) -> str:
    """The Set-Cookie value that logs a phone in to a Kindle's settings."""
    token = store.new_session(device_id, store.now())
    secure = "; Secure" if config.settings.secure else ""
    return f"{COOKIE}={token}; Path=/; Max-Age={store.SESSION_S}; HttpOnly; SameSite=Lax{secure}"


def _login(request: http.Request, code: str) -> http.Response:
    device = store.device_by_code(code)
    if device is None:
        return http.page("code.html", request.lang, status=404, error="error_code", code=code)
    return http.redirect("/setup", **{"Set-Cookie": login_cookie(device.id)})


@http.route("GET", "/")
def start(request: http.Request) -> http.Response:
    """Where somebody lands who types the short address from the Kindle."""
    return http.page("code.html", request.lang, error="", code="")


@http.route("POST", "/")
def typed_code(request: http.Request) -> http.Response:
    """The code, typed by hand."""
    return _login(request, request.field("code"))


@http.route("GET", "/s/([^/]{1,20})")
def scanned_code(request: http.Request, code: str) -> http.Response:
    """The code, scanned from the Kindle."""
    return _login(request, urllib.parse.unquote(code))


def owner_page(method: str, pattern: str) -> collections.abc.Callable[[OwnerPage], OwnerPage]:
    """A page that needs a login. It gets the Kindle as its second argument, and the Kindle
    hurries while somebody looks at it."""

    def register(function: OwnerPage) -> OwnerPage:
        @http.route(method, pattern)
        @functools.wraps(function)
        def guarded(request: http.Request, *groups: str) -> http.Response:
            now = store.now()
            token = request.cookie(COOKIE)
            device = store.device(store.session_device(token, now) or "") if token else None
            if device is None:
                # Some browsers tell a service about each page, which then comes to see it too.
                program = http.clean(request.headers.get("user-agent", ""), 150)
                log.info("no login: %s", program)
                return http.page("code.html", request.lang, status=403, error="", code="")
            live.phone_seen(device.id, now)
            return function(request, device, *groups)

        return function

    return register


# --- the overview ----------------------------------------------------------------------------


@owner_page("GET", "/setup")
def overview(request: http.Request, device: models.Device) -> http.Response:
    """The Kindle's live state and all settings; before the first setup, the one question."""
    now = store.now()
    mode = device.mode_at(now)
    if device.place is None or mode == "setup":
        return _ask_address(request, device)
    return http.page(
        "overview.html",
        device.language,
        device=device,
        place=device.place,
        mode=mode,
        kindle=live.status(device, now, device.language),
        board=_board_state(device, now),
        until=texts.full_date(messages.last_day(device), device.language),
    )


class BoardState(typing.NamedTuple):
    """What the overview says about the departure board."""

    #: The names of its stops.
    stops: str
    #: The text that explains something unusual, or "".
    remark: str


def _board_state(device: models.Device, now: int) -> BoardState:
    assert device.place
    local = datetime.datetime.fromtimestamp(now, device.zone)
    try:
        page = board.build(device.place, "minutes", local, device.language)
    except fetch.Unavailable:
        return BoardState("", "stops_searching")
    if not page.sections:
        near = device.place.chosen_stops is None
        return BoardState("", "stops_none_near" if near else "")
    rows = sum(len(section.rows) for section in page.sections)
    names = ", ".join(section.title for section in page.sections)
    undecided = device.place.chosen_stops is None and rows > board_page.TYPICAL_ROWS
    return BoardState(names, "stops_too_many" if undecided else "")


@owner_page("GET", "/setup/status")
def status(request: http.Request, device: models.Device) -> http.Response:
    """The live state for the overview's script."""
    return http.as_json(live.status(device, store.now(), device.language))


def _save(device: models.Device, change: collections.abc.Callable[[models.Device], None]) -> None:
    """Change the settings. The old setup code ends once the Kindle has the new one, so a photo
    of its screen is no lasting key."""
    with store.editing(device.id) as record:
        change(record)
        record.rev += 1
        if record.old_setup_code is None:
            record.old_setup_code = record.setup_code
            record.setup_code = store.new_setup_code()


# --- place and stops -------------------------------------------------------------------------


def _ask_address(
    request: http.Request,
    device: models.Device,
    query: str = "",
    found: addresses.Found | None = None,
) -> http.Response:
    return http.page(
        "address.html",
        device.language,
        first_time=device.place is None or device.mode == "setup",
        query=query,
        remark=found.remark if found else "",
        found=found.addresses if found else [],
    )


@owner_page("GET", "/setup/place")
def place(request: http.Request, device: models.Device) -> http.Response:
    """Ask for the address."""
    return _ask_address(request, device)


@owner_page("GET", "/setup/place/found")
def found_places(request: http.Request, device: models.Device) -> http.Response:
    """What the search finds for the typed text."""
    query = _typed.get(request.cookie(COOKIE) or "", "")
    if not query:
        return http.redirect("/setup/place")
    return _ask_address(request, device, query, addresses.find(query))


@owner_page("POST", "/setup/place")
def choose_place(request: http.Request, device: models.Device) -> http.Response:
    """Search for the typed text, or save the address that the owner picked. The board finds the
    stops around it by itself."""
    query = http.clean(request.field("q"), 120)
    if query:
        # It is kept here, and not in the address of the page: that goes into the phone's history,
        # and some browsers tell it to a service.
        _typed[request.cookie(COOKIE) or ""] = query
        return http.redirect("/setup/place/found")
    try:
        address = models.Address.model_validate_json(request.field("address"))
    except pydantic.ValidationError:
        return _ask_address(request, device)
    name = device.place.name if device.place else None

    def change(record: models.Device) -> None:
        record.place = models.Place(name=name, address=address)
        if record.mode == "setup":
            record.mode = "online"
            record.started = messages.today(record, store.now())
            record.support_until = protocol.support_end(store.now())

    _save(device, change)
    return http.redirect("/setup")


@owner_page("GET", "/setup/name")
def ask_name(request: http.Request, device: models.Device) -> http.Response:
    """What the dashboards call the place."""
    name = (device.place and device.place.name) or texts.t("home", device.language)
    return http.page("name.html", device.language, name=name, max_name=MAX_PLACE_NAME)


@owner_page("POST", "/setup/name")
def rename(request: http.Request, device: models.Device) -> http.Response:
    """The owner's name for the place."""
    name = http.clean(request.field("name"), MAX_PLACE_NAME)
    if name and device.place:
        usual = name in (texts.t("home", lang) for lang in models.LANGS)

        def change(record: models.Device) -> None:
            if record.place:
                record.place.name = None if usual else name

        _save(device, change)
    return http.redirect("/setup")


@owner_page("GET", "/setup/stops")
def ask_stops(request: http.Request, device: models.Device) -> http.Response:
    """The stops around the place, with their lines, to tick."""
    if device.place is None:
        return http.redirect("/setup")
    far = "far" in request.query
    try:
        options = stops.options(device.place, far)
    except fetch.Unavailable:
        options = None
    return http.page(
        "stops.html",
        device.language,
        place=device.place,
        options=options,
        far=far,
        walk_minutes=board.walk_minutes,
    )


@owner_page("POST", "/setup/stops")
def choose_stops(request: http.Request, device: models.Device) -> http.Response:
    """Show the ticked stops and lines, or let the board pick them again."""
    if device.place is None:
        return http.redirect("/setup")
    place = device.place
    if request.field("reset"):
        place.chosen_stops, place.reach_m = None, models.REACH_M
    else:
        listed, ticked = (
            {(stop, line) for stop, _, line in (value.partition("\t") for value in values)}
            for values in (request.form.get("listed", []), request.form.get("line", []))
        )
        names = set(request.form.get("stop", []))
        try:
            stops.choose(place, "far" in request.query, names, listed, ticked)
        except fetch.Unavailable:
            return http.redirect("/setup/stops")

    def change(record: models.Device) -> None:
        record.place = place

    _save(device, change)
    return http.redirect("/setup")


# --- messages --------------------------------------------------------------------------------


@owner_page("GET", "/setup/messages")
def message_link(request: http.Request, device: models.Device) -> http.Response:
    """The link for family and friends, to share."""
    link = f"{config.settings.public_url}/m/{device.message_link}"
    return http.page("messages.html", device.language, link=link)


@owner_page("GET", "/setup/messages.png")
def message_code(request: http.Request, device: models.Device) -> http.Response:
    """The message link as a QR code, for somebody who sits next to the owner."""
    link = f"{config.settings.public_url}/m/{device.message_link}"
    return http.Response(
        body=canvas.small_png(canvas.qr_code(link, module=10)), content_type="image/png"
    )


@http.route("GET", "/help")
def help_page(request: http.Request) -> http.Response:
    """How the Kindle works, on one page. Programs collect e-mail addresses from public pages, so
    the contact is not in it as text: people see a picture, and `page.js` reads it backwards."""
    mirrored = base64.b64encode(config.settings.contact[::-1].encode()).decode()
    return http.page("help.html", request.lang, mirrored=mirrored)


@http.route("GET", "/help/address.png")
def address_picture(request: http.Request) -> http.Response:
    """The contact address for the help page."""
    return http.Response(
        body=canvas.small_png(canvas.line(config.settings.contact)), content_type="image/png"
    )
