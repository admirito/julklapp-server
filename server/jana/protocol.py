"""The Kindle's side of the server: a poll comes in, a signed answer goes out (CONTRACT.md 2)."""

import functools
import hmac
import json
import logging
import typing

import pydantic

from jana import config, live, messages, minute, models, pictures, releases, signing, store

log = logging.getLogger(__name__)

type DeviceId = typing.Annotated[str, pydantic.Field(pattern=r"^d-[0-9a-f]{12}$")]
type Nonce = typing.Annotated[str, pydantic.Field(pattern=r"^[0-9a-f]{32}$")]
type Sha256 = typing.Annotated[str, pydantic.Field(pattern=r"^[0-9a-f]{64}$")]
type Short = typing.Annotated[str, pydantic.Field(max_length=40)]
#: An empty list of the Kindle arrives as `{}`: Lua has only one kind of table.
type ListOf[T] = typing.Annotated[list[T], pydantic.BeforeValidator(lambda value: value or [])]
type Number = typing.Annotated[int, pydantic.Field(ge=-(10**12), le=10**12)]

#: How soon the Kindle asks again on its charger: in a hurry, with another main page than the
#: departures, and during a pause. The departures keep step with the clock, see `minute`.
HURRY_S = 10
CALM_S = 300
PAUSED_S = 900
#: While it waits for the setup and nobody has touched it for ten minutes, the Kindle asks only this
#: often, whatever the answer says.
IDLE_SETUP_S = 60
ENDED_S = 86400
#: The Kindle sets its clock when it is farther off than this (CONTRACT.md 2.2).
CLOCK_TOLERANCE_S = 120


class Refused(Exception):
    """A request that gets an error instead of an answer."""

    def __init__(self, status: int, reason: str, *, login: bool = False) -> None:
        super().__init__(reason)
        self.status = status
        #: A browser should ask for the giver's password.
        self.login = login


# --- what the Kindle says --------------------------------------------------------------------


class _State(pydantic.BaseModel):
    page: Short | None = None
    fails: Number | None = None
    bad_sigs: Number | None = None


class _Have(pydantic.BaseModel):
    pages: ListOf[Short | Sha256] = pydantic.Field(default=[], max_length=200)
    messages: Short = ""


class PollRequest(pydantic.BaseModel):
    """A poll. Only the first three fields must be right; see `parse`."""

    v: typing.Literal[1]
    device: DeviceId
    nonce: Nonce

    app: Number | None = None
    pack: Number | None = None
    refused_app: Number | None = None
    koreader: Short | None = None
    clock: Number | None = None
    lang: models.Lang | None = None
    #: The page its owner wants first; missing until somebody chooses.
    main: Short | None = None
    power: models.PowerReport = models.PowerReport()
    #: The owner's choice in the Kindle's settings; 0 is only with the power button.
    battery_interval_s: typing.Annotated[int, pydantic.Field(ge=0, le=86400)] | None = None
    showing: Short | None = None
    state: _State = _State()
    have: _Have = _Have()
    #: Messages read on the Kindle.
    read: ListOf[Short] = pydantic.Field(default=[], max_length=500)
    #: It has an unread message of its own, such as one for Jana's birthday, and needs the room.
    box: bool = False
    disk: models.DiskReport | None = None
    home: models.HomeReport | None = None

    @classmethod
    def parse(cls, body: bytes) -> typing.Self:
        """The request. An odd value in an optional field counts as missing: a poll must not
        fail because of a detail that only the giver's page shows."""
        try:
            data = json.loads(body)
            try:
                return cls.model_validate(data)
            except pydantic.ValidationError as error:
                odd = {detail["loc"][0] for detail in error.errors() if detail["loc"]}
                log.warning("poll with odd fields: %s", ", ".join(sorted(map(str, odd))))
                return cls.model_validate({k: v for k, v in data.items() if k not in odd})
        except ValueError, AttributeError:
            raise Refused(400, "not a poll") from None


class Registration(pydantic.BaseModel):
    """What the installer tells about a new Kindle."""

    device: DeviceId
    token_sha256: Sha256


# --- what the server says --------------------------------------------------------------------


type Messages = list[models.Message]


class MessageList(pydantic.BaseModel):
    """The messages, or only the name of the list if the Kindle has it already."""

    rev: str
    list: Messages | None = None


