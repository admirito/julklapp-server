"""The phone pages: setup, live status, messages, and the giver's page."""

import base64
import collections.abc
import datetime
import html
import logging
import os
import pathlib
import re
import time
import unittest.mock
import urllib.parse

import pytest

from jana import config, models, store
from jana.drawing import weather_page
from jana.web import http
from tests import fakes, kindle

type Record = collections.abc.Callable[[], models.Device]


def _status(phone: fakes.Phone) -> str:
    match = re.search(r'"state":"(\w+)"', phone.get("/setup/status"))
    assert match
    return match[1]


# --- setup -----------------------------------------------------------------------------------


def test_one_question_sets_everything_up(
    reader: kindle.Kindle, phone: fakes.Phone, device: Record
) -> None:
    page = phone.scan(reader.poll()["setup_url"])
    assert "Wo steht dein Kindle?" in page
    assert "Das habe ich nicht gefunden" in phone.post("/setup/place", q="Atlantis")
    assert "Rathausplatz 2, 79098 Freiburg" in phone.post("/setup/place", q="Rathausplatz")
    page = phone.post("/setup/place", address=fakes.ADDRESS.model_dump_json())
    assert "Gespeichert. Dein Kindle holt es" in page
    record = device()
    assert record.place
    assert (record.mode, record.main, record.place.name) == ("online", "transit", None)


def test_a_hiccup_at_the_party_costs_nothing_for_good(
    reader: kindle.Kindle, phone: fakes.Phone, world: fakes.World
) -> None:
    phone.scan(reader.poll()["setup_url"])
    phone.post("/setup/place", q="Rathausplatz")
    world.transit_down = True
    page = phone.post("/setup/place", address=fakes.ADDRESS.model_dump_json())
    assert "Ich suche noch Haltestellen" in page
    assert [page["kind"] for page in reader.poll()["pages"]] == ["weather"]
    assert "antwortet gerade nicht" in phone.get("/setup/stops")
    world.transit_down = False
    assert [page["kind"] for page in reader.poll()["pages"]] == ["transit", "weather"]
    assert "Bertoldsbrunnen" in phone.get("/setup")


def test_where_nothing_leaves_the_phone_says_why(
    reader: kindle.Kindle, set_up: fakes.Phone, world: fakes.World
) -> None:
    world.leaving = []
    page = set_up.get("/setup")
    assert "In deiner Nähe fährt nichts ab" in page
    assert "Andere Adresse oder Haltestelle eintragen" in page
    assert [page["kind"] for page in reader.poll()["pages"]] == ["weather"]


