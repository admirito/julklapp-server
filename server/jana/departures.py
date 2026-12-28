"""Which service tells the departures around a place.

A Swiss address is served by the national timetable service of Switzerland, every other one by
Transitous. Transitous also steps in whenever the Swiss service has no key, does not answer, or
finds nothing. Both name the stops alike, so the owner's ticks stay right.
"""

import contextlib
import time

from jana import models, sources
from jana.sources import fetch

#: The Swiss service is asked every minute. One answer may be missing, then Transitous takes over.
YOUNG_S = 100


def around(place: models.Place, reach_m: int) -> fetch.Fetched[list[models.Departure]]:
    """Everything that leaves within `reach_m` of a place, the soonest first. Where stops are
    ticked, a source may leave out the others. Raises `fetch.Unavailable`."""
    answers, wait_s = [], fetch.LONG_WAIT_S
    if _in_switzerland(place.address):
        with contextlib.suppress(fetch.Unavailable):
            swiss = sources.swiss_transit.departures(place, reach_m)
            if swiss.value and time.time() - swiss.at < YOUNG_S:
                return swiss
            answers, wait_s = [swiss], fetch.PATIENCE_S
    with contextlib.suppress(fetch.Unavailable):
        answers.append(sources.transit.departures(place.address, reach_m, wait_s))
    if not answers:
        raise fetch.Unavailable("no service tells the departures")
    # An old answer is still better than none, and than an older one.
    return max(answers, key=lambda one: (bool(one.value), one.at))


def _in_switzerland(address: models.Address) -> bool:
    """By its canton, or by the time zone where the canton is not known."""
    if address.region:
        return address.region.startswith("CH-")
    return address.tz == "Europe/Zurich"
