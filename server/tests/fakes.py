"""Stand-ins for the clock, the data sources and a phone's browser."""

import base64
import datetime
import urllib.parse
import zoneinfo

from jana import models, stops
from jana.sources import fetch
from jana.web import http

ZONE = zoneinfo.ZoneInfo("Europe/Berlin")
#: A Tuesday afternoon in December.
START = datetime.datetime(2026, 12, 15, 14, 30, tzinfo=ZONE)
ADDRESS = models.Address(
    label="Rathausplatz 2, 79098 Freiburg",
    city="Freiburg",
    lat=47.9959,
    lon=7.852,
    tz="Europe/Berlin",
    region="DE-BW",
)


class HttpError(Exception):
    """A response that is not 200."""

    def __init__(self, status: int) -> None:
        super().__init__(status)
        self.status = status


class Clock:
    """A clock that stands still until a test moves it."""

    def __init__(self) -> None:
        self.now = int(START.timestamp())

    @property
    def local(self) -> datetime.datetime:
        """The time at the Kindle."""
        return datetime.datetime.fromtimestamp(self.now, ZONE)

    def time(self) -> float:
        """The same, as the standard library says it."""
        return self.now

    def sleep(self, seconds: float) -> None:
        """A wait that takes no time."""
        self.now = round(self.now + seconds)

    def later(self, **amount: float) -> None:
        """Let time pass."""
        self.now += round(datetime.timedelta(**amount).total_seconds())


def departure(
    planned: datetime.datetime,
    line: str = "4",
    destination: str = "Günterstal",
    *,
    late: int | None = None,
    cancelled: bool = False,
    stop: str = "Bertoldsbrunnen",
    meters: float = 150,
    far: bool = False,
) -> models.Departure:
    """A tram from a stop so many meters south of the address. `late` minutes make it live; None
    means only the timetable is known."""
    expected = None if late is None else planned + datetime.timedelta(minutes=late)
    return models.Departure(
        stop=stop,
        lat=ADDRESS.lat - meters / 111_195,
        lon=ADDRESS.lon,
        far=far,
        line=line,
        vehicle="tram",
        destination=destination,
        planned=planned,
        expected=expected,
        cancelled=cancelled,
    )


class World:
    """Both data sources. Unless a test says otherwise, a tram leaves every ten minutes from a stop
    nearby, and the weather is calm."""

    NAME = "Test"

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.transit_down = False
        self.weather_down = False
        #: Seconds since the data was fetched.
        self.age_s = 0
        #: What leaves, if not the trams.
        self.leaving: list[models.Departure] | None = None

    def find_addresses(self, text: str) -> list[models.Match]:
        """Only the town hall of Freiburg exists."""
        if self.transit_down:
            raise OSError("down")
        match = models.Match(address=ADDRESS, name="Rathausplatz 2", towns=["Freiburg"])
        return [match] if "Rathaus" in text else []

    def find_towns(self, text: str) -> list[models.Match]:
        """Only Freiburg exists here too. The weather service is asked when transit is down."""
        if self.transit_down and self.weather_down:
            raise OSError("down")
        address = ADDRESS.model_copy(update={"label": "Freiburg"})
        match = models.Match(address=address, name="Freiburg", towns=["Freiburg"], is_town=True)
        return [match] if "Freiburg" in text else []

    def departures(
        self, address: models.Address, reach_m: int, wait_s: float = 0
    ) -> fetch.Fetched[list[models.Departure]]:
        """What leaves within reach."""
        if self.transit_down:
            raise fetch.Unavailable("down")
        leaving = self.leaving
        if leaving is None:
            first = self.clock.local + datetime.timedelta(minutes=3, seconds=10)
            leaving = [
                departure(first + datetime.timedelta(minutes=10 * i), late=0) for i in range(6)
            ]
        near = [
            one
            for one in leaving
            if stops._distance_m(address.lat, address.lon, one.lat, one.lon) <= reach_m
        ]
        at = self.clock.now - self.age_s
        return fetch.Fetched([one.model_copy() for one in near], at, self.NAME)

    def forecast(self, address: models.Address) -> fetch.Fetched[models.Forecast]:
        """Dry and cloudy for a week."""
        if self.weather_down:
            raise fetch.Unavailable("down")
        midnight = self.clock.local.replace(hour=0, minute=0)
        hours = [hour(midnight + datetime.timedelta(hours=i)) for i in range(7 * 24)]
        days = [
            models.Day(
                date=(midnight + datetime.timedelta(days=i)).date(),
                low=1,
                high=6,
                sunrise=midnight + datetime.timedelta(days=i, hours=8),
                sunset=midnight + datetime.timedelta(days=i, hours=16),
            )
            for i in range(7)
        ]
        at = self.clock.now - self.age_s
        return fetch.Fetched(models.Forecast(hours=hours, days=days), at, self.NAME)


class Switzerland:
    """The Swiss address search, with what a test puts in."""

    NAME = "Test"

    def __init__(self, *matches: models.Match) -> None:
        self.matches = matches
        self.asked: list[str] = []

    def find_addresses(self, text: str) -> list[models.Match]:
        """Everything, whatever the text is."""
        self.asked.append(text)
        return list(self.matches)


def hour(start: datetime.datetime, sky: models.Sky = "cloudy", gusts: float = 20) -> models.Hour:
    """One hour of weather."""
    return models.Hour(
        start=start, temperature=4, feels_like=1, sky=sky, is_day=8 <= start.hour < 16, gusts=gusts
    )


class Phone:
    """A browser: follows redirects and keeps its cookie."""

    def __init__(self, password: str | None = None) -> None:
        self.headers = {"host": "jana.example", "accept-language": "de-DE"}
        if password:
            login = base64.b64encode(f"admin:{password}".encode()).decode()
            self.headers["authorization"] = f"Basic {login}"
        self.status = 0

    def _ask(self, method: str, address: str, body: bytes = b"") -> str:
        url = urllib.parse.urlsplit(address)
        query = dict(urllib.parse.parse_qsl(url.query))
        response = http.respond(
            http.Request(method=method, path=url.path, query=query, headers=self.headers, body=body)
        )
        if "Set-Cookie" in response.headers:
            self.headers["cookie"] = response.headers["Set-Cookie"].split(";")[0]
        if response.status == 303:
            return self._ask("GET", response.headers["Location"])
        self.status = response.status
        return response.body.decode("utf-8", "replace")

    def get(self, address: str) -> str:
        """Open a page."""
        return self._ask("GET", address)

    scan = get

    def post(self, address: str, /, **fields: str | list[str]) -> str:
        """Send a form."""
        return self._ask("POST", address, urllib.parse.urlencode(fields, doseq=True).encode())