def test_the_kindle_says_why_there_are_no_departures(
    reader: kindle.Kindle,
    set_up: fakes.Phone,
    world: fakes.World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    draw = unittest.mock.Mock(wraps=weather_page.draw)
    monkeypatch.setattr(weather_page, "draw", draw)
    reader.poll()
    world.leaving = []
    reader.poll()
    world.transit_down = True
    reader.poll()
    world.transit_down = False
    reader.extra = {"main": "weather"}  # its owner wants it so
    reader.poll()
    set_up.post("/setup/stops", listed="Bertoldsbrunnen\t4")  # no stop is ticked
    reader.extra = {"main": "transit"}
    reader.poll()
    assert [call.args[4] for call in draw.call_args_list] == [
        "",
        "In deiner Nähe fährt nichts ab. Darum siehst du hier das Wetter.",
        "Die Abfahrten kommen gerade nicht an. Ich versuche es weiter.",
        "",
        "",
    ]


def test_the_typed_address_is_in_no_link(
    reader: kindle.Kindle, phone: fakes.Phone, caplog: pytest.LogCaptureFixture
) -> None:
    phone.scan(reader.poll()["setup_url"])
    assert 'method="get"' not in phone.get("/setup/place")
    assert "Rathausplatz 2" in phone.post("/setup/place", q="Rathausplatz 2")
    assert "Rathausplatz 2" in phone.get("/setup/place/found")  # also after "back" or "reload"
    stranger = fakes.Phone()
    stranger.headers["user-agent"] = "Reader/1.0\r\n INFO a false line\x1b[2J"
    with caplog.at_level(logging.INFO):
        assert "Rathausplatz" not in stranger.get("/setup/place/found")
    assert stranger.status == 403
    assert "no login: Reader/1.0 INFO a false line [2J\n" in caplog.text


def test_a_town_is_enough_while_the_address_search_is_down(
    reader: kindle.Kindle, phone: fakes.Phone, world: fakes.World
) -> None:
    phone.scan(reader.poll()["setup_url"])
    world.transit_down = True
    page = phone.post("/setup/place", q="Rathausplatz 2 Freiburg")
    assert "Ein Teil der Adresssuche antwortet gerade nicht" in page
    assert ">Freiburg</button>" in page
    world.weather_down = True
    assert "antwortet gerade nicht" in phone.post("/setup/place", q="Freiburg")


def test_a_busy_place_asks_for_a_choice(set_up: fakes.Phone, world: fakes.World) -> None:
    hint = "Bei dir fährt mehr ab, als auf den Kindle passt"
    assert hint not in set_up.get("/setup")
    soon = fakes.START + datetime.timedelta(minutes=20)
    world.leaving = [fakes.departure(soon, str(line)) for line in range(30)]
    assert hint in set_up.get("/setup")
    lines = [f"Bertoldsbrunnen\t{line}" for line in range(30)]
    page = set_up.post("/setup/stops", stop="Bertoldsbrunnen", listed=lines, line=lines)
    assert hint not in page  # the owner has decided


def test_a_photo_of_the_code_is_no_lasting_key(reader: kindle.Kindle, phone: fakes.Phone) -> None:
    first = reader.poll()["setup_url"]
    phone.scan(first)
    phone.post("/setup/place", address=fakes.ADDRESS.model_dump_json())
    # The Kindle still shows the old code, so it must still work.
    assert "Dein Kindle" in fakes.Phone().scan(first)
    second = reader.poll()["setup_url"]
    assert second != first
    thief = fakes.Phone()
    assert "Dieser Code gilt nicht" in thief.scan(first)
    thief.get("/setup")
    assert thief.status == 403
    phone.post("/setup/name", name="Omas Haus")
    assert phone.status == 200


def test_the_code_can_be_typed(reader: kindle.Kindle, phone: fakes.Phone) -> None:
    code = reader.poll()["setup_url"].rpartition("/")[2]
    assert "Wo steht dein Kindle?" in phone.post("/", code=f" {code[:4].lower()}-{code[4:]} ")


def test_every_setting_reaches_the_kindle(
    reader: kindle.Kindle, set_up: fakes.Phone, device: Record
) -> None:
    set_up.post("/setup/name", name="  Bei\x00 Lisa  ")
    place = device().place
    assert place
    assert (place.name, place.chosen_stops) == ("Bei Lisa", None)
    assert 'name="listed" value="Bertoldsbrunnen\t4"' in set_up.get("/setup/stops")
    line = "Bertoldsbrunnen\t4"
    set_up.post("/setup/stops", stop="Bertoldsbrunnen", listed=line, line=line)
    place = device().place
    assert place
    assert place.chosen_stops
    assert place.chosen_stops[0].name == "Bertoldsbrunnen"
    set_up.post("/setup/name", name="Zuhause")
    place = device().place
    assert place
    assert place.name is None  # the usual name follows the language
    set_up.post("/setup/stops")
    assert [page["kind"] for page in reader.poll()["pages"]] == ["weather"]
    assert "Wieder den Kindle wählen lassen" in set_up.get("/setup/stops?far=1")
    set_up.post("/setup/stops", reset="yes")
    assert len(reader.poll()["pages"]) == 2


def test_nonsense_in_a_form_changes_nothing(set_up: fakes.Phone, device: Record) -> None:
    before = device()
    set_up.post("/setup/place", address='{"lat": "here"}')
    for odd in ({"tz": "Mars/Olympus"}, {"tz": "../../etc"}, {"lat": 200}):
        address = fakes.ADDRESS.model_copy(update=odd).model_dump_json()
        set_up.post("/setup/place", address=address)
    assert device() == before


def test_another_website_cannot_send_forms(
    reader: kindle.Kindle, giver: fakes.Phone, device: Record
) -> None:
    login = http.respond(http.Request(method="GET", path=f"/s/{device().setup_code}"))
    for rule in ("HttpOnly", "SameSite=Lax", "Secure"):
        assert rule in login.headers["Set-Cookie"]
    giver.headers["origin"] = "https://evil.example"
    giver.post(f"/admin/{device().id}/mode", mode="ended")
    assert giver.status == 403
    assert reader.poll()["mode"] == "setup"


# --- the live status -------------------------------------------------------------------------


def test_done_means_that_the_kindle_has_the_pictures(
    reader: kindle.Kindle, set_up: fakes.Phone
) -> None:
    assert _status(set_up) == "done"
    set_up.post("/setup/name", name="Omas Haus")
    assert _status(set_up) == "waiting"
    reader.pictures.clear()
    answer = reader.poll(download=False)
    assert answer["next_poll_s"] == 10  # somebody is looking
    assert _status(set_up) == "waiting"
    reader.download(answer)
    assert _status(set_up) == "done"


def test_on_battery_the_phone_knows_whether_the_kindle_is_awake(
    reader: kindle.Kindle, set_up: fakes.Phone, clock: fakes.Clock
) -> None:
    # The owner opened "Set up" on the Kindle, so it is awake and asks every ten seconds.
    clock.later(hours=1)
    reader.extra = {"showing": "setup"}
    assert reader.poll(battery=True)["next_poll_s"] == 10
    set_up.post("/setup/name", name="Omas Haus")
    assert _status(set_up) == "waiting"
    reader.poll(battery=True)
    assert _status(set_up) == "done"

    # Later it sleeps, and only a press brings the change at once.
    set_up.post("/setup/name", name="Zuhause")
    clock.later(minutes=2)
    page = set_up.get("/setup")
    assert "Drück jetzt kurz den Einschaltknopf" in page
    assert "gegen 16:00 Uhr" in page
    reader.poll(battery=True)
    assert _status(set_up) == "done"


def test_a_kindle_that_fell_asleep_at_the_party(
    reader: kindle.Kindle, phone: fakes.Phone, clock: fakes.Clock
) -> None:
    phone.scan(reader.poll(battery=True)["setup_url"])
    clock.later(minutes=15)
    page = phone.post("/setup/place", address=fakes.ADDRESS.model_dump_json())
    assert "Drück jetzt kurz den Einschaltknopf" in page


def test_the_kindle_says_how_often_it_wakes(
    reader: kindle.Kindle, set_up: fakes.Phone, giver: fakes.Phone, clock: fakes.Clock
) -> None:
    clock.later(hours=1)  # 15:30, and no phone page is open
    for interval, seen, told in (
        (3600, "gegen 16:30 Uhr", "every 60 minutes"),
        (0, "Wenn nichts passiert, drück noch einmal.", "only with the power button"),
        (None, "Wenn nichts passiert, drück noch einmal.", "unknown"),
    ):
        reader.extra = {"battery_interval_s": interval}
        reader.poll(battery=True)
        set_up.post("/setup/name", name="Omas Haus")
        clock.later(minutes=1)
        page = set_up.get("/setup")
        assert seen in page
        assert ("Von selbst" in page) == bool(interval)
        assert told in giver.get("/admin")
        clock.later(minutes=-1)
        set_up.post("/setup/name", name="Zuhause")


def test_a_kindle_that_waits_for_its_setup_asks_once_a_minute(
    reader: kindle.Kindle, phone: fakes.Phone, clock: fakes.Clock
) -> None:
    reader.poll()
    clock.later(minutes=1)
    phone.scan(reader.poll()["setup_url"])
    phone.post("/setup/place", address=fakes.ADDRESS.model_dump_json())
    assert "in etwa 60 Sekunden" in phone.get("/setup")
    clock.later(seconds=58)
    assert _status(phone) == "waiting"
    assert reader.poll()["next_poll_s"] == 10
    assert _status(phone) == "done"


def test_silence_on_battery(reader: kindle.Kindle, set_up: fakes.Phone, clock: fakes.Clock) -> None:
    clock.later(hours=1)
    reader.poll(battery=True)
    clock.later(minutes=29)
    assert _status(set_up) == "done"
    clock.later(minutes=30)
    assert _status(set_up) == "silent"
    reader.extra = {"battery_interval_s": 0}
    reader.poll(battery=True)
    clock.later(days=3)
    assert _status(set_up) == "done"  # only the button wakes it, so silence is normal


def test_a_silent_kindle_is_called_silent(
    reader: kindle.Kindle, set_up: fakes.Phone, clock: fakes.Clock
) -> None:
    clock.later(minutes=10)
    assert _status(set_up) == "silent"
    assert "Zuletzt um 14:30 Uhr" in set_up.get("/setup")
    clock.later(days=1)
    assert "gestern um 14:30 Uhr" in set_up.get("/setup")


# --- messages --------------------------------------------------------------------------------


def _link(reader: kindle.Kindle) -> str:
    link: str = reader.poll()["message_url"]
    return link


def test_a_message_waits_for_its_day_and_is_never_lost(
    reader: kindle.Kindle,
    set_up: fakes.Phone,
    phone: fakes.Phone,
    clock: fakes.Clock,
    today: datetime.date,
) -> None:
    day = today + datetime.timedelta(days=2)
    page = phone.post(_link(reader), name="Oma", text="Alles\nGute! <3", day=day.isoformat())
    assert "Danke, Oma!" in page
    assert "am 17. Dezember" in page
    reader.poll()
    assert [message["name"] for message in reader.stored["list"]] == ["Jana"]
    clock.later(days=9)  # the Kindle was off on the day itself
    reader.poll()
    message = reader.stored["list"][0]
    assert (message["text"], message["day"]) == ("Alles Gute! <3", day.isoformat())
    assert store.messages()[0].delivered is None
    assert "list" not in reader.poll()["messages"]
    assert store.messages()[0].delivered == clock.now


def test_a_deleted_message_leaves_the_kindle(
    reader: kindle.Kindle, set_up: fakes.Phone, phone: fakes.Phone, giver: fakes.Phone
) -> None:
    link = _link(reader)
    phone.post(link, name="Tom", text="Ups")
    phone.post(link, name="Tom", text="Ups")  # sent twice, kept once
    reader.poll()
    assert [message["name"] for message in reader.stored["list"]].count("Tom") == 1
    giver.post(f"/admin/message/{reader.stored['list'][0]['id']}/delete")
    reader.poll()
    assert [message["name"] for message in reader.stored["list"]] == ["Jana"]


def test_a_page_left_open_over_midnight_still_sends(
    reader: kindle.Kindle, set_up: fakes.Phone, phone: fakes.Phone, today: datetime.date
) -> None:
    yesterday = (today - datetime.timedelta(days=1)).isoformat()
    assert "Danke, Oma!" in phone.post(_link(reader), name="Oma", text="Gute Nacht", day=yesterday)
    assert store.messages()[0].day == today


def test_only_the_sender_sees_a_sent_message(
    reader: kindle.Kindle, set_up: fakes.Phone, phone: fakes.Phone
) -> None:
    link = _link(reader)
    assert "Geheim" in phone.post(link, name="Tom", text="Geheim")
    for guess in ("m-1", "1", ""):
        assert "Geheim" not in phone.get(f"{link}?sent={guess}")


def test_what_the_message_form_refuses(
    reader: kindle.Kindle, set_up: fakes.Phone, phone: fakes.Phone, today: datetime.date
) -> None:
    link = _link(reader)
    assert "Schreib bitte deinen Namen" in phone.post(link, name=" ", text="Hallo")
    assert "Schreib bitte eine Nachricht" in phone.post(link, name="Tom", text="\x07")
    late = (today + datetime.timedelta(days=91)).isoformat()
    page = phone.post(link, name="Tom", text="Hallo du", day=late)
    assert "Wähle bitte einen Tag" in page
    assert "Hallo du" in page  # nothing typed is lost
    assert store.messages() == []
    for number in range(40):
        phone.post(link, name="n" * 99, text=f"{number} " + "x" * 400)
    assert "sehr viele Nachrichten" in phone.post(link, name="Tom", text="noch eine")
    longest = store.messages()[0]
    assert (len(longest.name), len(longest.text)) == (40, 200)
    phone.get(link[:-3] + "xyz")
    assert phone.status == 404


# --- the giver -------------------------------------------------------------------------------


def test_the_givers_page_needs_the_password(reader: kindle.Kindle, phone: fakes.Phone) -> None:
    phone.get("/admin")
    assert phone.status == 401
    phone.post(f"/admin/{reader.stored['device']}/mode", mode="ended")
    assert phone.status == 401
    assert reader.poll()["mode"] == "setup"


def test_pause_and_resume(reader: kindle.Kindle, set_up: fakes.Phone, giver: fakes.Phone) -> None:
    address = f"/admin/{reader.stored['device']}/mode"
    assert "paused by you" in giver.post(address, mode="offline")
    assert reader.poll()["mode"] == "offline"
    assert "machen gerade eine Pause" in set_up.get("/setup")
    giver.post(address, mode="online")
    assert reader.poll()["mode"] == "online"


def test_starting_over_forgets_everything_personal(
    reader: kindle.Kindle, set_up: fakes.Phone, giver: fakes.Phone, phone: fakes.Phone
) -> None:
    link = _link(reader)
    phone.post(link, name="Test", text="Probe")
    old = next(iter(reader.pictures))
    giver.post(f"/admin/{reader.stored['device']}/start-over")
    giver.get(f"/admin/picture/{reader.stored['device']}/{old}")
    assert giver.status == 404
    answer = reader.poll()
    assert (answer["mode"], reader.stored["list"]) == ("setup", [])
    assert "place" not in answer
    assert answer["message_url"] != link
    set_up.get("/setup")
    assert set_up.status == 403
    assert "Not set up yet" in giver.get("/admin")


def test_new_links_after_a_leak(
    reader: kindle.Kindle, set_up: fakes.Phone, giver: fakes.Phone
) -> None:
    link = _link(reader)
    for number in range(5):
        fakes.Phone().post(link, name="Spam", text=str(number))
    giver.post(f"/admin/{reader.stored['device']}/delete-recent")
    assert store.messages() == []
    giver.post(f"/admin/{reader.stored['device']}/new-links")
    assert _link(reader) != link
    set_up.get("/setup")
    assert set_up.status == 403


# --- always ----------------------------------------------------------------------------------


@pytest.mark.parametrize("lang", models.LANGS)
def test_every_page_works_in_both_languages(
    reader: kindle.Kindle, set_up: fakes.Phone, giver: fakes.Phone, lang: str
) -> None:
    """The owner's pages follow the language of the Kindle."""
    store.back_up(datetime.date.today())
    reader.extra = {"lang": lang}
    answer = reader.poll()
    assert answer["lang"] == lang
    assert answer["pages"][0]["name"] == ("Abfahrten" if lang == "de" else "Departures")
    assert ("Dein Kindle" if lang == "de" else "Your Kindle") in set_up.get("/setup")
    link = _link(reader)
    pages = ["", "/place", "/stops", "/name", "/messages", "/messages.png"]
    addresses = [f"/setup{page}" for page in pages] + ["/", "/help", "/health", link]
    for address in addresses:
        set_up.get(f"{address}?lang={lang}")
        assert set_up.status == 200, address
    giver.get("/admin")
    assert giver.status == 200
    giver.post(f"/admin/{reader.stored['device']}/mode", mode="ended")
    for address in ("/setup", link):
        assert ("zu Ende" if lang == "de" else "is over") in set_up.get(f"{address}?lang={lang}")


def test_the_phone_says_who_sees_the_address(
    reader: kindle.Kindle, phone: fakes.Phone, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = phone.scan(reader.poll()["setup_url"])
    assert "kann deine Adresse sehen" in page
    assert "Transitous" in page
    assert "swisstopo" in page
    assert "©swisstopo" in phone.get("/help")
    assert "Quellcode" not in phone.get("/help")
    published = config.settings.model_copy(update={"source_url": "https://code.example/jana"})
    monkeypatch.setattr(config, "settings", published)
    assert 'href="https://code.example/jana"' in phone.get("/help")


def test_no_page_gives_the_contact_to_programs_that_collect_addresses(
    reader: kindle.Kindle, set_up: fakes.Phone, monkeypatch: pytest.MonkeyPatch
) -> None:
    contact = "karl+gift@post.example"
    named = config.settings.model_copy(update={"contact": contact})
    monkeypatch.setattr(config, "settings", named)
    visitor = {"cookie": set_up.headers["cookie"]}
    owner = ["", "/place", "/stops", "/name", "/messages", "/messages.png", "/status"]
    static = ["/static/page.js", "/static/style.css"]
    paths = [
        "/",
        "/help",
        "/help/address.png",
        "/health",
        "/nothing",
        "/admin",
        "/s/WRONG",
        *static,
    ]
    link = urllib.parse.urlsplit(_link(reader)).path
    for path in [*paths, link, *(f"/setup{page}" for page in owner)]:
        for lang in models.LANGS:
            answer = http.respond(
                http.Request(method="GET", path=path, query={"lang": lang}, headers=visitor)
            )
            sent = html.unescape(urllib.parse.unquote(f"{answer.headers}{answer.body!r}"))
            plain = base64.b64encode(contact.encode()).decode()
            for part in ("karl+gift", "post.example", "mailto:karl", plain[:12]):
                assert part not in sent, path
    page = set_up.get("/help")
    [mirrored] = re.findall(r'data-address="([^"]+)"', page)
    assert base64.b64decode(mirrored).decode()[::-1] == contact  # as page.js reads it
    assert 'src="/help/address.png"' in page


def test_the_log_holds_no_secrets_and_no_address(caplog: pytest.LogCaptureFixture) -> None:
    handler = http.Handler.__new__(http.Handler)
    handler.command = "GET"
    with caplog.at_level(logging.INFO):
        for path in (
            "/s/K7QP3MXD",
            "/m/abcdefghijklmnopqrstuv?sent=1",
            "/setup/place/found?q=Rathausplatz",
        ):
            handler.path = path
            handler.log_request(200)
    assert "/setup/place" in caplog.text
    for secret in ("K7QP3MXD", "abcdefgh", "sent", "Rathaus"):
        assert secret not in caplog.text


def test_a_monitor_learns_about_a_silent_kindle(
    reader: kindle.Kindle, phone: fakes.Phone, clock: fakes.Clock
) -> None:
    reader.poll()
    assert '"silent_kindles": 0' in phone.get("/health")
    clock.later(days=3)
    assert '"silent_kindles": 1' in phone.get("/health")


def test_a_kindle_that_repeats_itself_is_called_stuck(
    reader: kindle.Kindle, phone: fakes.Phone, giver: fakes.Phone, clock: fakes.Clock
) -> None:
    store.back_up(datetime.date.today())
    sent: list[tuple[str, str, dict[str, str], bytes]] = []
    send = reader.send

    def remember(method: str, path: str, headers: dict[str, str], body: bytes) -> bytes:
        sent.append((method, path, headers, body))
        return send(method, path, headers, body)

    def stuck() -> bool:
        return '"stuck_kindles": 1' in phone.get("/health")

    reader.send = remember
    reader.extra = {"clock": clock.now}
    reader.poll(download=False)
    assert not stuck()
    # It cannot write a new question, so the file with the old one goes out again.
    for times in (2, 3):
        clock.later(minutes=1)
        send(*sent[0])
        assert f"the same question has come {times} times" in giver.get("/admin")
        assert stuck()
        assert phone.status == 200  # the server itself is well
    reader.extra = {"clock": clock.now}
    reader.poll()
    assert "It is stuck" not in giver.get("/admin")
    assert not stuck()


def test_an_old_question_is_suspicious(
    reader: kindle.Kindle, phone: fakes.Phone, giver: fakes.Phone, clock: fakes.Clock
) -> None:
    """The server may have been restarted or updated, and sees a stuck Kindle for the first time."""
    reader.extra = {"clock": clock.now - 7200}
    reader.poll()
    assert "Its last question was 2 hours old when it came" in giver.get("/admin")
    assert '"stuck_kindles": 1' in phone.get("/health")
    reader.extra = {"clock": clock.now + 7200}
    reader.poll()
    assert "Its clock is 2 hours ahead" in giver.get("/admin")
    assert '"stuck_kindles": 0' in phone.get("/health")


def test_a_monitor_learns_about_a_failing_copy(phone: fakes.Phone) -> None:
    assert '"broken": ["data"]' in phone.get("/health")
    assert phone.status == 503
    store.back_up(datetime.date.today())
    assert '"ok": true' in phone.get("/health")
    assert phone.status == 200
    [copy] = (config.settings.var / "backups").iterdir()
    os.utime(copy, (0, time.time() - 3 * 3600))
    assert '"broken": ["data"]' in phone.get("/health")


@pytest.mark.parametrize("key", ["", "not a key"])
def test_a_broken_key_is_not_healthy(
    phone: fakes.Phone, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    (tmp_path / "server-key.pem").write_text(key)
    monkeypatch.setattr(config, "settings", config.settings.model_copy(update={"keys": tmp_path}))
    assert '"key"' in phone.get("/health")
    assert phone.status == 503


def test_an_empty_password_lets_nobody_in(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, giver: fakes.Phone
) -> None:
    giver.headers["authorization"] = "Basic \xfc"
    giver.get("/admin")
    assert giver.status == 401
    monkeypatch.setattr(config, "settings", config.settings.model_copy(update={"keys": tmp_path}))
    for password in ("", " \n"):
        (tmp_path / "admin-password").write_text(password)
        visitor = fakes.Phone(password="x")
        visitor.headers["authorization"] = "Basic YWRtaW46"  # "admin:"
        visitor.get("/admin")
        assert visitor.status == 401
