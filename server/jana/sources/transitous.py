"""Departures and addresses from Transitous (https://transitous.org), a community service that
joins the public timetables and live feeds of many countries behind one API without a key.

One request brings everything that leaves around a point. Its stop ids change with every
timetable, so nothing here uses them.
"""

import datetime
import itertools
import time
import typing
import zoneinfo

from jana import models, regions
from jana.sources import fetch, timetable

API = "https://api.transitous.org/api"
NAME = "Transitous"
#: The source drops a departure when its live time has passed, also a mistaken one. So the request
#: starts this far back, or such a tram would leave the board before it comes.
LOOK_BACK_S = 30 * 60

VEHICLES: dict[str, models.Vehicle] = {
    "TRAM": "tram",
    "BUS": "bus",
    "COACH": "bus",
    "SUBWAY": "subway",
    "SUBURBAN": "suburban",
    "RAIL": "train",
    "REGIONAL_RAIL": "train",
    "REGIONAL_FAST_RAIL": "train",
    "LONG_DISTANCE": "train",
    "HIGHSPEED_RAIL": "train",
    "NIGHT_RAIL": "train",
    "FERRY": "ferry",
    "FUNICULAR": "lift",
    "AERIAL_LIFT": "lift",
}
FAR = {"LONG_DISTANCE", "HIGHSPEED_RAIL", "NIGHT_RAIL", "COACH"}

TOWN_LEVEL = 8
#: The kinds of places that are a town or a part of one. The first two are large cities.
TOWNS = {
    *("place_6", "place_capital_8", "city", "town", "municipality", "village", "hamlet"),
    *("suburb", "quarter", "neighbourhood", "locality"),
}


class _Area(typing.TypedDict, total=False):
    name: str
    #: 4 for a state or canton, 8 for a municipality, more for its parts.
    adminLevel: float
    default: bool


class _Match(typing.TypedDict, total=False):
    """A search result of `/v1/geocode`."""

    name: str
    #: What kind of place it is, such as "village" or "pub_16".
    category: str
    lat: float
    lon: float
    zip: str
    country: str
    tz: str
    areas: list[_Area]


class _Place(typing.TypedDict, total=False):
    """The platform of a departure, and its times."""

    name: str
    lat: float
    lon: float
    pickupType: str
    departure: str
    scheduledDeparture: str
    cancelled: bool


class _StopTime(typing.TypedDict, total=False):
    """A departure of `/v6/stoptimes`."""

    place: _Place
    mode: str
    realTime: bool
    headsign: str
    routeShortName: str
    displayName: str
    tripCancelled: bool
    #: The timetable file it comes from, and the lines in it.
    source: str


# --- requests --------------------------------------------------------------------------------


def find_addresses(text: str) -> list[models.Match]:
    """Addresses, places and stops in Germany and Switzerland that match a typed text. The right
    one is not always among the first: in the order of the source, every town nearby is as good as
    the typed one."""
    return _search({"text": text})


def find_towns(text: str) -> list[models.Match]:
    """Towns and hamlets with such a name."""
    towns = [found for found in _search({"text": text, "type": "PLACE"}) if found.is_town]
    for town in towns:
        town.towns.append(town.name)
    return towns


def _search(params: dict[str, object]) -> list[models.Match]:
    answer = fetch.get_json(f"{API}/v1/geocode", params | {"numResults": 50}, fetch.SEARCH_S)
    matches = typing.cast(list[_Match], answer)
    at_home = [match for match in matches if match.get("country") in ("DE", "CH")]
    return fetch.read_each(NAME, at_home, _match)


def _match(match: _Match) -> models.Match:
    areas = match.get("areas", [])
    city = next((area["name"] for area in areas if area.get("default")), "")
    region = next((area["name"] for area in areas if area.get("adminLevel") == 4), "")
    name, country = match["name"], match["country"]
    town = " ".join(part for part in (match.get("zip"), city) if part)
    return models.Match(
        name=name,
        towns=[
            area["name"]
            for area in areas
            if area.get("default") or area.get("adminLevel", 0) >= TOWN_LEVEL
        ],
        is_town=match.get("category") in TOWNS,
        address=models.Address(
            label=town if name == city else ", ".join(part for part in (name, town) if part),
            city=city,
            lat=match["lat"],
            lon=match["lon"],
            tz=match.get("tz") or ("Europe/Zurich" if country == "CH" else "Europe/Berlin"),
            region=regions.code(country, region),
        ),
    )


