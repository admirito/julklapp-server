"""Which stops the departure board shows.

It is worked out from what leaves around the address right now, at every drawing. So there is no
search that can fail during the setup, and a stop that is renamed, moved or closed needs no care.
Only what the owner ticked is stored.
"""

import collections
import datetime
import math
import re

import pydantic

from jana import departures, models
from jana.sources import fetch

#: Where nothing leaves within the place's own reach, look farther: a walk of 20 minutes, then the
#: next village. A bus on Monday is nothing on a Saturday, as long as another one leaves today.
WIDER_M = (1200, 3000)
A_DAY = datetime.timedelta(days=1)
#: Stops the board picks by itself: the nearest, and more of them only if they are close and add
#: a line. In the country close is also what is only half as far again as the nearest.
AUTOMATIC = 3
CLOSE_M, HALF_AS_FAR_AGAIN = 450, 1.5
#: The owner can look this far for more stops, and then gets this many.
FAR_M = 1500
NEAR_STOPS, FAR_STOPS = 10, 8
#: A stop of another name this close to a ticked one that is gone is the same stop, renamed.
SAME_STOP_M = 100
RAIL: set[models.Vehicle] = {"subway", "suburban", "train"}


class Stop(pydantic.BaseModel):
    """A stop and what leaves there."""

    name: str
    #: The platform nearest to the address.
    lat: float
    lon: float
    distance_m: int
    departures: list[models.Departure]
    #: Lines that are not shown.
    hidden_lines: set[str] = set()

    @property
    def lines(self) -> list[str]:
        """The names of its lines, 2 before 10."""
        return sorted({one.line for one in self.departures}, key=_line_order)

    @property
    def far_lines(self) -> set[str]:
        """Its long-distance lines."""
        return {one.line for one in self.departures if one.far}


def _line_order(line: str) -> tuple[str, int, str]:
    letters, digits = re.match(r"(\D*)(\d*)", line).groups()  # type: ignore[union-attr]
    return letters, int(digits or 0), line


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    return round(math.hypot(x, math.radians(lat2 - lat1)) * 6_371_000)


def around(place: models.Place, reach_m: int = 0) -> fetch.Fetched[list[Stop]]:
    """The stops around a place, nearest first. Raises `fetch.Unavailable`."""
    reach_m = max(reach_m, place.reach_m)
    found = departures.around(place, reach_m)
    for wider_m in WIDER_M:
        # A stop that the owner ticked has its next bus here, however late.
        enough = place.chosen_stops is not None or _leaves_today(found.value, found.at)
        if wider_m > reach_m and not (found.value and enough):
            wider = departures.around(place, wider_m)
            if not found.value or _leaves_today(wider.value, wider.at):
                found = wider
    groups: dict[str, list[models.Departure]] = collections.defaultdict(list)
    for departure in found.value:
        groups[departure.stop].append(departure)

    stops = []
    for name, leaving in groups.items():
        distance_m, lat, lon = min(
            (_distance_m(place.address.lat, place.address.lon, one.lat, one.lon), one.lat, one.lon)
            for one in leaving
        )
        stop = Stop(name=name, lat=lat, lon=lon, distance_m=distance_m, departures=leaving)
        stops.append(stop)
    return fetch.Fetched(sorted(stops, key=lambda stop: stop.distance_m), found.at, found.source)


def _leaves_today(departures: list[models.Departure], now: float) -> bool:
    """Whether something leaves within a day."""
    end = datetime.datetime.fromtimestamp(now, datetime.UTC) + A_DAY
    return any(one.leaves < end for one in departures)


def on_board(place: models.Place) -> fetch.Fetched[list[Stop]]:
    """The stops the board shows, nearest first. Raises `fetch.Unavailable`."""
    stops, at, source = around(place)
    if place.chosen_stops is None:
        today = [stop for stop in stops if _leaves_today(stop.departures, at)]
        return fetch.Fetched(_automatic(today or stops), at, source)
    shown = [_find(chosen, place, stops) for chosen in place.chosen_stops]
    return fetch.Fetched(sorted(shown, key=lambda stop: stop.distance_m), at, source)


