"""The departure board as facts and words: which rows it has and what each one says.

It is written for somebody who has never used a departure app: units and words instead of signs,
and no claim that the data does not support. `drawing.board_page` puts it on paper.
"""

import datetime
import itertools
import typing

import pydantic

from jana import models, stops, texts
from jana.sources import fetch

type Layout = typing.Literal["minutes", "clock"]

#: A departure counts as late or early from this many minutes.
NOTABLE_MIN = 2
#: Departures this far ahead show a clock time, not minutes.
MINUTES_BELOW = 60
#: Data older than this no longer carries minutes, and no longer says that nothing leaves.
FRESH_S = 600
#: Delays older than this are named as old next to the minutes.
OLD_S = 180
MINUTES_FOLLOWING = 2
CLOCK_TIMES = 5
#: A line that comes at least this often, and regularly, gets "about every 5 min".
FREQUENT_MIN = 12
#: Tomorrow's times get their weekday, unless they are only these few hours away.
TONIGHT = datetime.timedelta(hours=4)


class Row(pydantic.BaseModel):
    """One line in one direction."""

    line: str
    vehicle: models.Vehicle
    destination: str
    #: The next departure: "in 3 min". Empty in the clock layout, and when all are cancelled.
    headline: str
    #: What comes after it, or all the clock times; from the full text to ever shorter ones, for
    #: the drawing to pick what fits.
    following: list[str]
    #: A word on how true the time is: "on time", "5 min late", "14:22 is cancelled".
    remark: str
    #: The remark is bad news.
    alarm: bool
    #: When the next one leaves, or would have left; the board is sorted by it.
    leaves: datetime.datetime


class Section(pydantic.BaseModel):
    """One stop, with its rows or a note on why there are none."""

    title: str
    walk: str
    rows: list[Row]
    note: str


class Board(pydantic.BaseModel):
    """Everything on the page but the weather."""

    sections: list[Section]
    layout: Layout
    #: The time on top: the minute that "in 3 min" counts from. Clock times stand there for long, so
    #: with them it is when the data came from the source.
    at: datetime.datetime
    #: At least one time is a live forecast.
    live: bool
    #: When the delays came from the source, if that is too long ago to say nothing about it.
    old_delays: datetime.datetime | None
    #: The name of the source.
    source: str


def walk_minutes(distance_m: int) -> int:
    """Minutes on foot: streets are longer than the straight line, at an easy 4.5 km/h."""
    return max(1, round(distance_m * 1.3 / 75))


def _hurry(distance_m: int) -> datetime.timedelta:
    """The walk for somebody in a hurry. What leaves sooner cannot be caught."""
    return datetime.timedelta(minutes=distance_m * 1.2 / 110)


def _clock(when: datetime.datetime, now: datetime.datetime, lang: models.Lang) -> str:
    """A clock time, with the weekday if it is another day."""
    local = when.astimezone(now.tzinfo)
    if local.date() != now.date() and when - now > TONIGHT:
        return f"{texts.weekday_short(local.date(), lang)} {local:%H:%M}"
    return f"{local:%H:%M}"


