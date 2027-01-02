"""The server's own records: what the database keeps about a Kindle, its place and its messages."""

import datetime
import typing
import zoneinfo

import pydantic

type Lang = typing.Literal["de", "en"]
type Mode = typing.Literal["setup", "online", "offline", "ended"]
type Dashboard = typing.Literal["transit", "weather"]
type Vehicle = typing.Literal[
    "tram", "bus", "subway", "suburban", "train", "ferry", "lift", "other"
]

LANGS: tuple[Lang, ...] = ("de", "en")
DASHBOARDS: tuple[Dashboard, ...] = ("transit", "weather")
#: An easy walk. Stops are looked for this far, unless there are none or the owner wants more.
REACH_M = 500


def _known_zone(name: str) -> str:
    try:
        zoneinfo.ZoneInfo(name)
    except ValueError, OSError, zoneinfo.ZoneInfoNotFoundError:
        raise ValueError("unknown time zone") from None
    return name


class Address(pydantic.BaseModel):
    """A found address, as the owner picks it from the search results."""

    label: str = pydantic.Field(max_length=200)
    city: str = pydantic.Field(max_length=100)
    lat: float = pydantic.Field(ge=-90, le=90)
    lon: float = pydantic.Field(ge=-180, le=180)
    #: Such as "Europe/Berlin".
    tz: typing.Annotated[str, pydantic.AfterValidator(_known_zone)]
    #: State or canton, such as "DE-BW" or "CH-ZH"; see `regions`.
    region: str | None = pydantic.Field(default=None, pattern=r"^(DE|CH)-[A-Z]{2}$")


class Match(pydantic.BaseModel):
    """An address as a search found it, with what is needed to compare it with the typed text."""

    address: Address
    #: The street with the number, or the name of the farm, the stop or the town.
    name: str
    #: The names of the town it is in, such as those of the village and its municipality.
    towns: list[str]
    #: It is a whole town or hamlet.
    is_town: bool = False


class ChosenStop(pydantic.BaseModel):
    """A stop the owner ticked. It has no id of a data source, so the source can be replaced."""

    name: str
    lat: float
    lon: float
    #: Lines the owner never takes. A line that nobody knew before is shown, unless it is a
    #: long-distance one: those have to be ticked.
    hidden_lines: set[str] = set()
    ticked_lines: set[str] = set()


class Place(pydantic.BaseModel):
    """Where the Kindle stands, and what its departure board shows."""

    #: The owner's own name for it, the title of every dashboard; None is "Home" in the Kindle's
    #: language.
    name: str | None = None
    address: Address
    #: How far from the address stops are looked for.
    reach_m: int = REACH_M
    #: None until the owner chooses: the board then picks the nearest stops by itself.
    chosen_stops: list[ChosenStop] | None = None


class PowerReport(pydantic.BaseModel):
    """How the Kindle is powered, as it says in a poll."""

    source: typing.Literal["mains", "battery"] = "mains"
    #: Percent.
    battery: int | None = None


type Count = typing.Annotated[int, pydantic.Field(ge=0, le=10**12)]


class DiskReport(pydantic.BaseModel):
    """How full the Kindle's disks are, and what its app has removed there (CONTRACT.md 2.1)."""

    #: Free KB in /var, the 64 MB of memory that its whole system shares, and on the storage.
    var_kb: Count | None = None
    us_kb: Count | None = None
    #: What the Kindle's metrics service still wants to send.
    records_kb: Count | None = None
    #: Files of that service which the app found in /var when it started, and how many came since.
    found: Count | None = None
    found_kb: Count | None = None
    came: Count | None = None


class HomeReport(pydantic.BaseModel):
    """How the stock Home of the Kindle is doing behind the app (CONTRACT.md 2.1)."""

    #: How often it has crashed since the app started.
    crashes: Count = 0
    #: How many crashes in a row the app could not prevent, although it tried. At ten it gives up.
    failed: Count = 0
    #: Amazon's screen after six crashes was there when the app started, and the app has closed it.
    closed: bool = False


