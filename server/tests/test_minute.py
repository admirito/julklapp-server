"""The board keeps step with the clock on the wall."""

import collections.abc
import datetime
import random
import threading
import typing

import pytest

from jana import board, minute, models, pictures
from jana.drawing import board_page, canvas, weather_page
from jana.sources import fetch
from tests import fakes, kindle

#: What passes on a real Kindle besides the wait itself, from one answer to its next question.
TAKES_S = (3.3, 8.8)


@pytest.fixture
def drawn(monkeypatch: pytest.MonkeyPatch) -> list[datetime.datetime]:
    """The minutes that boards with minutes were drawn for. All pages look alike, to save time."""
    page = canvas.png(canvas.blank()[0])
    monkeypatch.setattr(canvas, "png", lambda image: page)
    for module in (board_page, weather_page):
        monkeypatch.setattr(module, "draw", lambda *args: None)
    minutes: list[datetime.datetime] = []
    build = board.build

    def spy(
        place: models.Place, wanted: board.Layout, now: datetime.datetime, lang: models.Lang
    ) -> board.Board:
        if wanted == "minutes":
            minutes.append(now)
        return build(place, wanted, now, lang)

    monkeypatch.setattr(board, "build", spy)
    return minutes


def _kinds(answer: kindle.Json) -> list[str]:
    assert answer["mode"] == "online"
    return [page["kind"] for page in answer["pages"]]


def _late_s(clock: fakes.Clock, drawn: list[datetime.datetime]) -> float:
    """How long after the start of its minute the last board is seen; less than zero is too soon."""
    return clock.now + minute.LEAD_S - drawn[-1].timestamp()


def _next_question(clock: fakes.Clock, told_s: int, chance: random.Random) -> None:
    clock.sleep(told_s * chance.uniform(0.95, 1.05) + chance.uniform(*TAKES_S))


def test_the_board_changes_with_the_minute(
    reader: kindle.Kindle, set_up: fakes.Phone, clock: fakes.Clock, drawn: list[datetime.datetime]
) -> None:
    chance = random.Random(1)
    clock.later(hours=1, seconds=23)  # no phone page is open
    _next_question(clock, reader.poll()["next_poll_s"], chance)
    for _ in range(300):
        answer = reader.poll()
        assert _late_s(clock, drawn) == 0
        assert answer["time"] == clock.now
        assert _kinds(answer) == ["transit", "weather"]
        _next_question(clock, answer["next_poll_s"], chance)
    assert drawn[-1] - drawn[-300] == datetime.timedelta(minutes=299)


@pytest.mark.parametrize("second", range(0, 60, 7))
def test_after_any_start_it_is_soon_in_step(
    reader: kindle.Kindle,
    set_up: fakes.Phone,
    clock: fakes.Clock,
    drawn: list[datetime.datetime],
    second: int,
) -> None:
    chance = random.Random(second)
    clock.later(hours=1, seconds=second)
    _next_question(clock, reader.poll()["next_poll_s"], chance)
    reader.poll()
    assert 0 <= _late_s(clock, drawn) < 17
    for _ in range(5):
        _next_question(clock, reader.poll()["next_poll_s"], chance)
        assert _late_s(clock, drawn) < 60


def test_a_board_that_is_not_the_main_page_is_nearly_as_exact(
    reader: kindle.Kindle, set_up: fakes.Phone, clock: fakes.Clock, drawn: list[datetime.datetime]
) -> None:
    chance = random.Random(2)
    reader.extra = {"main": "weather"}
    clock.later(hours=1)
    told = []
    for _ in range(200):
        answer = reader.poll()
        assert _kinds(answer) == ["weather", "transit"]
        told.append(answer["next_poll_s"])
        if len(told) > 2:
            assert 0 <= _late_s(clock, drawn) <= 12
        _next_question(clock, min(60, told[-1]), chance)  # as the app does with a board in front
    clock.later(minutes=5)
    assert reader.poll()["next_poll_s"] == 300


def test_only_who_comes_on_time_waits(
    reader: kindle.Kindle, set_up: fakes.Phone, clock: fakes.Clock
) -> None:
    clock.later(hours=1)
    reader.poll()
    for seconds, battery, waits_s in (
        (49, False, 9),
        (52, True, 0),  # the cable was pulled
        (60, False, 0),  # and is in again
        (10, False, 0),  # somebody has read a message
        (110, False, 0),  # it slept
    ):
        clock.later(seconds=seconds)
        before = clock.now
        assert reader.poll(battery=battery)["time"] == before + waits_s == clock.now


