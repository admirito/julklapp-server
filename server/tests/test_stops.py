"""Which stops are on the board: picked by itself, or by the owner."""

import datetime

import pytest

from jana import board, models, sources, stops
from jana.drawing import board_page
from tests import fakes

NOW = fakes.START


def _leaving(stop: str, meters: float, *lines: str, **more: bool) -> list[models.Departure]:
    """Each line twice, the first time in twenty minutes."""
    return [
        fakes.departure(
            NOW + datetime.timedelta(minutes=minutes),
            line,
            stop=stop,
            meters=meters,
            far=more.get("far", False),
        )
        for line in lines
        for minutes in (20, 40)
    ]


@pytest.fixture
def place() -> models.Place:
    """A place whose owner has not chosen anything."""
    return models.Place(name="Zuhause", address=fakes.ADDRESS)


def _titles(place: models.Place) -> list[str]:
    page = board.build(place, "minutes", NOW, "de")
    return [f"{section.title}: {section.note or len(section.rows)}" for section in page.sections]


def test_the_nearest_stops_that_add_a_line(place: models.Place, world: fakes.World) -> None:
    world.leaving = [
        *_leaving("Busbahnhof", 50, "FlixBus", far=True),
        *_leaving("Markt", 100, "4", "6"),
        *_leaving("Dom", 200, "4"),
        *_leaving("Brill", 300, "1", "6"),
        *_leaving("Brill", 300, "8E")[:1],
        *_leaving("Wall", 400, "99")[:1],  # hardly ever
        *_leaving("Bahnhof", 480, "S1"),  # not close
    ]
    shown = stops.on_board(place).value
    assert [stop.name for stop in shown] == ["Markt", "Brill"]
    assert [row.line for row in board.build(place, "minutes", NOW, "de").sections[1].rows] == [
        "1",
        "8E",
    ]


def test_a_closed_stop_does_not_hide_the_next_one(place: models.Place, world: fakes.World) -> None:
    closed = _leaving("Holzmarkt", 100, "4", "5")
    for tram in closed:
        tram.cancelled = True
    world.leaving = [
        *closed,
        *_leaving("Johanneskirche", 300, "4"),
        *(one.model_copy(update={"stop": "Johanneskirche", "lat": 47.9932}) for one in closed[2:]),
        *_leaving("Dom", 400, "4"),
    ]
    sections = board.build(place, "minutes", NOW, "de").sections
    assert [(one.title, [(row.line, row.headline) for row in one.rows]) for one in sections] == [
        ("Holzmarkt", [("4", ""), ("5", "")]),
        ("Johanneskirche", [("4", "in 20 Min.")]),  # line 5 is said once
    ]


def test_in_the_country_the_board_looks_farther(place: models.Place, world: fakes.World) -> None:
    world.leaving = _leaving("Dorf", 2400, "271")
    assert _titles(place) == ["Dorf: 1"]
    world.leaving = []
    assert _titles(place) == []


