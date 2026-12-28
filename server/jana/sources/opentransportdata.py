"""Departures in Switzerland from https://opentransportdata.swiss, the national timetable service,
in its format OJP 2.0 (Open Journey Planner). It needs a key, which is free for up to 50 requests a
minute and 20,000 a day.

It tells what leaves from a stop, not what leaves around a point. So the stops are looked up first,
and kept for a day. One request can hold many questions, and still counts as one.
"""

import datetime
import itertools
import math
import re
import time
import typing
import xml.etree.ElementTree

from jana import config, models
from jana.sources import fetch, timetable

URL = "https://api.opentransportdata.swiss/ojp20"
NAME = "opentransportdata.swiss"
#: A request with more questions is refused.
MOST_QUESTIONS = 50
#: Stops and their names are looked up again after a day.
STOPS_FRESH_S = 86400
#: The middle of a large station is up to this far from the platform that the owner ticked.
STATION_M = 500
#: The service drops a departure when its live time has passed, also one that is much too early to
#: be true. So the question starts this far back, or such a train would leave the board before it
#: comes.
LOOK_BACK = datetime.timedelta(minutes=20)
#: How many departures of a stop are asked for at first. The answers are large, so later it is as
#: many as the board could use of the last one, and a few more. If that is too few, as in the first
#: answer of the morning, it is asked again at once, in at most so many rounds.
FIRST, MORE, ROUNDS = 100, 5, 5

VEHICLES: dict[str, models.Vehicle] = {
    "tram": "tram",
    "bus": "bus",
    "trolleyBus": "bus",
    "coach": "bus",
    "metro": "subway",
    "rail": "train",
    "water": "ferry",
    "telecabin": "lift",
    "funicular": "lift",
}
#: Such as "S3", and "SN3" at night.
SUBURBAN = re.compile(r"SN?\d*")
FAR = {"highSpeedRail", "longDistance", "international", "nightRail", "sleeperRailService"}

EVENTS = "StopEventResult/StopEvent"
#: The only error that is an answer.
NOTHING_LEAVES = "STOPEVENT_NOEVENTFOUND"

NAMESPACES = {"": "http://www.vdv.de/ojp", "siri": "http://www.siri.org.uk/siri"}
REQUEST = """<?xml version="1.0" encoding="UTF-8"?>
<OJP xmlns="http://www.vdv.de/ojp" xmlns:siri="http://www.siri.org.uk/siri" version="2.0">
<OJPRequest><siri:ServiceRequest>
<siri:RequestTimestamp>{now}</siri:RequestTimestamp>
<siri:RequestorRef>family-dashboard_prod</siri:RequestorRef>
{questions}
</siri:ServiceRequest></OJPRequest>
</OJP>"""
QUESTION = """<OJP{kind}Request>
<siri:RequestTimestamp>{now}</siri:RequestTimestamp>
<siri:MessageIdentifier>{number}</siri:MessageIdentifier>
{question}
</OJP{kind}Request>"""
STOPS_AROUND = """<InitialInput><GeoRestriction><Circle>
<Center><siri:Longitude>{lon:.5f}</siri:Longitude><siri:Latitude>{lat:.5f}</siri:Latitude></Center>
<Radius>{radius}</Radius>
</Circle></GeoRestriction></InitialInput>
<Restrictions><Type>stop</Type><NumberOfResults>200</NumberOfResults></Restrictions>"""
STOP = """<PlaceRef>
<siri:StopPointRef>{ref}</siri:StopPointRef><Name><Text>-</Text></Name>
</PlaceRef>"""
NAME_OF_STOP = f"""{STOP}
<Restrictions><Type>stop</Type><NumberOfResults>1</NumberOfResults></Restrictions>"""
LEAVING = f"""<Location>{STOP}<DepArrTime>{{start}}</DepArrTime></Location>
<Params><NumberOfResults>{{most}}</NumberOfResults><StopEventType>departure</StopEventType>
<UseRealtimeData>explanatory</UseRealtimeData></Params>"""

type Element = xml.etree.ElementTree.Element
type Position = tuple[float, float]


class _Stop(typing.NamedTuple):
    """A stop with all its platforms, and where its middle is."""

    ref: str
    name: str
    position: Position


#: Once a minute, day and night, is far below what a key allows.
_cache = fetch.Cache[list[models.Departure]](NAME, fresh_s=45, keep_s=3 * 3600)
#: The stops of each place, and when they were looked up.
_stops: dict[str, tuple[list[_Stop], float]] = {}
#: How many departures to ask for, by the number of the stop.
_most: dict[str, int] = {}
#: The names of the stops where trams and buses end, by the number of the platform, each with the
#: time when it was looked up.
_ends: dict[str, tuple[str, float]] = {}