class Town(pydantic.BaseModel):
    """Where the Kindle stands, for the pages it makes itself, also after the online part. It
    keeps the last one it got."""

    #: The name of the town.
    name: str
    #: To about a kilometer: enough for the sun and the weather, and not the address.
    lat: float
    lon: float
    #: State or canton, for the holidays; missing if unknown.
    region: str | None


class PollAnswer(pydantic.BaseModel):
    """The whole state the Kindle should show; CONTRACT.md 2.2 explains each field."""

    v: typing.Literal[1] = 1
    type: typing.Literal["poll"] = "poll"
    device: str
    nonce: str
    time: int
    mode: models.Mode
    lang: models.Lang
    pages: list[pictures.Page]
    messages: MessageList
    next_poll_s: int
    place: Town | None
    support_until: int
    setup_url: str
    message_url: str
    help_url: str
    updates: dict[releases.Kind, releases.Offer]


class TimeAnswer(pydantic.BaseModel):
    """The time. Its `type` keeps it from being passed off as the answer to a poll."""

    v: typing.Literal[1] = 1
    type: typing.Literal["time"] = "time"
    device: DeviceId
    nonce: Nonce
    time: int


# --- requests --------------------------------------------------------------------------------


def register(body: bytes, now: int) -> None:
    """Let a Kindle in. A known one keeps its settings."""
    try:
        new = Registration.model_validate_json(body)
    except ValueError:
        raise Refused(400, "not a registration") from None
    if store.device(new.device):
        with store.editing(new.device) as device:
            device.token_sha256 = new.token_sha256
        return
    store.save_new_device(new_device(new.device, new.token_sha256, now))
    log.info("new Kindle %s", new.device)


def new_device(device_id: str, token_sha256: str, now: int) -> models.Device:
    """A Kindle that waits for its first setup."""
    return models.Device(
        id=device_id,
        token_sha256=token_sha256,
        mode="setup",
        created=now,
        support_until=support_end(now),
        setup_code=store.new_setup_code(),
        old_setup_code=None,
        message_link=store.new_message_link(),
        main="transit",
        place=None,
        started=None,
        rev=1,
        shown_rev=0,
        last_poll=None,
        next_due=None,
        device_lang=None,
        report=models.Report(),
    )


def start_over(device: models.Device, now: int) -> None:
    """Forget everything personal about a Kindle and wait for its first setup again. The Kindle
    notices it by the mode of its next answer and forgets its own side. The giver's label stays."""
    fresh = new_device(device.id, device.token_sha256, now)
    fresh.label = device.label
    store.start_over(fresh)
    pictures.forget(device.id)
    log.info("%s starts over", device.id)


def support_end(start: int) -> int:
    """A year and three weeks after `start`, so that a gift of Christmas Eve does not end on the
    next one. At 12:00 UTC it is the same date in every time zone that matters."""
    return start - start % 86400 + (365 + 21) * 86400 + 43200


def authenticate(token: str, device_id: str | None = None) -> models.Device:
    """The Kindle this token belongs to."""
    token_sha256 = store.sha256(token)
    for device in store.devices():
        same_id = device_id in (None, device.id)
        if same_id and hmac.compare_digest(device.token_sha256, token_sha256):
            return device
    raise Refused(401, "unknown device or wrong token")


