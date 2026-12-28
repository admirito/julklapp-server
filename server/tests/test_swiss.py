"""Departures in Switzerland: read from the national service, and from Transitous when that one is
in trouble."""

import datetime
import json
import pathlib
import threading
import time

import pytest

from jana import board, config, departures, models, sources, stops
from jana.sources import fetch, opentransportdata, transitous
from tests import fakes, ojp

ZURICH = pathlib.Path(__file__).parent / "zurich"
SWISS, OTHER = opentransportdata.NAME, "Test"


@pytest.fixture
def place() -> models.Place:
    """A home in Zurich whose owner has not chosen anything."""
    return models.Place(address=ojp.ADDRESS)


def _rows(place: models.Place, clock: fakes.Clock) -> list[tuple[str, str, str]]:
    """What a board with minutes says, and its source at the end."""
    page = board.build(place, "minutes", clock.local, "en")
    rows = [
        (row.line, row.destination, row.headline or row.following[0])
        for section in page.sections
        for row in section.rows
    ]
    return [*rows, ("", "", page.source)]


def _source(place: models.Place) -> str:
    return stops.on_board(place).source


# --- a real answer ---------------------------------------------------------------------------


@pytest.fixture
def real(swiss: ojp.Service, clock: fakes.Clock, monkeypatch: pytest.MonkeyPatch) -> models.Place:
    """A place at Zurich's main station, and what both services really said there."""
    clock.now = int(datetime.datetime(2026, 12, 26, 22, 47, tzinfo=datetime.UTC).timestamp())

    def post(url: str, body: str, headers: dict[str, str]) -> bytes:
        name = "departures" if "StopEvent" in body else "ends" if "PlaceRef" in body else "stops"
        return (ZURICH / f"{name}.xml").read_bytes()

    answer = json.loads((ZURICH / "transitous.json").read_text())
    monkeypatch.setattr(fetch, "post", post)
    monkeypatch.setattr(fetch, "get_json", lambda url, params: answer)
    address = ojp.ADDRESS.model_copy(update={"lat": 47.3769, "lon": 8.5402})
    return models.Place(address=address)


def test_a_real_answer_is_read(real: models.Place) -> None:
    found = opentransportdata.departures(real, 500).value
    assert [
        (one.stop, one.line, one.vehicle, one.destination, one.delay_min, one.expected is not None)
        for one in found
        if not one.cancelled
    ] == [
        ("Bahnhofstrasse/HB", "11", "tram", "Tiefenbrunnen", 0, True),
        ("Bahnhofstrasse/HB", "13", "tram", "Frankental", -1, True),
        ("Bahnhofstrasse/HB", "11", "tram", "Auzelg", 2, True),
        ("Bahnhofstrasse/HB", "11", "tram", "Tiefenbrunnen", 1, True),
        ("HB", "IC8", "train", "Bern", 6, True),
        ("HB", "S3", "suburban", "Wetzikon ZH", 0, True),
        ("HB", "IR37", "train", "Basel SBB", 1, True),
        # The sign on the trams says "Bahnhof Tiefenbrunnen", the timetable of tomorrow does not.
        ("Bahnhofstrasse/HB", "11", "tram", "Tiefenbrunnen", 0, False),
    ]
    assert {one.line for one in found if one.far} == {"IC8"}
    [gone] = [one for one in found if one.cancelled]
    assert (gone.line, f"{gone.planned:%H:%M}", gone.expected) == ("11", "23:19", None)
    platforms = {(one.lat, one.lon) for one in found if one.stop == "HB"}
    assert len(platforms) == 3


def test_both_services_name_and_place_everything_alike(real: models.Place) -> None:
    """The owner's ticks are kept by name, and must survive when one steps in for the other."""
    swiss = opentransportdata.departures(real, 500).value
    others = transitous._departures(real.address, 500)
    assert len(others) == 8
    for one in others:
        [same] = [
            twin
            for twin in swiss
            if (twin.stop, twin.line, twin.destination) == (one.stop, one.line, one.destination)
            and f"{twin.planned:%d %H:%M}" == f"{one.planned:%d %H:%M}"
        ]
        assert (same.vehicle, same.far, same.cancelled) == (one.vehicle, one.far, one.cancelled)
        assert (same.expected is None) == (one.expected is None)
        # Each knows the platform, but not always that a train has changed it.
        assert stops._distance_m(same.lat, same.lon, one.lat, one.lon) < 150