def _automatic(stops: list[Stop]) -> list[Stop]:
    """The nearest stop, and up to two more that add a line which runs regularly. A line that runs
    from a nearer stop is not shown twice. What is cancelled there may still run from the next."""
    shown: list[Stop] = []
    covered, told = set[str](), set[str]()
    for stop in stops:
        everyday = set(stop.lines) - stop.far_lines
        runs = collections.Counter(one.line for one in stop.departures if not one.cancelled)
        adds = any(runs[line] > 1 for line in everyday - covered)
        nearest_m = shown[0].distance_m if shown else 0
        close = stop.distance_m <= max(CLOSE_M, HALF_AS_FAR_AGAIN * nearest_m)
        if everyday and (not shown or (close and adds and len(shown) < AUTOMATIC)):
            stop.hidden_lines = covered | stop.far_lines | (told - runs.keys())
            shown.append(stop)
            covered |= everyday & runs.keys()
            told |= everyday
    return shown or stops[:1]


def _find(chosen: models.ChosenStop, place: models.Place, stops: list[Stop]) -> Stop:
    """A ticked stop among those of today: by its name, or else by its position."""
    names = {one.name for one in place.chosen_stops or []}
    found = next((stop for stop in stops if stop.name == chosen.name), None) or next(
        (
            stop
            for stop in stops
            if stop.name not in names
            and _distance_m(chosen.lat, chosen.lon, stop.lat, stop.lon) <= SAME_STOP_M
        ),
        Stop(
            name=chosen.name,
            lat=chosen.lat,
            lon=chosen.lon,
            distance_m=_distance_m(place.address.lat, place.address.lon, chosen.lat, chosen.lon),
            departures=[],
        ),
    )
    found.hidden_lines = chosen.hidden_lines | (found.far_lines - chosen.ticked_lines)
    return found


# --- the owner's choice ----------------------------------------------------------------------


class Option(pydantic.BaseModel):
    """A stop on the phone page."""

    stop: Stop
    shown: bool


def options(place: models.Place, far: bool) -> list[Option]:
    """The stops to tick: those on the board and the others around, nearest first. `far` adds
    stations, and other stops where there are few, within a longer walk."""
    shown = on_board(place).value
    # Where stops are ticked, a source may leave out the others.
    everywhere = place.model_copy(update={"chosen_stops": None})
    others = around(everywhere, FAR_M if far else 0).value
    names = {stop.name for stop in shown}
    near = [stop for stop in others if stop.distance_m <= place.reach_m] or others
    beyond = [stop for stop in others if stop not in near[:NEAR_STOPS]]
    beyond.sort(key=lambda stop: not any(one.vehicle in RAIL for one in stop.departures))
    listed = near[:NEAR_STOPS] + (beyond[:FAR_STOPS] if far else [])
    for stop in listed:
        stop.hidden_lines = stop.far_lines
    found = [Option(stop=stop, shown=True) for stop in shown]
    found += [Option(stop=stop, shown=False) for stop in listed if stop.name not in names]
    return sorted(found, key=lambda option: option.stop.distance_m)


def choose(
    place: models.Place,
    far: bool,
    ticked_stops: set[str],
    listed: set[tuple[str, str]],
    ticked: set[tuple[str, str]],
) -> None:
    """Keep what the owner ticked. `listed` and `ticked` are lines as (stop, line). What was not on
    the page, because it does not run right now, stays as it was. Raises `fetch.Unavailable`, also
    when a ticked stop is gone, as after a change of the source: the page has to be seen anew."""
    before = {one.name: one for one in place.chosen_stops or []}
    chosen, reach_m = [], models.REACH_M
    offered = [option.stop for option in options(place, far)]
    if not ticked_stops <= {stop.name for stop in offered}:
        raise fetch.Unavailable("a ticked stop is no longer there")
    for stop in offered:
        seen = {line for name, line in listed if name == stop.name}
        wanted = {line for name, line in ticked if name == stop.name}
        if stop.name not in ticked_stops or (seen and not wanted):
            continue
        old = before.get(stop.name, models.ChosenStop(name=stop.name, lat=stop.lat, lon=stop.lon))
        chosen.append(
            models.ChosenStop(
                name=stop.name,
                lat=stop.lat,
                lon=stop.lon,
                hidden_lines=(seen - wanted) | (old.hidden_lines - seen),
                ticked_lines=wanted | (old.ticked_lines - seen),
            )
        )
        reach_m = max(reach_m, stop.distance_m + SAME_STOP_M)
    place.chosen_stops, place.reach_m = chosen, reach_m
