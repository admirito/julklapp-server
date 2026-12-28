"""How we read what the services send, and how we live with their bad moments."""

import datetime
import http.server
import threading
import time
import typing

import pytest

from jana import config, models, regions, sources, stops
from jana.sources import fetch, open_meteo, swisstopo, timetable, transitous
from tests import fakes

type Json = dict[str, typing.Any]


def _iso(minutes: int) -> str:
    when = fakes.START + datetime.timedelta(minutes=minutes)
    return when.astimezone(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _stop_time(
    minutes: int, line: str, headsign: str, stop: str = "Freiburg Bertoldsbrunnen", **more: object
) -> Json:
    place = {"name": stop, "lat": 47.9947, "lon": 7.8527, "pickupType": "NORMAL"}
    iso = _iso(minutes)
    return {
        "place": place | {"departure": iso, "scheduledDeparture": iso},
        "mode": "TRAM",
        "realTime": False,
        "headsign": headsign,
        "displayName": line,
        "source": "local.zip/1",
    } | more


def _live(minutes: int, forecast: int, line: str, headsign: str, **more: str) -> Json:
    """A departure with a live time."""
    found = _stop_time(minutes, line, headsign, realTime=True, **more)
    found["place"]["departure"] = _iso(forecast)
    return found


def _cancelled(minutes: int, line: str, headsign: str, **more: str) -> Json:
    """The source closes the doors of what it cancels."""
    found = _stop_time(minutes, line, headsign, **more)
    found["place"] |= {"cancelled": True, "pickupType": "NOT_ALLOWED"}
    return found


def _departures(monkeypatch: pytest.MonkeyPatch, *stop_times: Json) -> list[models.Departure]:
    monkeypatch.setattr(time, "time", fakes.START.timestamp)
    monkeypatch.setattr(fetch, "get_json", lambda url, params: {"stopTimes": list(stop_times)})
    return transitous._departures(fakes.ADDRESS, 500)


def _read(monkeypatch: pytest.MonkeyPatch, *stop_times: Json) -> list[tuple[str, ...]]:
    found = _departures(monkeypatch, *stop_times)
    live = ["live" if one.expected else "plan" for one in found]
    gone = [" cancelled" if one.cancelled else "" for one in found]
    return [(one.stop, one.line, one.destination, live[i] + gone[i]) for i, one in enumerate(found)]


def test_departures_are_cleaned(monkeypatch: pytest.MonkeyPatch) -> None:
    ends_here = _stop_time(4, "1", "Freiburg Bertoldsbrunnen")
    no_boarding = _stop_time(4, "1", "Rieselfeld")
    no_boarding["place"]["pickupType"] = "NOT_ALLOWED"
    assert _read(
        monkeypatch,
        _stop_time(9, "4", "Günterstal"),
        _stop_time(3, "6", "Freiburg Hbf", realTime=True),
        ends_here,
        no_boarding,
        _cancelled(5, "25", "Vauban via Johanneskirche", mode="BUS"),
        _stop_time(7, "ICE 145", "Hamburg Hbf", mode="HIGHSPEED_RAIL"),
    ) == [
        ("Bertoldsbrunnen", "6", "Hauptbahnhof", "live"),
        ("Bertoldsbrunnen", "25", "Vauban", "plan cancelled"),
        ("Bertoldsbrunnen", "ICE", "Hamburg", "plan"),
        ("Bertoldsbrunnen", "4", "Günterstal", "plan"),
    ]


def test_the_same_train_from_two_feeds_is_one_train(monkeypatch: pytest.MonkeyPatch) -> None:
    other: Json = {"source": "country.zip/7", "realTime": True}
    assert _read(
        monkeypatch,
        _stop_time(3, "RE1", "Eisenhüttenstadt, Bahnhof"),
        _stop_time(3, "RE1", "Eisenhüttenstadt", **other),
        _stop_time(5, "RE1", "Brandenburg Hbf"),
        _stop_time(5, "RE1", "Brandenburg an der Havel, Hauptbahnhof", **other),
        _stop_time(8, "RE1", "Magdeburg Hbf"),
        _stop_time(8, "RE1", "Frankfurt (Oder)"),
    ) == [
        ("Bertoldsbrunnen", "RE1", "Eisenhüttenstadt", "live"),
        ("Bertoldsbrunnen", "RE1", "Brandenburg", "live"),
        ("Bertoldsbrunnen", "RE1", "Magdeburg", "plan"),
        ("Bertoldsbrunnen", "RE1", "Frankfurt (Oder)", "plan"),
    ]


def test_a_train_that_is_listed_twice_is_cancelled_only_if_no_part_of_it_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = "country.zip/7"
    found = _departures(
        monkeypatch,
        _cancelled(2, "S1", "Emmendingen"),
        _live(2, 9, "S1", "Emmendingen"),
        _live(12, 12, "S1", "Emmendingen"),  # its second half is late
        _live(12, 17, "S1", "Emmendingen"),
        _cancelled(31, "IC1", "St. Gallen"),
        _live(31, 31, "IC1", "St. Gallen", source=other),
        _stop_time(41, "IC1", "St. Gallen"),  # this feed has not heard of it yet
        _cancelled(41, "IC1", "St. Gallen", source=other),
    )
    minutes = [round((one.leaves - fakes.START).total_seconds() / 60) for one in found]
    assert minutes == [9, 17, 31, 41]
    assert [one.cancelled for one in found] == [False, False, False, True]


def test_a_live_time_much_too_early_is_not_believed(monkeypatch: pytest.MonkeyPatch) -> None:
    found = _departures(
        monkeypatch,
        _live(4, -8, "14", "Meyrin"),
        _live(9, 4, "14", "Meyrin"),
        _live(19, 15, "14", "Meyrin"),
        _live(-3, -3, "14", "Meyrin"),  # it has left
    )
    assert [one.delay_min for one in found] == [0, 0, -4]
    assert [one.expected is None for one in found] == [True, True, False]


def test_swiss_and_berlin_names() -> None:
    assert timetable.clean("Zürich, Paradeplatz", "Zürich") == "Paradeplatz"
    assert timetable.clean("Zürich", "Zürich") == "Zürich Bahnhof"
    assert timetable.clean("S+U Alexanderplatz Bhf (Berlin)", "Berlin") == "Alexanderplatz"
    assert timetable.clean("U Alexanderplatz (Berlin) [Tram]", "Berlin") == "Alexanderplatz"
    assert timetable.destination("Dübendorf, Stettbach", "Zürich") == "Dübendorf, Stettbach"
    assert timetable.destination("Zürich, Bahnhof", "Zürich") == "Bahnhof"
    assert timetable.destination("Wilmersdorf,Bahnhof", "Berlin") == "Wilmersdorf"
    assert timetable.destination("Frankfurt (Oder), Bahnhof", "Berlin") == "Frankfurt (Oder)"
    assert timetable.destination("Sarnen, Bhf.", "Luzern") == "Sarnen"
    assert timetable.destination("Oensingen, Bhf. Süd", "Olten") == "Oensingen, Bahnhof Süd"
    assert timetable.destination("Neuchâtel | Avenches", "Bern") == "Neuchâtel/Avenches"


def test_towns_come_from_the_weather_service_too(monkeypatch: pytest.MonkeyPatch) -> None:
    town = {"name": "Olten", "admin1": "Solothurn", "latitude": 47.35, "longitude": 7.9}
    zone = {"country_code": "CH", "timezone": "Europe/Zurich"}
    answer = {"results": [town | zone, town | zone | {"country_code": "US"}]}
    monkeypatch.setattr(fetch, "get_json", lambda url, params, within_s: answer)
    [found] = open_meteo.find_towns("Olten")
    assert (found.address.label, found.address.region) == ("Olten, Solothurn", "CH-SO")


def test_states_and_cantons_have_one_code_in_every_spelling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert len(regions.NAMES) == 16 + 26
    for country, name, code in (
        ("DE", "Hamburg", "DE-HH"),
        ("DE", "Freie und Hansestadt Hamburg", "DE-HH"),
        ("DE", "Land Berlin", "DE-BE"),
        ("CH", "Fribourg/Freiburg", "CH-FR"),
        ("CH", "Kanton Wallis", "CH-VS"),
        ("CH", "Valais/Wallis", "CH-VS"),
        ("CH", "Graubünden/Grischun/Grigioni", "CH-GR"),
        ("AT", "Wien", None),
        ("DE", "", None),
    ):
        assert regions.code(country, name) == code
    town = {"name": "Chur", "adminLevel": 8.0, "default": True}
    areas = [
        {"name": "Schweiz", "adminLevel": 2.0},
        {"name": "Graubünden/Grischun/Grigioni", "adminLevel": 4.0},
        town,
    ]
    match = {"name": "Bahnhofstrasse 3", "zip": "7000", "country": "CH", "lat": 46.9, "lon": 7.4}
    monkeypatch.setattr(fetch, "get_json", lambda url, params, within_s: [match | {"areas": areas}])
    [found] = transitous.find_addresses("Bahnhofstrasse 3 Chur")
    assert found.address.label == "Bahnhofstrasse 3, 7000 Chur"
    assert (found.address.region, found.towns, found.is_town) == ("CH-GR", ["Chur"], False)


def test_large_cities_are_towns_and_odd_entries_are_skipped(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def place(name: str, category: str, **more: object) -> Json:
        area = {"name": name, "adminLevel": 8.0, "default": True}
        here: Json = {"country": "DE", "lat": 53.1, "lon": 8.8, "tz": "Europe/Berlin"}
        return here | {"name": name, "category": category, "areas": [area]} | more

    answer = [
        place("Bremen", "place_6", zip="28195"),
        place("Neuchâtel", "place_capital_8", country="CH"),
        place("Bremen", "state"),
        place("Bremen", "village", country="US"),
        place("Thun", "town", zip="1" * 300),
        place("Thun", "town", tz="IANA"),
        {"country": "CH"},
    ]
    monkeypatch.setattr(fetch, "get_json", lambda url, params, within_s: answer)
    found = [town.address.label for town in transitous.find_towns("Bremen")]
    assert (found, caplog.text) == (["28195 Bremen", "Neuchâtel"], "")
    del answer[:4]
    assert transitous.find_towns("Bremen") == []
    assert "none of the 3 results can be read" in caplog.text
    assert "1111" not in caplog.text  # nothing of what was found


def test_swiss_houses_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    def house(label: str, detail: str) -> Json:
        return {"attrs": {"label": label, "detail": detail, "lat": 47.37, "lon": 8.54}}

    asked = []

    def search(url: str, params: Json, within_s: float) -> Json:
        asked.append(params["searchText"])
        return {
            "results": [
                house(
                    "Bergweg 231a <b>8499 Oberau</b>",
                    "bergweg 231a 8499 oberau 998 unterau ch zh",
                ),
                house("Dorf # <b>8498 Hinterau</b>", "dorf # 8498 hinterau 997 hinterau ch zh"),
                house("Abroad 1 <b>9490 Vaduz</b>", "abroad 1 9490 vaduz 7001 vaduz li"),
            ]
        }

    monkeypatch.setattr(fetch, "get_json", search)
    [inn, village] = swisstopo.find_addresses("Bahnhofstrasse 5 Oberau")
    assert inn.address.label == "Bergweg 231a, 8499 Oberau"
    assert (inn.towns, inn.address.region) == (["Oberau", "unterau"], "CH-ZH")
    assert (village.name, village.address.label) == ("Dorf", "Dorf, 8498 Hinterau")
    swisstopo.find_addresses("Schloßstrasse 3, Thun")
    swisstopo.find_addresses("a b c d e f g h i j k l")  # it refuses more than ten words
    assert asked == ["Bahnhofstrasse 5 Oberau", "Schlossstrasse 3, Thun", "a b c d e f g h i j"]


def test_a_gap_at_the_end_of_the_forecast_costs_only_that_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    times = [f"2026-12-{day}T{hour:02}:00" for day in (15, 16) for hour in range(24)]
    values: list[float | None] = [4.0] * 47 + [None]
    hourly: Json = dict.fromkeys(open_meteo._Hourly.__annotations__, values)
    hourly |= {"time": times, "weather_code": [3] * 48}
    daily = {
        "time": ["2026-12-15", "2026-12-16", "2026-12-17"],
        "temperature_2m_min": [1, 1, 1],
        "temperature_2m_max": [5, 5, 5],
        "sunrise": ["2026-12-15T08:00"] * 3,
        "sunset": ["2026-12-15T16:00"] * 3,
    }
    monkeypatch.setattr(fetch, "get_json", lambda url, params: {"hourly": hourly, "daily": daily})
    forecast = open_meteo._fetch(48.0, 7.85, "Europe/Berlin")
    assert (len(forecast.hours), len(forecast.days)) == (47, 2)


def test_a_failing_source_keeps_its_last_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr(time, "time", lambda: now)
    cache = fetch.Cache[str]("test", fresh_s=100, keep_s=1000)
    calls = []

    def down() -> str:
        calls.append(now)
        raise OSError("down")

    assert cache.get("key", lambda: "good") == ("good", 1000, "test")
    now += 99
    assert cache.get("key", down).value == "good"
    assert calls == []
    now += 10
    assert cache.get("key", down) == ("good", 1000, "test")
    now += 10
    assert cache.get("key", down).value == "good"
    assert len(calls) == 1  # it gets some rest after a failure
    now += 1000
    with pytest.raises(fetch.Unavailable):
        cache.get("key", down)
    now += 200
    assert cache.get("key", lambda: "back").value == "back"


@pytest.mark.parametrize(("nearest_m", "most"), [(300, 720), (2500, 850)])
def test_a_day_on_the_charger_stays_below_heavy_use(
    monkeypatch: pytest.MonkeyPatch, nearest_m: int, most: int
) -> None:
    now = fakes.START.timestamp()
    asked = []

    def service(url: str, params: Json) -> Json:
        asked.append(now)
        soon = round((now - fakes.START.timestamp()) / 60) + 5
        there = params["radius"] >= nearest_m
        return {"stopTimes": [_stop_time(soon, "4", "Günterstal")] if there else []}

    monkeypatch.setattr(time, "time", lambda: now)
    monkeypatch.setattr(fetch, "get_json", service)
    monkeypatch.setattr(sources, "transit", transitous)
    monkeypatch.setattr(transitous._cache, "_values", {})
    place = models.Place(name="Zuhause", address=fakes.ADDRESS)
    for _ in range(24 * 60):
        assert stops.around(place).value
        now += 60
    assert 600 < len(asked) <= most  # the service calls 720 a day heavy


def test_new_data_comes_when_it_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    def pause(hour: int, leaves_in_min: int) -> int:
        now = fakes.START.replace(hour=hour)
        leaves = now + datetime.timedelta(minutes=leaves_in_min)
        return transitous._pause_min([fakes.departure(leaves)], now)

    assert [pause(hour, 10) for hour in (3, 5, 6, 8, 9, 22, 23)] == [5, 2, 1, 1, 2, 2, 5]
    assert [pause(7, leaves_in_min) for leaves_in_min in (-1, 29, 31)] == [5, 1, 5]
    assert [pause(7, hours * 60) for hours in (23, 25)] == [5, 20]
    assert transitous._pause_min([], fakes.START) == 20


def test_the_next_season_is_not_the_next_bus(monkeypatch: pytest.MonkeyPatch) -> None:
    days = [_stop_time(60 * 24 * day + 60, "12", "Bergdorf") for day in (0, 5, 6, 150)]
    assert len(_departures(monkeypatch, *days)) == 2


def test_an_answer_that_trickles_is_given_up(monkeypatch: pytest.MonkeyPatch) -> None:
    class Slow(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            assert self.headers["User-Agent"] == "family-dashboard/1.0 (+https://jana.example)"
            self.send_response(200)
            self.end_headers()
            for _ in range(100):
                self.wfile.write(b" ")
                time.sleep(0.02)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    started = time.monotonic()
    with pytest.raises(OSError, match="takes too long"):
        fetch.get_json(f"http://127.0.0.1:{server.server_address[1]}/", {}, 0.1)
    assert time.monotonic() - started < 1
    server.shutdown()


def test_development_names_no_contact() -> None:
    local = config.settings.model_copy(update={"public_url": "http://127.0.0.1:8642"})
    assert local.user_agent == "family-dashboard/1.0"