def test_a_ticked_stop_keeps_its_next_bus(
    place: models.Place, world: fakes.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    saturday = datetime.timedelta(days=4)
    world.leaving = [
        one.model_copy(update={"planned": one.planned + saturday})
        for one in _leaving("Hotel", 100, "472")
    ]
    world.leaving += _leaving("Bahnhof", 2900, "S2")
    assert _titles(place) == ["Bahnhof: 1"]
    place.chosen_stops = [models.ChosenStop(name="Hotel", lat=47.9950, lon=7.852)]
    reaches = []
    departures = world.departures

    def asked(
        address: models.Address, reach_m: int, wait_s: float
    ) -> sources.fetch.Fetched[list[models.Departure]]:
        reaches.append(reach_m)
        return departures(address, reach_m)

    monkeypatch.setattr(world, "departures", asked)
    page = board.build(place, "minutes", NOW, "de")
    assert (page.sections[0].rows[0].headline, reaches) == ("Sa 14:50", [500])


def test_in_the_country_the_station_is_close_too(place: models.Place, world: fakes.World) -> None:
    world.leaving = [
        *_leaving("Neuhaus", 970, "793"),
        *_leaving("Bahnhof", 1130, "S41"),
    ]
    assert _titles(place) == ["Neuhaus: 1", "Bahnhof: 1"]


def test_a_bus_next_week_does_not_hide_the_one_today(
    place: models.Place, world: fakes.World
) -> None:
    monday = [
        one.model_copy(update={"planned": one.planned + datetime.timedelta(days=5)})
        for one in _leaving("Schulhaus", 100, "271")
    ]
    world.leaving = [*monday, *_leaving("Bahnhof", 1100, "S2")]
    assert _titles(place) == ["Bahnhof: 1"]
    world.leaving = [*monday, *_leaving("Nachbardorf", 2900, "284")]
    assert _titles(place) == ["Nachbardorf: 1"]
    world.leaving = monday  # better than nothing
    assert _titles(place) == ["Schulhaus: 1"]
    page = board.build(place, "minutes", NOW, "de")
    assert page.sections[0].rows[0].headline == "So 14:50"


def test_a_renamed_stop_is_found_by_its_position(place: models.Place, world: fakes.World) -> None:
    place.chosen_stops = [models.ChosenStop(name="Markt", lat=47.9950, lon=7.852)]
    world.leaving = [*_leaving("Marktplatz", 100, "4"), *_leaving("Brill", 300, "1")]
    assert _titles(place) == ["Marktplatz: 1"]
    world.leaving = [*_leaving("Markt", 160, "6"), *_leaving("Marktplatz", 100, "4")]
    assert _titles(place) == ["Markt: 1"]  # the name counts first


def test_nothing_leaves_is_said_only_when_it_is_true(
    place: models.Place, world: fakes.World
) -> None:
    chosen = models.ChosenStop(name="Markt", lat=47.9950, lon=7.852, hidden_lines={"2"})
    other = models.ChosenStop(name="Brill", lat=47.9932, lon=7.852)
    place.chosen_stops = [chosen, other]
    quiet = "In den nächsten Stunden fährt hier nichts."

    world.leaving = _leaving("Brill", 300, "1")
    assert _titles(place) == [f"Markt: {quiet}", "Brill: 1"]
    # Only hidden lines leave: that is not nothing, and no reason to take up room.
    world.leaving += _leaving("Markt", 100, "2")
    assert _titles(place) == ["Brill: 1"]
    world.leaving = _leaving("Markt", 100, "2")
    place.chosen_stops = [chosen]
    assert _titles(place) == ["Markt: Von deinen Linien fährt hier gerade keine."]
    # Old data knows nothing about now.
    world.age_s = 3600
    place.chosen_stops = [chosen, other]
    world.leaving = _leaving("Brill", 300, "1")
    assert "keine Daten" in _titles(place)[0]
    world.leaving = []
    with pytest.raises(sources.fetch.Unavailable):
        board.build(place, "minutes", NOW, "de")


def test_what_nobody_can_catch_is_left_out(place: models.Place, world: fakes.World) -> None:
    world.leaving = [
        fakes.departure(NOW + datetime.timedelta(minutes=m, seconds=5), late=0, meters=440)
        for m in (1, 4, 9, 14)
    ]
    [section] = board.build(place, "minutes", NOW, "de").sections
    assert section.walk == "8 Min. zu Fuß"
    assert section.rows[0].headline == "in 9 Min."
    world.leaving = world.leaving[:1]
    [section] = board.build(place, "minutes", NOW, "de").sections
    assert section.rows[0].headline == "in 1 Min."  # better than an empty board


def test_the_owners_choice(place: models.Place, world: fakes.World) -> None:
    world.leaving = [
        *_leaving("Markt", 100, "2", "10", "N1"),
        *_leaving("Brill", 300, "1"),
        *_leaving("Haltepunkt", 1300, "S1"),
    ]
    near = stops.options(place, far=False)
    assert [(one.stop.name, one.shown) for one in near] == [("Markt", True), ("Brill", True)]
    assert near[0].stop.lines == ["2", "10", "N1"]
    far = stops.options(place, far=True)
    assert [one.stop.name for one in far] == ["Markt", "Brill", "Haltepunkt"]

    listed = {(one.stop.name, line) for one in far for line in one.stop.lines}
    ticked = {("Markt", "2"), ("Haltepunkt", "S1")}
    stops.choose(place, True, {"Markt", "Haltepunkt"}, listed, ticked)
    assert place.reach_m == 1400
    assert _titles(place) == ["Markt: 1", "Haltepunkt: 1"]
    # By day the night bus is not listed, and it stays hidden when the owner saves again.
    world.leaving = [one for one in world.leaving if one.line != "N1"]
    both = {("Markt", "2"), ("Markt", "10")}
    stops.choose(place, False, {"Markt"}, both, both)
    assert place.chosen_stops
    assert place.chosen_stops[0].hidden_lines == {"N1"}
    assert place.reach_m == models.REACH_M


def test_a_line_the_owner_never_saw_is_not_hidden(place: models.Place, world: fakes.World) -> None:
    listed = {("Markt", "4"), ("Markt", "6")}
    world.leaving = _leaving("Markt", 100, "4", "6", "N8")  # N8 starts while the page is open
    stops.choose(place, False, {"Markt"}, listed, {("Markt", "4")})
    assert _titles(place) == ["Markt: 2"]
    assert stops.on_board(place).value[0].hidden_lines == {"6"}


def test_long_distance_lines_wait_for_the_owner(place: models.Place, world: fakes.World) -> None:
    trains = _leaving("Bahnhof", 100, "S1")
    far = _leaving("Bahnhof", 100, "ICE", "FlixBus", far=True)
    s1, ice, coach = (("Bahnhof", line) for line in ("S1", "ICE", "FlixBus"))
    world.leaving = trains
    stops.choose(place, False, {"Bahnhof"}, {s1}, {s1})
    world.leaving = trains + far
    assert stops.on_board(place).value[0].hidden_lines == {"ICE", "FlixBus"}
    stops.choose(place, False, {"Bahnhof"}, {s1, ice, coach}, {s1, ice})
    assert stops.on_board(place).value[0].hidden_lines == {"FlixBus"}
    # Saved again while no ICE runs: it stays wanted.
    world.leaving = trains
    stops.choose(place, False, {"Bahnhof"}, {s1}, {s1})
    world.leaving = trains + far
    assert stops.on_board(place).value[0].hidden_lines == {"FlixBus"}


def test_a_full_board_keeps_every_stop(place: models.Place, world: fakes.World) -> None:
    world.leaving = [
        *_leaving("Markt", 100, *map(str, range(1, 30))),
        *(
            one.model_copy(update={"planned": one.planned + datetime.timedelta(hours=1)})
            for one in _leaving("Bahnhof", 300, "RE1")
        ),
    ]
    page = board.build(place, "minutes", NOW, "de")
    assert board_page.fit(page, 1300) == min(board_page.SCALES)
    assert [len(section.rows) for section in page.sections] == [9, 1]