# --- who is asked ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("region", "tz", "source"),
    [
        ("CH-ZH", "Europe/Zurich", SWISS),
        (None, "Europe/Zurich", SWISS),
        (None, "Europe/Berlin", OTHER),
        ("DE-BW", "Europe/Zurich", OTHER),  # such as in Büsingen
    ],
)
def test_the_address_decides_who_is_asked(
    swiss: ojp.Service,
    world: fakes.World,
    clock: fakes.Clock,
    region: str | None,
    tz: str,
    source: str,
) -> None:
    world.leaving = swiss.now_leaving()
    place = models.Place(
        address=ojp.ADDRESS.model_copy(update={"region": region, "tz": tz}), name="Home"
    )
    assert _rows(place, clock) == [("4", "Tiefenbrunnen", "in 5 min"), ("", "", source)]
    assert bool(swiss.asked) == (source == SWISS)


@pytest.mark.parametrize("key", [None, "", "\n", "two words", "schlüssel", "\0"])
def test_without_a_good_key_nobody_asks_the_swiss_service(
    swiss: ojp.Service, world: fakes.World, place: models.Place, key: str | None
) -> None:
    file = config.settings.keys / "swiss-key"
    file.unlink() if key is None else file.write_text(key)
    world.leaving = swiss.now_leaving()
    assert (_source(place), swiss.asked) == (OTHER, [])
    file.write_text(ojp.KEY)  # it needs no restart
    assert _source(place) == SWISS


@pytest.mark.parametrize(
    "trouble",
    [
        OSError("down"),
        ojp.refusal(429),
        ojp.refusal(403),
        ojp.refusal(500),
        b"",
        b"<html>Service Unavailable</html>",
        b'{"error": "none"}',
        ojp.ANSWER.format("").encode(),
        ojp.ANSWER.format(
            """<OJPStopEventDelivery><siri:RequestMessageRef>0</siri:RequestMessageRef>
            <ErrorCondition><StopEventProblemType>STOPEVENT_OTHER</StopEventProblemType>
            </ErrorCondition></OJPStopEventDelivery>"""
        ).encode(),
    ],
)
def test_in_trouble_the_board_goes_on_with_transitous(
    swiss: ojp.Service,
    world: fakes.World,
    place: models.Place,
    clock: fakes.Clock,
    trouble: Exception | bytes,
    caplog: pytest.LogCaptureFixture,
) -> None:
    world.leaving = swiss.leaving = [
        ojp.tram(clock.local + datetime.timedelta(minutes=10 * i), late=None) for i in range(1, 30)
    ]
    assert _source(place) == SWISS
    swiss.trouble = trouble
    sources_seen = []
    for _ in range(60):
        clock.later(minutes=1)
        rows = _rows(place, clock)
        assert rows[0][:2] == ("4", "Tiefenbrunnen")
        assert clock.now - stops.on_board(place).at <= departures.YOUNG_S
        sources_seen.append(rows[-1][2])
    # One missing answer is nobody's business.
    assert sources_seen == [SWISS] + 59 * [OTHER]
    swiss.trouble = None
    clock.later(minutes=1)
    assert _source(place) == SWISS
    assert ojp.KEY not in caplog.text + repr(fetch.states)


@pytest.mark.parametrize("down", [True, False])
def test_when_both_have_nothing_the_last_answer_stays(
    swiss: ojp.Service, world: fakes.World, place: models.Place, clock: fakes.Clock, down: bool
) -> None:
    swiss.leaving = [ojp.tram(clock.local + datetime.timedelta(minutes=80))]
    assert _source(place) == SWISS
    swiss.trouble, world.transit_down = OSError("down"), down
    clock.later(minutes=60)
    page = board.build(place, "minutes", clock.local, "de")
    assert (page.source, page.layout, page.sections[0].rows[0].following[0]) == (
        SWISS,
        "clock",
        "15:50",
    )
    clock.later(minutes=30)
    with pytest.raises(fetch.Unavailable):
        board.build(place, "minutes", clock.local, "de")