def _minutes_row(
    running: list[models.Departure], now: datetime.datetime, lang: models.Lang
) -> tuple[str, list[str]]:
    """("in 3 min", ["then in 13 and 23 min", "then in 13 min", ""])."""
    waits = [int((one.leaves - now).total_seconds() // 60) for one in running]
    clocks = [_clock(one.leaves, now, lang) for one in running]
    both = texts.t("and", lang)

    if waits[0] < 1:
        headline = texts.t("now", lang)
    elif waits[0] < MINUTES_BELOW:
        headline = texts.t("in_minutes", lang, n=waits[0])
    else:
        headline = clocks[0]

    # Two delayed trains can come in the same minute; that minute is named once.
    after = [pair for pair in dict(zip(waits, clocks, strict=True)).items() if pair[0] > waits[0]]
    following = [""]
    for count in range(1, min(MINUTES_FOLLOWING, len(after)) + 1):
        later = after[:count]
        soon = both.join(str(wait) for wait, _ in later if wait < MINUTES_BELOW)
        far = both.join(clock for wait, clock in later if wait >= MINUTES_BELOW)
        parts = [texts.t("in_minutes", lang, n=soon)] if soon else []
        if far:
            named_day = not far[0].isdigit()
            parts.append(far if named_day else texts.t("at_time", lang, time=far))
        following.insert(0, texts.t("then", lang, times=both.join(parts)))
    return headline, following


def _clock_row(
    running: list[models.Departure], now: datetime.datetime, lang: models.Lang
) -> list[str]:
    """The timetable's clock times, and the rhythm of a frequent line after its third time, so the
    row still helps long after the first ones have left."""
    # Some trains are in the timetable twice.
    clocks = list(dict.fromkeys(_clock(one.planned, now, lang) for one in running))
    following = [
        "   ".join(clocks[:count]) for count in range(min(CLOCK_TIMES, len(clocks)), 0, -1)
    ]
    gaps = [
        round((after.planned - before.planned).total_seconds() / 60)
        for before, after in itertools.pairwise(running[:8])
    ]
    if len(gaps) >= 4 and max(gaps) <= FREQUENT_MIN and max(gaps) - min(gaps) <= 2:
        rhythm = texts.t("then_every", lang, n=round(sum(gaps) / len(gaps)))
        following = [f"{'   '.join(clocks[:count])}\t{rhythm}" for count in (3, 2, 1)]
    return following


def _all_cancelled(
    cancelled: list[models.Departure], now: datetime.datetime, lang: models.Lang
) -> list[str]:
    """In place of the times, for a line of which nothing is left. The word comes first, so nobody
    takes these for times to catch. Nobody knows when it runs again, so no end is named."""
    clocks = list(dict.fromkeys(_clock(one.planned, now, lang) for one in cancelled))
    return [
        texts.t("all_cancelled", lang, times=", ".join(clocks[:count]))
        + (" …" if count < len(clocks) else "")
        for count in range(min(CLOCK_TIMES, len(clocks)), 0, -1)
    ]


def _remark(
    running: list[models.Departure],
    cancelled: list[models.Departure],
    layout: Layout,
    live_board: bool,
    now: datetime.datetime,
    lang: models.Lang,
) -> tuple[str, bool]:
    """The remark of a row, and whether it is bad news."""
    first = running[0]
    missing = [one for one in cancelled if one.planned <= first.planned]
    if missing:
        return texts.t("cancelled", lang, time=_clock(missing[0].planned, now, lang)), True
    if abs(first.delay_min) >= NOTABLE_MIN:
        key = "late" if first.delay_min > 0 else "early"
        remark = texts.t(key, lang, n=abs(first.delay_min))
        if layout == "clock":
            remark = f"{_clock(first.planned, now, lang)}: {remark}"
        return remark, True
    if layout == "clock" or not live_board:
        return "", False
    return texts.t("on_time" if first.expected else "timetable", lang), False


def _rows(
    departures: list[models.Departure],
    layout: Layout,
    live_board: bool,
    now: datetime.datetime,
    lang: models.Lang,
) -> list[Row]:
    groups: dict[tuple[str, str], list[models.Departure]] = {}
    for departure in departures:
        groups.setdefault((departure.line, departure.destination), []).append(departure)
    rows = []
    for (line, destination), group in groups.items():
        running = [one for one in group if not one.cancelled]
        cancelled = [one for one in group if one.cancelled]
        headline, remark, alarm = "", "", False
        if not running:
            following = _all_cancelled(cancelled, now, lang)
        elif layout == "minutes":
            headline, following = _minutes_row(running, now, lang)
        else:
            running.sort(key=lambda one: one.planned)
            following = _clock_row(running, now, lang)
        if running:
            remark, alarm = _remark(running, cancelled, layout, live_board, now, lang)
        rows.append(
            Row(
                line=line,
                vehicle=group[0].vehicle,
                destination=destination,
                headline=headline,
                following=following,
                remark=remark,
                alarm=alarm,
                leaves=(running or cancelled)[0].leaves,
            )
        )
    return sorted(rows, key=lambda row: row.leaves)


def build(place: models.Place, wanted: Layout, now: datetime.datetime, lang: models.Lang) -> Board:
    """The board for a place; without sections if there is no stop. For minutes, `now` is the minute
    in which it is seen. Raises `fetch.Unavailable`."""
    shown, fetched_at, source = stops.on_board(place)
    read = datetime.datetime.fromtimestamp(fetched_at, now.tzinfo)
    age_s = now.timestamp() - fetched_at
    fresh = age_s < FRESH_S
    layout = wanted if fresh else "clock"
    live = any(one.expected for stop in shown for one in stop.departures)

    sections, quiet = [], []
    for stop in shown:
        ahead = [one for one in stop.departures if one.leaves >= now]
        wanted_lines = [one for one in ahead if one.line not in stop.hidden_lines]
        catchable = [one for one in wanted_lines if one.leaves - now > _hurry(stop.distance_m)]
        section = Section(
            title=stop.name,
            walk=texts.t("walk", lang, n=walk_minutes(stop.distance_m)),
            rows=_rows(catchable or wanted_lines, layout, live, now, lang),
            note="",
        )
        if section.rows:
            sections.append(section)
        elif ahead:
            section.note = texts.t("none_of_yours", lang)
            quiet.append(section)
        else:
            section.note = texts.t("no_departures" if fresh else "no_data", lang)
            sections.append(section)
    if not fresh and not any(section.rows for section in sections):
        raise fetch.Unavailable("nothing left in the old data")
    # A stop where only other lines leave says so only if the board would be empty otherwise.
    return Board(
        sections=sections or quiet,
        layout=layout,
        at=now if layout == "minutes" else read,
        live=live,
        old_delays=read if layout == "minutes" and live and age_s > OLD_S else None,
        source=source,
    )
