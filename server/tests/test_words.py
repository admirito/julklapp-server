"""What the pages say: departures, weather, and both languages."""

import datetime
import re
import string

import pytest

from jana import board, config, models, outlook, texts
from jana.drawing import canvas
from tests import fakes

NOW = fakes.START


def at(minutes: float) -> datetime.datetime:
    """A moment `minutes` from now."""
    return NOW + datetime.timedelta(minutes=minutes)


def _rows(
    departures: list[models.Departure], layout: board.Layout, lang: models.Lang = "de"
) -> list[board.Row]:
    live = any(one.expected for one in departures)
    return board._rows(departures, layout, live, NOW, lang)


# --- departures ------------------------------------------------------------------------------


def test_minutes_have_units_and_the_next_ones_follow() -> None:
    [row] = _rows([fakes.departure(at(m), late=0) for m in (3.5, 13.5, 23.5, 33.5)], "minutes")
    assert row.headline == "in 3 Min."
    assert row.following == ["danach in 13 und 23 Min.", "danach in 13 Min.", ""]
    assert (row.remark, row.alarm) == ("pünktlich", False)
    [row] = _rows([fakes.departure(at(m), late=0) for m in (0.5, 59, 61)], "minutes", "en")
    assert (row.headline, row.following[0]) == ("now", "then in 59 min and at 15:31")


def test_far_departures_show_a_clock_time_and_another_day_its_name() -> None:
    [row] = _rows([fakes.departure(at(m)) for m in (95, 155)], "minutes")
    assert (row.headline, row.following[0]) == ("16:05", "danach um 17:05")
    [row] = _rows([fakes.departure(at(60 * h)) for h in (15, 24, 48)], "minutes")
    assert (row.headline, row.following[0]) == ("Mi 05:30", "danach Mi 14:30 und Do 14:30")
    late = at(60 * 8.5)
    [row] = board._rows([fakes.departure(at(60 * 10))], "minutes", False, late, "de")
    assert row.headline == "00:30"  # tonight needs no name


def test_a_delay_is_counted_in_and_named() -> None:
    [row] = _rows([fakes.departure(at(3), late=5)], "minutes")
    assert (row.headline, row.remark, row.alarm) == ("in 8 Min.", "5 Min. später", True)
    [row] = _rows([fakes.departure(at(-2), late=5)], "minutes")
    assert row.headline == "in 3 Min."  # planned in the past, still to come
    [row] = _rows([fakes.departure(at(3), late=5)], "clock")
    assert (row.following, row.remark) == (["14:33"], "14:33: 5 Min. später")


def test_delayed_trains_that_bunch_up() -> None:
    trains = [fakes.departure(at(m), late=late) for m, late in ((3, 0), (12, 11), (14, 9), (30, 0))]
    [row] = _rows(sorted(trains, key=lambda one: one.leaves), "minutes")
    assert row.following[0] == "danach in 23 und 30 Min."
    trains[1].expected = at(25)
    [row] = _rows(sorted(trains, key=lambda one: one.leaves), "clock")
    assert row.following[0] == "14:33   14:42   14:44   15:00"


def test_a_cancelled_departure_is_named_and_not_offered() -> None:
    trams = [fakes.departure(at(3), cancelled=True), fakes.departure(at(13), late=0)]
    for layout in ("minutes", "clock"):
        [row] = _rows(trams, layout)
        assert (row.remark, row.alarm) == ("14:33 fällt aus", True)
        assert "14:33" not in row.headline + row.following[0]


def test_a_line_whose_departures_are_all_cancelled_says_so() -> None:
    trams = [fakes.departure(at(m), cancelled=True) for m in (3, 13, 23)]
    bus = fakes.departure(at(8), "24", late=0)
    for layout in ("minutes", "clock"):
        row, other = _rows([*trams, bus], layout)
        assert (row.headline, row.following, row.remark) == (
            "",
            ["Fällt aus: 14:33, 14:43, 14:53", "Fällt aus: 14:33, 14:43 …", "Fällt aus: 14:33 …"],
            "",
        )
        assert other.line == "24"
        [row] = _rows(trams[:1], layout, "en")
        assert row.following == ["Cancelled: 14:33"]


def test_timetable_times_are_marked_where_others_are_live() -> None:
    rows = _rows([fakes.departure(at(3), late=0), fakes.departure(at(5), "24")], "minutes")
    assert [row.remark for row in rows] == ["pünktlich", "laut Fahrplan"]
    [row] = _rows([fakes.departure(at(3))], "minutes")
    assert row.remark == ""  # the whole board says it once, at the bottom