def test_who_does_not_follow_the_minute_is_not_held(
    reader: kindle.Kindle, set_up: fakes.Phone, clock: fakes.Clock
) -> None:
    reader.extra = {"main": "today"}
    clock.later(hours=1)
    assert reader.poll()["next_poll_s"] == 300
    clock.later(seconds=290)
    before = clock.now
    assert reader.poll()["time"] == before == clock.now


@pytest.mark.parametrize("ahead_s", [-110, -45, 0, 45, 110])
def test_minutes_last_as_long_on_a_clock_that_is_wrong(
    reader: kindle.Kindle,
    set_up: fakes.Phone,
    clock: fakes.Clock,
    device: collections.abc.Callable[[], models.Device],
    ahead_s: int,
) -> None:
    def ask() -> kindle.Json:
        reader.extra = {"clock": clock.now + ahead_s}
        return reader.poll()

    clock.later(hours=1)
    ask()
    clock.later(seconds=49)
    asked_at = clock.now
    answer = ask()
    assert clock.now > asked_at  # it was held
    assert device().report.clock_skew_s == ahead_s
    # The app takes the server's time from its own clock to know how old a page is.
    transit = answer["pages"][0]
    assert transit["stale_after_s"] - (clock.now + ahead_s - answer["time"]) == 90
    assert transit["battery"]["stale_after_s"] == 3 * 3600


def test_a_clock_that_the_kindle_will_set_does_not_count(
    reader: kindle.Kindle, set_up: fakes.Phone, clock: fakes.Clock
) -> None:
    for ahead_s in (-5000, -121, 121, 5000):
        reader.extra = {"clock": clock.now + ahead_s}
        assert reader.poll()["pages"][0]["stale_after_s"] == 90


def test_what_the_giver_does_during_the_wait_counts(
    reader: kindle.Kindle,
    set_up: fakes.Phone,
    clock: fakes.Clock,
    giver: fakes.Phone,
    device: collections.abc.Callable[[], models.Device],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def answer_while(action: str, **fields: str) -> kindle.Json:
        reader.poll()
        clock.later(seconds=49)
        press = [lambda: giver.post(f"/admin/{reader.stored['device']}/{action}", **fields)]
        monkeypatch.setattr(pictures, "read_ahead", lambda device: press.pop()())
        answer = reader.poll()
        assert press == []  # it was held, and the giver was there
        return answer

    reader.extra = {"main": "weather"}
    clock.later(hours=1)
    reader.poll()
    clock.later(seconds=5)  # somebody looks at the departures, so it follows the minute
    paused = answer_while("mode", mode="offline")
    assert (paused["mode"], paused["next_poll_s"]) == ("offline", 900)
    giver.post(f"/admin/{reader.stored['device']}/mode", mode="online")
    clock.later(minutes=2)
    answer = answer_while("start-over")
    assert (answer["mode"], [page["kind"] for page in answer["pages"]]) == ("setup", ["starter"])
    assert (device().main, device().place) == ("transit", None)  # not what the old owner chose


def test_the_time_on_top(world: fakes.World) -> None:
    place = models.Place(address=fakes.ADDRESS)
    now = fakes.START
    world.leaving = [
        fakes.departure(now + datetime.timedelta(minutes=minutes), late=0, meters=10)
        for minutes in (0, 5)
    ]
    for age_s, wanted, old_s, delays_old in (
        (60, "minutes", 0, False),
        (240, "minutes", 0, True),
        (240, "clock", 240, False),
        (900, "minutes", 900, False),
    ):
        world.age_s = age_s
        page = board.build(place, typing.cast(board.Layout, wanted), now, "de")
        assert (now - page.at).total_seconds() == old_s
        assert (page.old_delays is not None) == delays_old
    world.age_s = 0
    world.leaving.pop()
    [section] = board.build(place, "minutes", now, "de").sections
    assert section.rows[0].headline == "jetzt"  # what leaves at 14:30 is there at 14:30


def test_a_slow_source_keeps_nobody_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetch, "PATIENCE_S", 0.05)
    cache = fetch.Cache[str]("test", fresh_s=0, keep_s=1000)
    assert cache.get("key", lambda: "old").value == "old"
    go_on = threading.Event()
    asked = []

    def slow() -> str:
        asked.append(1)
        go_on.wait(5)
        return "new"

    assert [cache.get("key", slow).value for _ in range(3)] == ["old"] * 3
    go_on.set()
    cache._asked["key"].thread.join(5)
    assert (cache.last("key"), len(asked)) == ("new", 1)