#: The source itself hears of delays once a minute, so nothing is gained by asking more often. Every
#: minute is for the mornings, when people leave the house. Every other minute does for the rest of
#: the day, and every fifth at night and while nothing leaves soon. That makes about 700 requests a
#: day for a Kindle on its charger. The service speaks of heavy use from 720 on, and means requests
#: that cost it more than this one.
MORNING = range(6, 9)
DAY = range(5, 23)
A_DAY = datetime.timedelta(days=1)
SOON = datetime.timedelta(minutes=30)
_cache = fetch.Cache[list[models.Departure]](NAME, fresh_s=120, keep_s=3 * 3600)


def departures(
    address: models.Address, reach_m: int, wait_s: float = fetch.LONG_WAIT_S
) -> fetch.Fetched[list[models.Departure]]:
    """Everything that leaves within `reach_m` of an address, the soonest first."""
    key = f"{address.lat:.5f},{address.lon:.5f} {reach_m}"
    now = datetime.datetime.fromtimestamp(time.time(), zoneinfo.ZoneInfo(address.tz))
    minutes = _pause_min(_cache.last(key) or [], now)
    # The board comes for new data a few seconds before the minute, not always the same number.
    return _cache.get(key, lambda: _departures(address, reach_m), minutes * 60 - 15, wait_s)


def _pause_min(known: list[models.Departure], now: datetime.datetime) -> int:
    """For how many minutes the last answer is good enough."""
    # Such a place needs further requests farther out.
    if not any(one.leaves < now + A_DAY for one in known):
        return 20
    leaves_soon = any(now < one.leaves < now + SOON for one in known)
    if now.hour not in DAY or not leaves_soon:
        return 5
    return 1 if now.hour in MORNING else 2


def _departures(address: models.Address, reach_m: int) -> list[models.Departure]:
    now = datetime.datetime.fromtimestamp(time.time(), datetime.UTC)
    start = now - datetime.timedelta(seconds=LOOK_BACK_S)
    params = {
        "center": f"{address.lat:.6f},{address.lon:.6f}",
        "radius": reach_m,
        "time": f"{start:%Y-%m-%dT%H:%M:%SZ}",
        "window": LOOK_BACK_S + round(timetable.WINDOW.total_seconds()),
        "n": timetable.AT_LEAST,
        "arriveBy": "false",
    }
    answer = typing.cast(dict[str, list[_StopTime]], fetch.get_json(f"{API}/v6/stoptimes", params))
    feeds: dict[str, list[models.Departure]] = {}
    for one in answer["stopTimes"]:
        departure = _departure(one, address.city)
        if departure:
            feeds.setdefault(one.get("source", "").split("/")[0], []).append(departure)
    # Where two feeds overlap, the one that knows most comes first and the others add to it.
    largest_first = sorted(feeds.values(), key=len, reverse=True)
    return timetable.upcoming(itertools.chain(*largest_first), now)


def _departure(one: _StopTime, city: str) -> models.Departure | None:
    """A departure in our terms, or None if nobody can board it."""
    place, far = one["place"], one.get("mode") in FAR
    # Only `displayName` has the line of a train.
    line = timetable.line(one.get("displayName") or one.get("routeShortName") or "", far)
    stop = timetable.clean(place["name"], city)
    destination = timetable.destination(one.get("headsign") or "", city)
    cancelled = bool(place.get("cancelled") or one.get("tripCancelled"))
    # Nobody can board what is cancelled, and that is worth knowing.
    closed = place.get("pickupType") == "NOT_ALLOWED" and not cancelled
    if closed or not line or destination in ("", stop):
        return None
    planned = datetime.datetime.fromisoformat(place["scheduledDeparture"])
    expected = None
    if one.get("realTime") and not cancelled:
        live = datetime.datetime.fromisoformat(place["departure"])
        expected = timetable.believed(planned, live)
    return models.Departure(
        stop=stop,
        lat=place["lat"],
        lon=place["lon"],
        line=line,
        vehicle=VEHICLES.get(one.get("mode", ""), "other"),
        destination=destination,
        planned=planned,
        expected=expected,
        cancelled=cancelled,
        far=far,
    )