def test_a_slow_answer_is_for_the_next_board(
    swiss: ojp.Service,
    world: fakes.World,
    place: models.Place,
    clock: fakes.Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fetch, "PATIENCE_S", 0.05)
    world.leaving = swiss.now_leaving()
    go_on = threading.Event()
    post = swiss.post

    def slow(url: str, body: str, headers: dict[str, str]) -> bytes:
        go_on.wait(5)
        return post(url, body, headers)

    monkeypatch.setattr(fetch, "post", slow)
    assert _source(place) == OTHER
    [asked] = opentransportdata._cache._asked.values()
    go_on.set()
    asked.thread.join(5)
    assert _source(place) == SWISS


def test_when_both_hang_nobody_waits_for_long(
    swiss: ojp.Service, place: models.Place, clock: fakes.Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _source(place) == SWISS
    go_on = threading.Event()

    def hang(*request: object) -> bytes:
        go_on.wait(5)
        raise TimeoutError

    monkeypatch.setattr(fetch, "PATIENCE_S", 0.05)
    monkeypatch.setattr(fetch, "post", hang)
    monkeypatch.setattr(fetch, "get_json", hang)
    monkeypatch.setattr(sources, "transit", transitous)
    clock.later(minutes=3)
    started = time.monotonic()
    assert _source(place) == SWISS
    assert time.monotonic() - started < 1
    go_on.set()


def test_an_error_about_the_stops_is_not_kept_for_a_day(
    swiss: ojp.Service, world: fakes.World, place: models.Place, clock: fakes.Clock
) -> None:
    world.leaving = swiss.now_leaving()
    swiss.trouble = ojp.ANSWER.format(
        """<OJPLocationInformationDelivery><siri:RequestMessageRef>0</siri:RequestMessageRef>
        <ErrorCondition><siri:OtherError/></ErrorCondition></OJPLocationInformationDelivery>"""
    ).encode()
    assert _source(place) == OTHER
    swiss.trouble = None
    clock.later(minutes=1)
    assert _source(place) == SWISS


def test_health_names_no_service_that_has_answered_since(
    swiss: ojp.Service, place: models.Place, clock: fakes.Clock, giver: fakes.Phone
) -> None:
    for trouble in (None, OSError("down"), None):
        swiss.trouble = trouble
        clock.later(minutes=1)
        stops.on_board(place)
    clock.later(hours=3)  # nobody asks while the Kindle sleeps
    assert json.loads(giver.get("/health"))["sources_down"] == []
    swiss.trouble = OSError("down")
    stops.on_board(place)
    assert json.loads(giver.get("/health"))["sources_down"] == [SWISS]


# --- what a year brings ----------------------------------------------------------------------


@pytest.mark.parametrize("meters", [150, 2500])
def test_an_hour_with_two_kindles(
    swiss: ojp.Service, place: models.Place, clock: fakes.Clock, meters: int
) -> None:
    """Each gets new data every minute, for one request. In a day that is 2880 of 20,000."""
    swiss.meters = meters
    other = place.model_copy(deep=True)
    other.chosen_stops = [
        models.ChosenStop(name="Rathaus", lat=ojp.ADDRESS.lat, lon=ojp.ADDRESS.lon)
    ]
    other.reach_m = 2600
    for _ in range(60):
        for found in (stops.on_board(place), stops.on_board(other)):
            assert (len(found.value), found.at, found.source) == (1, clock.now, SWISS)
        clock.later(minutes=1)
    assert 120 < len(swiss.asked) <= 125  # and the stops, once


def _every(minutes: float, start: datetime.datetime, count: int) -> list[models.Departure]:
    """Trams of ten lines in turn."""
    times = [start + datetime.timedelta(minutes=minutes * i) for i in range(count)]
    return [ojp.tram(planned, str(i % 10), late=None) for i, planned in enumerate(times)]


def test_every_answer_is_complete(
    swiss: ojp.Service, place: models.Place, clock: fakes.Clock
) -> None:
    """The first one, and the first after a quiet night, when the last one had hardly anything."""
    midnight = clock.local.replace(hour=0, minute=0)
    swiss.leaving = _every(0.4, midnight + datetime.timedelta(hours=29.5), 2000)
    rounds = []
    for hours in (18, 25, 31, 32):  # in the evening, at 1, 7 and 8
        clock.now = int((midnight + datetime.timedelta(hours=hours)).timestamp())
        before = len(swiss.asked)
        [stop] = stops.around(place).value
        rounds.append(len(swiss.asked) - before)
        assert stop.departures[-1].planned >= clock.local + datetime.timedelta(minutes=89)
        assert len(stop.lines) == 10
    assert rounds == [3, 1, 4, 1]  # the first time also for the stops, and where the trams go


def test_at_night_the_first_tram_of_the_morning_is_there(
    swiss: ojp.Service, place: models.Place, clock: fakes.Clock
) -> None:
    clock.now = int(clock.local.replace(hour=1, minute=0).timestamp())
    swiss.leaving = [
        ojp.tram(clock.local.replace(hour=5, minute=minute), late=None) for minute in (2, 17)
    ]
    assert _rows(place, clock) == [("4", "Tiefenbrunnen", "05:02"), ("", "", SWISS)]


def test_a_quiet_hour_shows_the_same_every_minute(
    swiss: ojp.Service, place: models.Place, clock: fakes.Clock
) -> None:
    """The first answer is large and the later ones are small, and nobody can tell."""
    clock.now = int(clock.local.replace(hour=1, minute=0).timestamp())
    morning = clock.local.replace(hour=5)
    swiss.leaving = [
        ojp.tram(morning + datetime.timedelta(minutes=gap * i), line, stop=stop, meters=meters)
        for stop, line, gap, meters in (("Dorf", "1", 90, 100), ("Bahnhof", "2", 10, 200))
        for i in range(60)
    ]
    seen = []
    for _ in range(5):
        seen.append([(one.name, len(one.departures)) for one in stops.around(place).value])
        clock.later(minutes=1)
    assert seen == [[("Dorf", 4), ("Bahnhof", 36)]] * 5
    assert "<NumberOfResults>100</NumberOfResults>" not in swiss.asked[-1][1]


def test_a_weekend_without_a_bus_is_left_to_transitous(
    swiss: ojp.Service, world: fakes.World, place: models.Place, clock: fakes.Clock
) -> None:
    monday = ojp.tram(clock.local + datetime.timedelta(days=2))
    world.leaving = swiss.leaving = [monday]
    assert _rows(place, clock) == [("4", "Tiefenbrunnen", "Thu 14:30"), ("", "", OTHER)]


def test_nobody_says_that_nothing_leaves_while_transitous_is_down(
    swiss: ojp.Service, world: fakes.World, place: models.Place, clock: fakes.Clock
) -> None:
    """The next bus leaves on Monday, and the Swiss service cannot know it."""
    swiss.leaving = [ojp.tram(clock.local + datetime.timedelta(days=2))]
    world.transit_down = True
    with pytest.raises(fetch.Unavailable):
        stops.on_board(place)
    assert fetch.states[SWISS].last_error is None  # it has done nothing wrong


def test_without_a_stop_nearby_the_next_one_is_found_without_transitous(
    swiss: ojp.Service, world: fakes.World, place: models.Place
) -> None:
    swiss.meters = 1100
    world.transit_down = True
    [stop] = stops.on_board(place).value
    assert (stop.name, stop.distance_m) == ("Rathaus", 1100)


def test_a_line_has_one_row_live_and_by_the_timetable(
    swiss: ojp.Service, place: models.Place, clock: fakes.Clock
) -> None:
    """The live trip has the words of its sign, and ends at another platform of the same stop."""
    soon = clock.local + datetime.timedelta(minutes=13)
    swiss.leaving = [ojp.tram(soon), ojp.tram(soon + datetime.timedelta(minutes=30), late=None)]
    assert _rows(place, clock) == [("4", "Tiefenbrunnen", "in 13 min"), ("", "", SWISS)]
    asked = len(swiss.asked)
    clock.later(minutes=1)
    _source(place)
    assert len(swiss.asked) == asked + 1  # the names are looked up once


def test_a_live_time_much_too_early_does_not_take_the_tram_away(
    swiss: ojp.Service, place: models.Place, clock: fakes.Clock
) -> None:
    swiss.leaving = [ojp.tram(clock.local + datetime.timedelta(minutes=6), late=-20)]
    assert _rows(place, clock)[0] == ("4", "Tiefenbrunnen", "in 6 min")


def test_a_ticked_stop_without_departures_says_so(
    swiss: ojp.Service, place: models.Place, clock: fakes.Clock
) -> None:
    soon = clock.local + datetime.timedelta(minutes=9)
    swiss.leaving = [
        ojp.tram(soon),
        ojp.tram(soon + datetime.timedelta(days=3), "5", stop="Helmhaus"),
        ojp.tram(soon, "7", stop="Central", meters=300),
    ]
    place.chosen_stops = [
        models.ChosenStop(name=name, lat=ojp.ADDRESS.lat, lon=ojp.ADDRESS.lon)
        for name in ("Rathaus", "Helmhaus")
    ]
    page = board.build(place, "minutes", clock.local, "en")
    assert [(one.title, len(one.rows), one.note) for one in page.sections] == [
        ("Helmhaus", 0, "Nothing leaves here in the next hours."),
        ("Rathaus", 1, ""),
    ]
    assert "Central" not in swiss.asked[-1][1]  # nobody needs what is not ticked


def test_the_new_timetable_in_december(
    swiss: ojp.Service, place: models.Place, clock: fakes.Clock
) -> None:
    """A stop gets another name. The owner's tick finds it by its position."""
    place.chosen_stops = [
        models.ChosenStop(name="Rathaus", lat=ojp.ADDRESS.lat - 0.00135, lon=ojp.ADDRESS.lon)
    ]
    assert _source(place) == SWISS
    clock.later(hours=25)
    swiss.leaving = [ojp.tram(clock.local + datetime.timedelta(minutes=5), stop="Limmatquai")]
    page = board.build(place, "minutes", clock.local, "en")
    assert ([one.title for one in page.sections], page.source) == (["Limmatquai"], SWISS)


def test_a_tick_is_never_lost_without_a_word(
    swiss: ojp.Service, world: fakes.World, place: models.Place, clock: fakes.Clock
) -> None:
    """The page came from one service, and what the owner ticked there goes to the other. They
    measure the way to a stop in two ways."""
    soon = clock.local + datetime.timedelta(minutes=9)
    swiss.leaving = [ojp.tram(soon), ojp.tram(soon, "7", stop="Central", meters=530)]
    world.leaving = [ojp.tram(soon), ojp.tram(soon, "7", stop="Central", meters=480)]
    swiss.trouble = OSError("down")
    assert [one.stop.name for one in stops.options(place, far=False)] == ["Rathaus", "Central"]
    swiss.trouble = None
    clock.later(minutes=1)
    with pytest.raises(fetch.Unavailable):
        stops.choose(place, False, {"Central"}, {("Central", "7")}, {("Central", "7")})
    assert place.chosen_stops is None


def test_too_many_stops_are_left_to_transitous(
    swiss: ojp.Service, world: fakes.World, place: models.Place, clock: fakes.Clock
) -> None:
    """The phone page can look 1500 m far, which is half of a city."""
    soon = clock.local + datetime.timedelta(minutes=9)
    world.leaving = swiss.leaving = [
        ojp.tram(soon, stop=f"Platz {i}", meters=20 * i) for i in range(70)
    ]
    assert _source(place) == SWISS
    assert stops.around(place, stops.FAR_M).source == OTHER