def poll(token: str, body: bytes, now: int) -> bytes:
    """Answer a poll with a signed envelope."""
    request = PollRequest.parse(body)
    device = authenticate(token, request.device)
    on_mains = request.power.source == "mains"
    skew_s = request.clock - now if request.clock else None
    calm = device.mode_at(now) == "online" and not _hurry(device, request.showing, now)
    if on_mains and calm and _came(device, now) == "for the minute":
        minute.wait(functools.partial(pictures.read_ahead, device))
        now = store.now()
        # Meanwhile the giver may have started over, or the owner saved something.
        device = authenticate(token, request.device)
    mode = device.mode_at(now)

    with store.editing(device.id) as device:
        # The first poll after "Start over" still names the choice of the old owner.
        if mode != "setup":
            device.main = request.main or device.main
        next_poll_s = _next_poll_s(device, mode, request.showing, on_mains, now)
        pause = now - (device.last_poll or now)
        device.last_poll = now
        # Without its charger the Kindle goes to sleep after a poll, unless it has to hurry.
        stays_awake = on_mains or next_poll_s == HURRY_S
        device.next_due = now + next_poll_s if stays_awake else None
        if mode == "setup" and IDLE_SETUP_S / 2 < pause < IDLE_SETUP_S * 2:
            device.next_due = now + IDLE_SETUP_S
        timer = None if on_mains else request.battery_interval_s
        device.wakes_at = now + timer if timer else None
        device.device_lang = request.lang or device.device_lang
        device.report = models.Report(
            power=request.power,
            battery_interval_s=request.battery_interval_s,
            app=request.app,
            pack=request.pack,
            refused_app=request.refused_app,
            koreader=request.koreader,
            clock_skew_s=skew_s,
            showing=request.showing,
            page=request.state.page,
            fails=request.state.fails,
            bad_sigs=request.state.bad_sigs,
            disk=request.disk,
            home=request.home,
        )
        # A Kindle makes a new nonce for each question. One that cannot write it down sends the old
        # file again, and throws our answer away.
        device.repeats = device.repeats + 1 if request.nonce == device.last_nonce else 0
        device.last_nonce = request.nonce
        if device.repeats:
            log.warning("%s sends the same question again, %d times", device.id, device.repeats)

    inbox = messages.for_kindle(device, now)
    inbox_rev = messages.rev(inbox)
    has_inbox = request.have.messages == inbox_rev
    if has_inbox:
        store.mark_delivered([one.id for one in inbox], now)
    unread = request.box or any(one.id not in request.read for one in inbox)

    pages: list[pictures.Page] = []
    if mode == "setup":
        pages = [pictures.starter(device, now)]
    elif mode == "ended":
        pages = [pictures.farewell(device)]
    elif mode == "online":
        # A clock that is farther off is set by the Kindle with this very answer.
        ahead_s = skew_s if skew_s and abs(skew_s) <= CLOCK_TOLERANCE_S else 0
        pages = pictures.dashboards(device, on_mains, unread, now, ahead_s)
        if not pages:
            mode = "offline"
    named = {page.sha256 for page in pages}
    named |= {page.battery.sha256 for page in pages if page.battery}
    live.answered(device, named, set(request.have.pages))

    public = config.settings.public_url
    return signing.envelope(
        PollAnswer(
            device=device.id,
            nonce=request.nonce,
            time=now,
            mode=mode,
            lang=device.language,
            pages=pages,
            messages=MessageList(rev=inbox_rev, list=None if has_inbox else inbox),
            next_poll_s=next_poll_s,
            place=_town(device),
            support_until=device.support_until,
            setup_url=f"{public}/s/{device.setup_code}",
            message_url=f"{public}/m/{device.message_link}",
            help_url=f"{public}/help",
            updates=releases.offers(device),
        )
    )


def _town(device: models.Device) -> Town | None:
    if device.place is None:
        return None
    address = device.place.address
    return Town(
        name=address.city or address.label,
        lat=round(address.lat, 2),
        lon=round(address.lon, 2),
        region=address.region,
    )


def _hurry(device: models.Device, showing: str | None, now: int) -> bool:
    """Somebody has a phone in the hand and waits for the Kindle."""
    return showing == "setup" or live.phone_open(device.id, now)


def _came(device: models.Device, now: int) -> typing.Literal["early", "for the minute", "any time"]:
    """Why it comes now. Early means that somebody has touched it. For the minute means that it was
    told to come shortly before the next one, and does. Any time is everything else: it slept, was
    on battery or without Wi-Fi, or does not follow the minute."""
    if device.next_due is None or device.last_poll is None:
        return "any time"
    told_s, pause_s = device.next_due - device.last_poll, now - device.last_poll
    if pause_s < 0.9 * told_s:
        return "early"
    in_step = told_s < CALM_S and pause_s < 1.1 * told_s + 15
    return "for the minute" if in_step else "any time"


def _next_poll_s(
    device: models.Device, mode: models.Mode, showing: str | None, on_mains: bool, now: int
) -> int:
    if mode == "setup" or _hurry(device, showing, now):
        return HURRY_S
    if mode == "ended":
        return ENDED_S
    if mode == "offline":
        return PAUSED_S
    # With the departures in front the Kindle asks every minute, also when another page is the main
    # one. The server sees that only by how early it comes.
    if on_mains and (device.main == "transit" or _came(device, now) == "early"):
        return minute.next_poll_s(now)
    return CALM_S


def time_answer(device: str, nonce: str, now: int) -> bytes:
    """The signed time, for a Kindle whose clock is too wrong for HTTPS."""
    try:
        return signing.envelope(TimeAnswer(device=device, nonce=nonce, time=now))
    except pydantic.ValidationError:
        raise Refused(400, "bad device or nonce") from None