def departures(place: models.Place, reach_m: int) -> fetch.Fetched[list[models.Departure]]:
    """What leaves from the ticked stops of a place, or from all within `reach_m` if none is ticked;
    the soonest first. Nothing means that there is no stop. Raises `fetch.Unavailable`, also when no
    stop has a departure in the next 24 hours: the service knows no more."""
    if not _key():
        raise fetch.Unavailable("no key")
    place_id = f"{place.address!r} {place.chosen_stops or reach_m!r}"
    found = _cache.get(
        place_id, lambda: _departures(place_id, place, reach_m), wait_s=fetch.PATIENCE_S
    )
    stops, _ = _stops[place_id]
    if stops and not found.value:
        raise fetch.Unavailable("nothing leaves in the next 24 hours")
    return found


def _key() -> str:
    """The key from the keys folder, "" for none. One with an odd character counts as none, because
    the error about it would show it."""
    try:
        key = (config.settings.keys / "swiss-key").read_text().strip()
    except OSError, ValueError:
        return ""
    return key if re.fullmatch(r"[!-~]+", key) else ""


def _departures(place_id: str, place: models.Place, reach_m: int) -> list[models.Departure]:
    stops, looked_up = _stops.get(place_id, ([], 0))
    if time.time() - looked_up > STOPS_FRESH_S:
        stops = _find_stops(place, reach_m)
        _stops[place_id] = (stops, time.time())
    return _all_that_counts(stops, place.address.city)


def _all_that_counts(stops: list[_Stop], city: str) -> list[models.Departure]:
    """What the board can use from these stops: what leaves in its window, or the next few of all of
    them, however late. A stop whose answer was cut off before their end is asked again."""
    now = datetime.datetime.fromtimestamp(time.time(), datetime.UTC)
    start = _iso(now - LOOK_BACK)
    most = {stop: _most.get(stop.ref, FIRST) for stop in stops}
    times: dict[_Stop, list[datetime.datetime]] = {}
    found: dict[_Stop, list[models.Departure]] = {}
    board: list[models.Departure] = []
    ask = stops
    for _ in range(ROUNDS):
        if not ask:
            break
        questions = [LEAVING.format(ref=one.ref, start=start, most=most[one]) for one in ask]
        answers = _ask("StopEvent", questions)
        _look_up_ends(answers)
        for stop, answer in zip(ask, answers, strict=True):
            times[stop] = [_planned(event) for event in answer.iterfind(EVENTS, NAMESPACES)]
            found[stop] = _leaving(stop, answer, city)
        board = timetable.upcoming(itertools.chain(*found.values()), now)
        # Until the board has enough, an answer that was cut off has to go on, however late it is.
        enough = len(board) >= timetable.AT_LEAST
        end = max(now + timetable.WINDOW, board[-1].leaves if enough else now + timetable.LATEST)
        for one in stops:
            _most[one.ref] = sum(planned <= end for planned in times[one]) + MORE
        ask = [one for one in stops if len(times[one]) >= most[one] and max(times[one]) < end]
        most |= {one: max(FIRST, 2 * most[one]) for one in ask}
    return board


def _find_stops(place: models.Place, reach_m: int) -> list[_Stop]:
    """The stops around the address, or only the ticked ones if all of them are known by name."""
    address, ticked = place.address, {one.name for one in place.chosen_stops or []}
    if ticked:
        reach_m += STATION_M
    # The service measures on a map that is stretched towards the poles.
    radius = round(reach_m / math.cos(math.radians(address.lat)))
    question = STOPS_AROUND.format(lat=address.lat, lon=address.lon, radius=radius)
    [answer] = _ask("LocationInformation", [question])
    stops = [
        _Stop(
            ref=_text(one, "StopPlace/StopPlaceRef"),
            name=timetable.clean(_text(one, "StopPlace/StopPlaceName/Text"), address.city),
            position=_position(one),
        )
        for one in answer.iterfind("PlaceResult/Place", NAMESPACES)
    ]
    if ticked and ticked <= {stop.name for stop in stops}:
        stops = [stop for stop in stops if stop.name in ticked]
    if len(stops) > MOST_QUESTIONS:
        raise LookupError(f"{len(stops)} stops are too many for one request")
    return stops


def _leaving(stop: _Stop, answer: Element, city: str) -> list[models.Departure]:
    """What leaves from a stop, each from its platform."""
    platforms = {
        _text(place, "StopPoint/siri:StopPointRef"): _position(place)
        for place in answer.iterfind("StopEventResponseContext/Places/Place", NAMESPACES)
    }

    def read(event: Element) -> models.Departure | None:
        platform = _text(event, "ThisCall/CallAtStop/siri:StopPointRef")
        return _departure(event, stop.name, platforms.get(platform, stop.position), city)

    events = answer.findall(EVENTS, NAMESPACES)
    return [one for one in fetch.read_each(NAME, events, read) if one]


