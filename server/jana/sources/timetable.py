"""What the services for departures have in common: how far ahead they are read, which live times
are believed, and how things are named.

The owner's stops and lines are stored by name. So every service has to use the names made here, or
a ticked stop is lost when one steps in for the other.
"""

import collections.abc
import datetime
import itertools
import re

from jana import models

#: How far ahead departures are read: an hour asleep, and half an hour to look at. Where little
#: leaves, at least the next few, however late.
WINDOW = datetime.timedelta(minutes=90)
AT_LEAST = 40
#: But not those of the next season: some stops in the mountains are only for hikers in summer. The
#: board names a later day by its weekday, which is clear for this long.
LATEST = datetime.timedelta(days=6)
#: A live time this long before the timetable is nearly always a mistake: one tram is taken for a
#: later one of the same line. Then only the timetable counts.
TOO_EARLY = datetime.timedelta(minutes=5)


def clean(name: str, city: str) -> str:
    """A stop or destination as people say it: without the operator's additions, and without the
    city it lies in ("Zürich, Paradeplatz" in Zürich is "Paradeplatz")."""
    name = re.sub(rf"\s*\((Kr |Tram|Bus|tief|{re.escape(city)})[^)]*\)| \[\w+\]", "", name)
    name = re.sub(r"^(S\+U|S|U) (?=[A-ZÄÖÜ])", "", name)
    name = re.sub(r" Bhf\b(?!/)", "", name.split(" via ")[0]).strip()
    short = re.sub(rf"^{re.escape(city)}[ ,]+(?=[A-ZÄÖÜ])", "", name) if city else name
    if short == city:
        return f"{city} Bahnhof"
    return "Hauptbahnhof" if short == "Hbf" else short


def destination(name: str, city: str) -> str:
    """Where a vehicle goes. In another town its station is not worth a word: feeds disagree on
    how to write it, and the town says it all. They also disagree on how to write a train that is
    divided on its way, "Neuchâtel | Avenches" or "Neuchâtel/Avenches"."""
    name = clean(re.sub(r", Bhf\b\.?", ", Bahnhof", name), city).replace(" | ", "/")
    return re.sub(r"(?<=\S)((, ?| )(Hbf|Hauptbahnhof)|, ?Bahnhof)$", "", name)


def line(name: str, far: bool) -> str:
    """The line as written on the vehicle. Long-distance trains and buses have a number per trip,
    which nobody looks for, so all of them count as one line such as "ICE"."""
    name = name.split(" (")[0].strip()
    return name.split()[0] if name and far else name


def believed(planned: datetime.datetime, live: datetime.datetime) -> datetime.datetime | None:
    """The live time, unless it is much too early to be true."""
    return None if planned - live >= TOO_EARLY else live


def upcoming(
    found: collections.abc.Iterable[models.Departure], now: datetime.datetime
) -> list[models.Departure]:
    """What the board can use of an answer, the soonest first. Two entries for one departure become
    one, with the names of the first."""
    minutes: dict[tuple[str, str, datetime.datetime], list[models.Departure]] = {}
    for departure in found:
        same_minute = minutes.setdefault((departure.stop, departure.line, departure.planned), [])
        going = departure.destination
        twin = next((one for one in same_minute if _same_town(one.destination, going)), None)
        if twin:
            _join(twin, departure)
        else:
            same_minute.append(departure)
    ahead = [one for one in itertools.chain(*minutes.values()) if now <= one.leaves < now + LATEST]
    ahead.sort(key=lambda departure: departure.leaves)
    return [one for i, one in enumerate(ahead) if i < AT_LEAST or one.leaves < now + WINDOW]


def _join(twin: models.Departure, other: models.Departure) -> None:
    """Two entries for one departure: a train in two halves, or one that is in two feeds. What has a
    live time is not cancelled, and a train leaves when its later half is there."""
    live = [one.expected for one in (twin, other) if one.expected]
    twin.cancelled = not live and (twin.cancelled or other.cancelled)
    twin.expected = max(live, default=None)


def _same_town(one: str, other: str) -> bool:
    """ "Brandenburg" in one feed is "Brandenburg an der Havel" in another."""
    return one.startswith(other) or other.startswith(one)