def test_clock_times_stay_useful_for_an_hour() -> None:
    [row] = _rows([fakes.departure(at(5 * i + 1)) for i in range(20)], "clock")
    assert row.following[0] == "14:31   14:36   14:41\tdann etwa alle 5 Min."
    [row] = _rows([fakes.departure(at(m)) for m in (1, 4, 20, 23, 50, 70)], "clock")
    assert [text.count(":") for text in row.following] == [5, 4, 3, 2, 1]


def test_a_train_that_is_in_the_timetable_twice() -> None:
    [row] = _rows([fakes.departure(at(m)) for m in (84, 144, 144)], "clock")
    assert row.following[0] == "15:54   16:54"


def test_a_long_word_is_drawn_smaller_before_it_is_cut() -> None:
    word = "Garmisch-Partenkirchen"
    face = canvas.largest_font(word, canvas.SANS, (500, 100), range(62, 31, -2), 1.3)
    assert canvas.shorten(word, face, 500) == word


def test_summer_time_does_not_move_a_departure() -> None:
    before = datetime.datetime(2027, 3, 28, 1, 50, tzinfo=fakes.ZONE)
    bus = fakes.departure(
        before.astimezone(datetime.UTC) + datetime.timedelta(minutes=20, seconds=9)
    )
    [row] = board._rows([bus], "minutes", False, before, "de")
    assert row.headline == "in 20 Min."


def test_the_owners_name_for_the_place_can_be_any_text() -> None:
    assert canvas.writable("Bei Łukasz 🏠", canvas.SANS) == ("Bei Łukasz", canvas.SYMBOLS)
    assert canvas.writable("خانه", canvas.SANS) == ("خانه", canvas.SYMBOLS)
    assert canvas.writable("Zuhause", canvas.SANS) == ("Zuhause", canvas.SANS)


def test_our_fonts_have_every_letter_of_our_texts() -> None:
    everything = {char for pair in texts.TEXTS.values() for text in pair for char in text}
    everything |= set(texts.degrees(-5))
    missing = {char for char in everything if not canvas.has(canvas.SANS, char)}
    assert missing <= {"\n"}


# --- weather ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("wet", "expected"),
    [
        ([], "Es bleibt trocken."),
        (range(24), "Es bleibt nass."),
        ([3, 4], "Trocken bis gegen 17 Uhr, dann Regen."),
        ([14], "Trocken bis morgen gegen 4 Uhr, dann Regen."),
        ([0, 1, 3], "Regen bis gegen 18 Uhr, dann trocken."),  # a short break is no end
        ([0, 1, 9], "Regen bis gegen 16 Uhr, später noch einmal."),
        (range(10), "Regen bis Mitternacht, dann trocken."),
    ],
)
def test_the_weather_in_one_sentence(wet: list[int], expected: str) -> None:
    start = NOW.replace(minute=0)
    hours = [
        fakes.hour(start + datetime.timedelta(hours=i), "rain" if i in wet else "cloudy")
        for i in range(24)
    ]
    assert outlook.sentence(outlook.steady(hours), NOW, "de") == expected


def test_the_hours_agree_with_the_sentence() -> None:
    skies: list[models.Sky] = ["rain", "rain", "cloudy", "cloudy", "rain", "cloudy", "cloudy"]
    start = NOW.replace(minute=0)
    hours = [fakes.hour(start + datetime.timedelta(hours=i), sky) for i, sky in enumerate(skies)]
    steady = outlook.steady(hours)
    assert [hour.sky for hour in steady] == ["rain"] * 5 + ["cloudy"] * 2
    assert outlook.sentence(steady, NOW, "de") == "Regen bis gegen 19 Uhr, dann trocken."


def test_a_storm_matters_more_than_rain() -> None:
    hours = [fakes.hour(NOW, "rain"), fakes.hour(at(60), "rain", gusts=80)]
    storm = "Stormy: gusts up to 80 km/h, strongest at about 15:00."
    assert outlook.sentence(hours, NOW, "en") == storm
    assert outlook.day_word(hours, "de") == "Sturm"


def test_dates_as_people_write_them() -> None:
    day = datetime.date(2027, 12, 15)
    assert texts.full_date(day, "de") == "15. Dezember 2027"
    assert texts.full_date(day, "en") == "December 15, 2027"
    assert texts.day_month(day, "en") == "December 15"


# --- texts -----------------------------------------------------------------------------------


def test_both_languages_have_the_same_placeholders() -> None:
    for key, pair in texts.TEXTS.items():
        german, english = (
            {field for _, field, _, _ in string.Formatter().parse(text) if field} for text in pair
        )
        assert german == english, key


def test_templates_use_only_texts_that_exist() -> None:
    for template in (config.PACKAGE / "web" / "templates").iterdir():
        for key in re.findall(r"\bt\(\"(\w+)\"", template.read_text()):
            assert key in texts.TEXTS, f"{template.name}: {key}"