def _last_platform(event: Element) -> str:
    """Where a tram or bus ends, "" for a train."""
    is_train = _text(event, "Service/Mode/PtMode") == "rail"
    return "" if is_train else _text(event, "Service/DestinationStopPointRef")


def _look_up_ends(answers: list[Element]) -> None:
    """Look up the names of the stops where these trams and buses end. As long as one has a live
    time, its destination is what the sign on it says, such as "Bahnhof Tiefenbrunnen", and else
    what the timetable says. That would make two rows of one line. A train always has the words of
    the timetable, and its last platform is often only where its number changes. If this fails, so
    does the whole answer, and Transitous has the right names."""
    now = time.time()
    events = itertools.chain(*(answer.iterfind(EVENTS, NAMESPACES) for answer in answers))
    platforms = {_last_platform(event) for event in events} - {""}
    unknown = [one for one in platforms if now - _ends.get(one, ("", 0))[1] > STOPS_FRESH_S]
    for some in itertools.batched(sorted(unknown), MOST_QUESTIONS, strict=False):
        questions = [NAME_OF_STOP.format(ref=one) for one in some]
        for one, answer in zip(some, _ask("LocationInformation", questions), strict=True):
            _ends[one] = (_text(answer, "PlaceResult/Place/StopPlace/StopPlaceName/Text"), now)


def _departure(event: Element, stop: str, position: Position, city: str) -> models.Departure | None:
    """A departure in our terms, or None if it only arrives."""
    mode = _text(event, "Service/Mode/PtMode")
    vehicle = VEHICLES.get(mode, "other")
    far = mode == "coach" or _text(event, "Service/Mode/siri:RailSubmode") in FAR
    line = timetable.line(_text(event, "Service/PublishedServiceName/Text"), far)
    if vehicle == "train" and SUBURBAN.fullmatch(line):
        vehicle = "suburban"
    end, _ = _ends.get(_last_platform(event), ("", 0))
    destination = timetable.destination(end or _text(event, "Service/DestinationText/Text"), city)
    if not line or destination in ("", stop):
        return None
    cancelled = "true" in (
        _text(event, "Service/Cancelled"),
        _text(event, "ThisCall/CallAtStop/NotServicedStop"),
    )
    planned, expected = _planned(event), None
    live = _text(event, "ThisCall/CallAtStop/ServiceDeparture/EstimatedTime")
    if live and not cancelled:
        expected = timetable.believed(planned, datetime.datetime.fromisoformat(live))
    lat, lon = position
    return models.Departure(
        stop=stop,
        lat=lat,
        lon=lon,
        line=line,
        vehicle=vehicle,
        destination=destination,
        planned=planned,
        expected=expected,
        cancelled=cancelled,
        far=far,
    )


# --- questions and answers -------------------------------------------------------------------


def _ask(kind: str, questions: list[str]) -> list[Element]:
    """The answers to these questions, in their order, for one request."""
    now = _iso(datetime.datetime.fromtimestamp(time.time(), datetime.UTC))
    numbered = [
        QUESTION.format(kind=kind, now=now, number=number, question=question)
        for number, question in enumerate(questions)
    ]
    body = REQUEST.format(now=now, questions="\n".join(numbered))
    headers = {"Authorization": f"Bearer {_key()}", "Content-Type": "application/xml"}
    root = xml.etree.ElementTree.fromstring(fetch.post(URL, body, headers))
    # They do not have to come in the order of the questions.
    answers = {
        int(_text(answer, "siri:RequestMessageRef")): answer
        for answer in root.iterfind(f".//OJP{kind}Delivery", NAMESPACES)
    }
    for problem in root.iterfind(".//{*}ErrorCondition"):
        words = " ".join("".join(problem.itertext()).split())
        if words != NOTHING_LEAVES:
            raise ValueError(words or "an error without a word")
    return [answers[number] for number in range(len(questions))]


def _text(element: Element, path: str) -> str:
    """The text at a path below an element, "" if there is none."""
    return element.findtext(path, "", NAMESPACES).strip()


def _position(place: Element) -> Position:
    """Latitude and longitude."""
    return (
        float(_text(place, "GeoPosition/siri:Latitude")),
        float(_text(place, "GeoPosition/siri:Longitude")),
    )


def _planned(event: Element) -> datetime.datetime:
    """The timetable's time."""
    planned = _text(event, "ThisCall/CallAtStop/ServiceDeparture/TimetabledTime")
    return datetime.datetime.fromisoformat(planned)


def _iso(when: datetime.datetime) -> str:
    return f"{when:%Y-%m-%dT%H:%M:%SZ}"