class Report(pydantic.BaseModel):
    """What the last poll said about the Kindle's health."""

    power: PowerReport = PowerReport()
    #: How often the timer wakes it on battery; 0 is never, None is unknown.
    battery_interval_s: int | None = None
    app: int | None = None
    pack: int | None = None
    #: An app version the Kindle went back from, after failed starts.
    refused_app: int | None = None
    koreader: str | None = None
    #: The Kindle's clock minus ours.
    clock_skew_s: int | None = None
    showing: str | None = None
    page: str | None = None
    fails: int | None = None
    bad_sigs: int | None = None
    #: None from an app before version 7.
    disk: DiskReport | None = None
    home: HomeReport | None = None


class Device(pydantic.BaseModel):
    """A Kindle and everything its owner chose. It is stored as it is, so every field added from
    now on needs a default, or the server cannot read the Kindles it knows. A field keeps the values
    it may have; a new kind of value gets a new field, so that the version before can read it."""

    id: str
    #: The giver's name for it on their own page, to tell several Kindles apart.
    label: str = ""
    token_sha256: str
    mode: Mode
    created: int
    support_until: int

    #: Opens the settings on a phone; a new one after each save.
    setup_code: str
    #: The code before that, good until the Kindle has fetched the new one.
    old_setup_code: str | None
    #: The secret part of the link that the family uses to send messages.
    message_link: str

    #: The page that the Kindle shows first: a `Dashboard`, or one that it makes by itself.
    main: str
    place: Place | None
    #: The day of the first setup, in the place's time zone.
    started: datetime.date | None

    #: Grows with each change of the settings.
    rev: int
    #: The newest `rev` whose pictures reached the Kindle.
    shown_rev: int

    last_poll: int | None
    #: When it asks again; None if it went to sleep after the last poll.
    next_due: int | None
    #: When its timer wakes it; None on its charger, or if only the power button can do it.
    wakes_at: int | None = None
    #: The language chosen on the Kindle, as it named it in its last poll.
    device_lang: Lang | None
    report: Report
    #: The nonce of its last question, and how often that very question has come again.
    last_nonce: str = ""
    repeats: int = 0

    @property
    def language(self) -> Lang:
        """The language for everything this Kindle and its owner read."""
        return self.device_lang or "de"

    @property
    def zone(self) -> zoneinfo.ZoneInfo:
        """The time zone where the Kindle stands."""
        return zoneinfo.ZoneInfo(self.place.address.tz if self.place else "Europe/Berlin")

    def mode_at(self, now: int) -> Mode:
        """The mode, with support past its last day counted as ended."""
        return "ended" if now >= self.support_until else self.mode


class Message(pydantic.BaseModel):
    """A short text from the family, as the Kindle gets it."""

    id: str
    name: str
    text: str
    day: datetime.date


class StoredMessage(Message):
    """A message with what only the giver sees."""

    device: str
    created: int
    #: When the Kindle first said that it holds the message.
    delivered: int | None


class Departure(pydantic.BaseModel):
    """One vehicle leaving a stop."""

    stop: str
    #: Where its platform is.
    lat: float
    lon: float
    line: str
    vehicle: Vehicle
    destination: str
    #: The timetable's time.
    planned: datetime.datetime
    #: The live forecast; None when only the timetable is known.
    expected: datetime.datetime | None
    cancelled: bool
    #: A long-distance train or coach. It is on the board only if the owner wants it.
    far: bool

    @property
    def leaves(self) -> datetime.datetime:
        """The best known time."""
        return self.expected or self.planned

    @property
    def delay_min(self) -> int:
        """Whole minutes behind the timetable; negative when early."""
        return round((self.leaves - self.planned).total_seconds() / 60)


type Sky = typing.Literal[
    "clear", "partly", "cloudy", "fog", "drizzle", "rain", "heavy_rain", "ice", "snow", "thunder"
]


class Hour(pydantic.BaseModel):
    """The weather in one hour."""

    start: datetime.datetime
    temperature: float
    feels_like: float
    sky: Sky
    is_day: bool
    #: Strongest gusts in km/h.
    gusts: float


class Day(pydantic.BaseModel):
    """What only the day as a whole has; the rest comes from its hours."""

    date: datetime.date
    low: float
    high: float
    sunrise: datetime.datetime
    sunset: datetime.datetime


class Forecast(pydantic.BaseModel):
    """The next week, hour by hour and day by day, in the place's time zone."""

    hours: list[Hour]
    days: list[Day]
