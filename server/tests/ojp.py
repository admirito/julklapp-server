"""A stand-in for the Swiss timetable service, which answers like the real one."""

import collections.abc
import datetime
import math
import urllib.error
import xml.etree.ElementTree

from jana import models, stops
from tests import fakes

#: The town hall of Zurich.
ADDRESS = models.Address(
    label="Stadthausquai 17, 8001 Zürich",
    city="Zürich",
    lat=47.3699,
    lon=8.5413,
    tz="Europe/Zurich",
    region="CH-ZH",
)
KEY = "a-secret-key"
NAMES = {"": "http://www.vdv.de/ojp", "siri": "http://www.siri.org.uk/siri"}
ANSWER = """<OJP xmlns="http://www.vdv.de/ojp" xmlns:siri="http://www.siri.org.uk/siri"><OJPResponse>
<siri:ServiceDelivery>{}</siri:ServiceDelivery></OJPResponse></OJP>"""


def tram(
    planned: datetime.datetime,
    line: str = "4",
    destination: str = "Tiefenbrunnen",
    *,
    late: int | None = 0,
    cancelled: bool = False,
    stop: str = "Rathaus",
    meters: float = 150,
) -> models.Departure:
    """A tram in Zurich, as both services know it."""
    return fakes.departure(
        planned, line, destination, late=late, cancelled=cancelled, stop=stop
    ).model_copy(update={"lat": ADDRESS.lat - meters / 111_195, "lon": ADDRESS.lon})


def refusal(status: int) -> urllib.error.HTTPError:
    """A refused request, such as 429 over the limit and 403 for a bad key."""
    return urllib.error.HTTPError("https://service.example", status, "Refused", {}, None)  # type: ignore[arg-type]


class Service:
    """It knows the stops of what leaves, and the next 24 hours. Unless a test says otherwise, a
    tram leaves every twenty minutes, from a stop so many meters away."""

    def __init__(self, clock: fakes.Clock) -> None:
        self.clock = clock
        self.leaving: list[models.Departure] | None = None
        self.meters = 150
        #: What it does in place of an answer: raise this error, or say this.
        self.trouble: Exception | bytes | None = None
        #: When it was asked, and what.
        self.asked: list[tuple[float, str]] = []

    def now_leaving(self) -> list[models.Departure]:
        """All departures from now on."""
        if self.leaving is not None:
            return self.leaving
        first = self.clock.local + datetime.timedelta(minutes=5, seconds=10)
        times = [first + datetime.timedelta(minutes=20 * i) for i in range(3)]
        # The last one is too far ahead for a live time.
        return [
            tram(planned, late=late, meters=self.meters)
            for planned, late in zip(times, (0, 0, None), strict=True)
        ]

    def post(self, url: str, body: str, headers: dict[str, str]) -> bytes:
        """In place of `fetch.post`."""
        assert headers["Authorization"] == f"Bearer {KEY}"
        self.asked.append((self.clock.now, body))
        if isinstance(self.trouble, Exception):
            raise self.trouble
        if self.trouble is not None:
            return self.trouble
        requests = xml.etree.ElementTree.fromstring(body).find(".//siri:ServiceRequest", NAMES)
        assert requests is not None
        answers = [self._answer(request) for request in requests if request.tag.endswith("Request")]
        return ANSWER.format("".join(reversed(answers))).encode()  # in no order

    def _answer(self, request: xml.etree.ElementTree.Element) -> str:
        def said(path: str) -> str:
            return request.findtext(path, "", NAMES)

        kind = "StopEvent" if "StopEvent" in request.tag else "LocationInformation"
        stop, number = said(".//siri:StopPointRef"), said("siri:MessageIdentifier")
        if kind == "StopEvent":
            start = datetime.datetime.fromisoformat(said(".//DepArrTime"))
            found = "".join(self._events(stop, start, int(said(".//NumberOfResults"))))
        elif stop:  # the platform where a tram ends
            name = f"Zürich, {stop.split(':')[1]}"
            found = _place(f"<StopPlaceName><Text>{name}</Text></StopPlaceName>", 0, 0)
        else:
            lat, lon = float(said(".//siri:Latitude")), float(said(".//siri:Longitude"))
            reach_m = float(said(".//Radius")) * math.cos(math.radians(lat))
            found = "".join(
                _stop(name, one)
                for name, one in {one.stop: one for one in self.now_leaving()}.items()
                if stops._distance_m(lat, lon, one.lat, one.lon) <= reach_m
            )
        return f"""<OJP{kind}Delivery><siri:RequestMessageRef>{number}</siri:RequestMessageRef>
            {found}</OJP{kind}Delivery>"""

    def _events(
        self, stop: str, start: datetime.datetime, most: int
    ) -> collections.abc.Iterator[str]:
        end = start + datetime.timedelta(days=1)
        found = [
            one for one in self.now_leaving() if one.stop == stop and start <= one.leaves < end
        ]
        if not found:
            yield """<ErrorCondition><StopEventProblemType>STOPEVENT_NOEVENTFOUND
                </StopEventProblemType></ErrorCondition>"""
        for one in found[:most]:
            live = one.expected and f"<EstimatedTime>{one.expected.isoformat()}</EstimatedTime>"
            # What is live ends at another platform, and has the words of the sign on it.
            words = f"Sign: {one.destination}" if live else f"Zürich, {one.destination}"
            last = f"end:{one.destination}:{'live' if live else 'plan'}"
            yield f"""<StopEventResult><StopEvent><ThisCall><CallAtStop>
                <siri:StopPointRef>{stop}</siri:StopPointRef>
                <ServiceDeparture><TimetabledTime>{one.planned.isoformat()}</TimetabledTime>
                {live or ""}</ServiceDeparture></CallAtStop></ThisCall><Service>
                <Mode><PtMode>tram</PtMode></Mode>
                <PublishedServiceName><Text>{one.line}</Text></PublishedServiceName>
                <DestinationStopPointRef>{last}</DestinationStopPointRef>
                <DestinationText><Text>{words}</Text></DestinationText>
                {"<Cancelled>true</Cancelled>" if one.cancelled else ""}
                </Service></StopEvent></StopEventResult>"""


def _stop(name: str, one: models.Departure) -> str:
    """A stop by the name on the board; its number here is the same name."""
    return _place(
        f"""<StopPlaceRef>{name}</StopPlaceRef>
        <StopPlaceName><Text>Zürich, {name}</Text></StopPlaceName>""",
        one.lat,
        one.lon,
    )


def _place(stop: str, lat: float, lon: float) -> str:
    return f"""<PlaceResult><Place><StopPlace>{stop}</StopPlace><GeoPosition>
        <siri:Longitude>{lon}</siri:Longitude><siri:Latitude>{lat}</siri:Latitude>
        </GeoPosition></Place></PlaceResult>"""
