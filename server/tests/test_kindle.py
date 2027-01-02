"""The Kindle's side: registration, signed answers, pages, updates, and the end."""

import base64
import datetime
import hashlib
import io
import json
import os
import pathlib
import secrets
import shutil
import subprocess
import sys

from cryptography import exceptions
import PIL.Image
import pytest

from jana import __main__ as command_line, config, protocol, releases, signing, store
from jana.web import http
from tests import conftest, fakes, kindle

# --- trust -----------------------------------------------------------------------------------


def test_a_changed_answer_fails_the_check(keys: pathlib.Path) -> None:
    answer = protocol.TimeAnswer(device="d-0123456789ab", nonce="0" * 32, time=1)
    envelope = signing.envelope(answer)
    assert kindle.verify(envelope, keys / "server-pub.pem")["type"] == "time"
    parts = json.loads(envelope)
    payload = base64.b64decode(parts["payload"]).replace(b'"time":1', b'"time":2')
    parts["payload"] = base64.b64encode(payload).decode()
    with pytest.raises(subprocess.CalledProcessError):
        kindle.verify(json.dumps(parts).encode(), keys / "server-pub.pem")


def test_the_time_is_signed_for_anyone(clock: fakes.Clock, keys: pathlib.Path) -> None:
    query = {"d": "d-0123456789ab", "n": "a" * 32}
    response = http.respond(http.Request(method="GET", path="/v1/time", query=query))
    answer = kindle.verify(response.body, keys / "server-pub.pem")
    assert (answer["nonce"], answer["time"]) == ("a" * 32, clock.now)
    odd = http.Request(method="GET", path="/v1/time", query={"d": "x", "n": "y"})
    assert http.respond(odd).status == 400


def test_only_the_installer_lets_a_kindle_in(reader: kindle.Kindle, keys: pathlib.Path) -> None:
    stranger = kindle.Kindle(reader.send, keys / "server-pub.pem")
    with pytest.raises(fakes.HttpError) as refused:
        stranger.poll()
    assert refused.value.status == 401
    with pytest.raises(fakes.HttpError) as refused:
        stranger.register("wrong")
    assert refused.value.status == 401
    reader.stored["token"] = secrets.token_hex(16)
    with pytest.raises(fakes.HttpError):
        reader.poll()


def test_a_second_install_keeps_the_settings(reader: kindle.Kindle, set_up: fakes.Phone) -> None:
    reader.register(conftest.PASSWORD)
    assert reader.poll()["mode"] == "online"


def test_an_empty_table_of_lua_is_an_empty_list(
    reader: kindle.Kindle, caplog: pytest.LogCaptureFixture
) -> None:
    reader.extra = {"read": {}, "have": {"pages": {}, "messages": "a1"}}
    reader.poll()
    assert "odd fields" not in caplog.text
    request = protocol.PollRequest.parse(
        b'{"v": 1, "device": "d-0123456789ab", "nonce": "%s", "read": {}, '
        b'"have": {"pages": {}, "messages": "a1"}}' % (b"0" * 32)
    )
    assert (request.read, request.have.pages, request.have.messages) == ([], [], "a1")


def test_odd_details_never_fail_a_poll(reader: kindle.Kindle, giver: fakes.Phone) -> None:
    reader.extra = {
        "app": "x" * 5000,
        "power": {"source": "solar", "battery": []},
        "state": [1, 2],
        "koreader": "k" * 5000,
        "lang": "fa",
        "read": "nothing",
        "have": None,
    }
    assert reader.poll()["mode"] == "setup"
    assert reader.stored["device"] in giver.get("/admin")
    for body in (b"", b"[]", b'{"v": 2}', b'{"v": 1, "device": "d-1", "nonce": "x"}'):
        with pytest.raises(protocol.Refused) as refused:
            protocol.PollRequest.parse(body)
        assert refused.value.status == 400


# --- pages -----------------------------------------------------------------------------------


def _white(png: bytes, top: int) -> bool:
    with PIL.Image.open(io.BytesIO(png)) as image:
        assert (image.mode, image.size) == ("L", (1264, 1680))
        assert len(image.getcolors() or []) <= 16
        return bool(image.crop((0, top, 1264, 1680)).getextrema() == (255, 255))


def test_the_starter_page_waits_for_the_phone(reader: kindle.Kindle) -> None:
    answer = reader.poll(battery=True)
    assert (answer["mode"], answer["next_poll_s"]) == ("setup", 10)
    assert [page["kind"] for page in answer["pages"]] == ["starter"]
    assert _white(reader.pictures[answer["pages"][0]["sha256"]], 1620)


def test_on_mains_each_page_brings_its_battery_layout(
    reader: kindle.Kindle, set_up: fakes.Phone
) -> None:
    answer = reader.poll()
    assert [page["kind"] for page in answer["pages"]] == ["transit", "weather"]
    assert [page["name"] for page in answer["pages"]] == ["Abfahrten", "Wetter"]
    transit, weather = answer["pages"]
    assert transit["battery"]["sha256"] != transit["sha256"]
    assert transit["battery"]["stale_after_s"] > transit["stale_after_s"]
    assert weather["battery"]["sha256"] == weather["sha256"]
    asleep = reader.poll(battery=True)
    assert [page["sha256"] for page in asleep["pages"]] == [
        page["battery"]["sha256"] for page in answer["pages"]
    ]
    assert not any("battery" in page for page in asleep["pages"])


def test_room_for_the_message_box_until_everything_is_read(
    reader: kindle.Kindle, set_up: fakes.Phone
) -> None:
    page = reader.poll()["pages"][0]
    assert page["room"] == 300
    assert _white(reader.pictures[page["sha256"]], 1620 - 300)
    reader.stored["read"] = [message["id"] for message in reader.stored["list"]]
    page = reader.poll()["pages"][0]
    assert page["room"] == 0
    assert not _white(reader.pictures[page["sha256"]], 1620 - 300)
    reader.extra = {"box": True}  # the Kindle has written a message itself
    page = reader.poll()["pages"][0]
    assert (page["room"], page["battery"]["room"]) == (300, 300)
    assert _white(reader.pictures[page["sha256"]], 1620 - 300)


def test_one_source_down_costs_one_page_and_both_cost_the_mode(
    reader: kindle.Kindle, set_up: fakes.Phone, world: fakes.World
) -> None:
    world.weather_down = True
    answer = reader.poll()
    assert (answer["mode"], len(answer["pages"])) == ("online", 1)
    world.transit_down = True
    answer = reader.poll()
    assert (answer["mode"], answer["pages"]) == ("offline", [])
    world.weather_down = world.transit_down = False
    assert len(reader.poll()["pages"]) == 2


def test_old_data_is_never_shown_as_minutes(
    reader: kindle.Kindle, set_up: fakes.Phone, world: fakes.World
) -> None:
    fresh = reader.poll()["pages"][0]
    world.age_s = 3600
    old = reader.poll()["pages"][0]
    assert fresh["stale_after_s"] == 90
    assert old["stale_after_s"] == 2 * 3600


def test_the_kindle_says_which_page_comes_first(
    reader: kindle.Kindle, set_up: fakes.Phone, clock: fakes.Clock, giver: fakes.Phone
) -> None:
    for main, kinds, every_minute in (
        (None, ["transit", "weather"], True),  # nobody has chosen
        ("weather", ["weather", "transit"], False),
        (None, ["weather", "transit"], False),  # an older app has no such choice
        ("today", ["transit", "weather"], False),
        ("transit", ["transit", "weather"], True),
    ):
        clock.later(hours=1)  # no phone page is open, and nobody has touched it
        reader.extra = {"main": main}
        answer = reader.poll()
        assert [page["kind"] for page in answer["pages"]] == kinds
        assert (answer["next_poll_s"] < 60) == every_minute
        assert every_minute or answer["next_poll_s"] == 300
    assert '"transit" first' in giver.get("/admin")


def test_a_new_owner_does_not_get_the_main_page_of_the_old_one(
    reader: kindle.Kindle, set_up: fakes.Phone, giver: fakes.Phone, phone: fakes.Phone
) -> None:
    reader.extra = {"main": "weather"}
    reader.poll()
    giver.post(f"/admin/{reader.stored['device']}/start-over")
    setup_url = reader.poll()["setup_url"]  # it hears of it only with this answer
    reader.extra = {}
    phone.scan(setup_url)
    phone.post("/setup/place", address=fakes.ADDRESS.model_dump_json())
    assert [page["kind"] for page in reader.poll()["pages"]] == ["transit", "weather"]


def test_the_kindle_learns_where_it_stands(
    reader: kindle.Kindle, phone: fakes.Phone, giver: fakes.Phone
) -> None:
    first = reader.poll()
    assert "place" not in first
    phone.scan(first["setup_url"])
    phone.post("/setup/place", address=fakes.ADDRESS.model_dump_json())
    here = {"name": "Freiburg", "lat": 48.0, "lon": 7.85, "region": "DE-BW"}
    assert reader.poll()["place"] == here
    assert reader.poll()["place"] == here
    giver.post(f"/admin/{reader.stored['device']}/mode", mode="ended")
    assert reader.poll()["place"] == here  # it makes its own pages after the end
    abroad = fakes.ADDRESS.model_copy(update={"city": "Wien", "region": None})
    giver.post(f"/admin/{reader.stored['device']}/mode", mode="online")
    phone.post("/setup/place", address=abroad.model_dump_json())
    assert reader.poll()["place"] == {"name": "Wien", "lat": 48.0, "lon": 7.85}


# --- updates ---------------------------------------------------------------------------------


def _publish(
    folder: pathlib.Path,
    kind: releases.Kind,
    version: int,
    content: bytes,
    only: str | None = None,
) -> releases.Release:
    description_file = folder / f"{kind}-{version}.json"
    signed = description_file.with_suffix(releases.SIGNED[kind])
    signed.write_bytes(content)
    key = str(config.settings.keys / "master-key.pem")
    sign = ["openssl", "dgst", "-sha256", "-sign", key, str(signed)]
    signature = subprocess.run(sign, check=True, capture_output=True).stdout
    description = {
        "kind": kind,
        "version": version,
        "sha256": hashlib.sha256(content).hexdigest(),
        "bytes": len(content),
        "sig": base64.b64encode(signature).decode(),
    }
    description_file.write_text(json.dumps(description))
    return releases.publish(description_file, only)


def _publish_cards(folder: pathlib.Path, version: int, *pictures: bytes) -> None:
    (folder / "cards").mkdir(exist_ok=True)
    names = [f"{hashlib.sha256(picture).hexdigest()}.png" for picture in pictures]
    for name, picture in zip(names, pictures, strict=True):
        (folder / "cards" / name).write_bytes(picture)
    cards = [{"id": name[:4], "file": name} for name in names]
    index = {"version": version, "cards": cards, "special": {}}
    _publish(folder, "cards", version, json.dumps(index).encode())


def test_only_newer_releases_are_offered(
    reader: kindle.Kindle, tmp_path: pathlib.Path, giver: fakes.Phone
) -> None:
    assert reader.poll()["updates"] == {}
    _publish_cards(tmp_path, 1, b"old")
    _publish(tmp_path, "app", 2, b"two")
    _publish(tmp_path, "app", 3, b"three")
    offered = reader.poll()["updates"]
    assert {kind: offer["version"] for kind, offer in offered.items()} == {"app": 3}
    path = f"/v1/file/{offered['app']['sha256']}"
    auth = {"Authorization": f"Bearer {reader.stored['token']}"}
    assert reader.send("GET", path, auth, b"") == b"three"
    with pytest.raises(fakes.HttpError):
        reader.send("GET", path, {}, b"")
    reader.extra = {"refused_app": 3}
    assert reader.poll()["updates"]["app"]["version"] == 2
    assert "App version 3 did not start; it went back." in giver.get("/admin")
    reader.extra = {"refused_app": 3, "app": 4}
    reader.poll()
    assert "did not start" not in giver.get("/admin")
    reader.extra = {"app": 3}
    assert reader.poll()["updates"] == {}


def test_the_kindle_loads_only_the_cards_it_lacks(
    reader: kindle.Kindle, tmp_path: pathlib.Path
) -> None:
    def load(sha256: str) -> bytes:
        auth = {"Authorization": f"Bearer {reader.stored['token']}"}
        return reader.send("GET", f"/v1/file/{sha256}", auth, b"")

    _publish_cards(tmp_path, 2, b"one", b"two")
    _publish_cards(tmp_path, 3, b"two", b"three")
    offer = reader.poll()["updates"]["cards"]
    assert offer["version"] == 3
    index = json.loads(load(offer["sha256"]))
    assert index["version"] == 3
    names = [card["file"].removesuffix(".png") for card in index["cards"]]
    assert [load(name) for name in names] == [b"two", b"three"]
    reader.extra = {"pack": 3}
    assert reader.poll()["updates"] == {}


def test_an_unusable_release_never_costs_an_answer(
    reader: kindle.Kindle, tmp_path: pathlib.Path
) -> None:
    _publish(tmp_path, "app", 2, b"two")
    _publish(tmp_path, "app", 3, b"three")
    _publish(tmp_path, "app", 4, b"four")
    folder = config.settings.var / "releases"
    (folder / "app-4.json").chmod(0)
    (folder / hashlib.sha256(b"three").hexdigest()).chmod(0)
    (folder / "app-5.json").write_text("{")
    assert reader.poll()["updates"]["app"]["version"] == 2


def test_a_release_can_go_to_one_kindle_first(
    reader: kindle.Kindle, keys: pathlib.Path, tmp_path: pathlib.Path, giver: fakes.Phone
) -> None:
    other = kindle.Kindle(reader.send, keys / "server-pub.pem")
    other.register(conftest.PASSWORD)
    first = reader.stored["device"]

    def offered() -> list[int | None]:
        answers = [one.poll()["updates"].get("app") for one in (reader, other)]
        return [offer and offer["version"] for offer in answers]

    _publish(tmp_path, "app", 6, b"six")
    _publish(tmp_path, "app", 7, b"seven", only=first)
    assert offered() == [7, 6]
    assert "only" not in reader.poll()["updates"]["app"]
    giver.post(f"/admin/{first}/label", label="First")
    page = giver.get("/admin")
    assert "<td>every Kindle</td>" in page
    assert "<td>only First</td>" in page
    # The JSON files that a server looks at which knows nothing of this.
    folder = config.settings.var / "releases"
    assert [file.name for file in folder.glob("*.json")] == ["app-6.json"]
    # The same file again, now for all.
    releases.publish(tmp_path / "app-7.json")
    assert offered() == [7, 7]


def test_the_command_line_hands_the_kindle_on(
    reader: kindle.Kindle,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _publish(tmp_path, "app", 7, b"seven")
    shutil.rmtree(config.settings.var / "releases")
    file = str(tmp_path / "app-7.json")
    monkeypatch.setattr(os, "umask", lambda mask: 0)  # it would stay for the other tests
    for more, whom, offered in (
        (["--only", "d-0123456789ab"], "d-0123456789ab", False),
        ([], "every Kindle", True),
    ):
        monkeypatch.setattr(sys, "argv", ["jana", "publish", file, *more])
        command_line.main()
        assert capsys.readouterr().out == f"published app 7 for {whom}\n"
        assert ("app" in reader.poll()["updates"]) == offered


@pytest.mark.parametrize("typo", ["d-0123456789a", "D-0123456789AB", "First", "", "..", "app-7"])
def test_a_mistyped_kindle_gets_no_release(
    typo: str, reader: kindle.Kindle, tmp_path: pathlib.Path
) -> None:
    with pytest.raises(ValueError, match="is not the id of a Kindle"):
        _publish(tmp_path, "app", 7, b"seven", only=typo)
    assert reader.poll()["updates"] == {}


def test_a_release_for_an_unknown_kindle_reaches_nobody(
    reader: kindle.Kindle, tmp_path: pathlib.Path, giver: fakes.Phone
) -> None:
    _publish(tmp_path, "app", 7, b"seven", only="d-0123456789ab")
    assert reader.poll()["updates"] == {}
    assert "only d-0123456789ab, which is no Kindle here" in giver.get("/admin")


def test_a_damaged_release_is_not_published(tmp_path: pathlib.Path) -> None:
    _publish(tmp_path, "app", 2, b"good")
    (tmp_path / "app-2.tar").write_bytes(b"bad!")
    with pytest.raises(ValueError, match="not the file"):
        releases.publish(tmp_path / "app-2.json")
    (tmp_path / "app-2.tar").write_bytes(b"good")
    forged = json.loads((tmp_path / "app-2.json").read_text()) | {"sig": "AAAA"}
    (tmp_path / "app-2.json").write_text(json.dumps(forged))
    with pytest.raises(exceptions.InvalidSignature):
        releases.publish(tmp_path / "app-2.json")

    _publish_cards(tmp_path, 2, b"good")
    (picture,) = (tmp_path / "cards").iterdir()
    picture.write_bytes(b"bad!")
    with pytest.raises(ValueError, match="damaged"):
        releases.publish(tmp_path / "cards-2.json")


# --- its disks -------------------------------------------------------------------------------

DISK = {"var_kb": 52000, "us_kb": 5_000_000, "records_kb": 1500}
DISK |= {"found": 310, "found_kb": 51000, "came": 0}


def test_the_giver_sees_how_full_the_disks_are(reader: kindle.Kindle, giver: fakes.Phone) -> None:
    reader.poll()
    assert "Free room" not in giver.get("/admin")  # an app before version 7 says nothing
    reader.extra = {"disk": DISK}
    reader.poll()
    page = giver.get("/admin")
    assert "50 MB in its memory disk, 4882 MB on its storage" in page
    assert "310 (49 MB) removed when the app started, 0 since then; 1.5 MB of records wait" in page
    assert "nearly full" not in page
    reader.extra = {"disk": DISK | {"var_kb": 9000}}
    reader.poll()
    assert "memory disk is nearly full: 8.8 MB of 64 MB are free" in giver.get("/admin")
    reader.extra = {"disk": DISK | {"us_kb": 200_000, "records_kb": 36}}
    reader.poll()
    page = giver.get("/admin")
    assert "storage is nearly full: 195 MB are free" in page
    assert "36 KB of records wait" in page


@pytest.mark.parametrize("odd", ["full", [1], {"var_kb": "much"}, {"var_kb": -1}, {"came": [1]}])
def test_an_odd_report_of_the_disks_never_fails_a_poll(
    odd: object, reader: kindle.Kindle, giver: fakes.Phone
) -> None:
    reader.extra = {"disk": odd}
    assert reader.poll()["mode"] == "setup"
    assert "Free room" not in giver.get("/admin")


def test_the_giver_sees_how_the_stock_home_is_doing(
    reader: kindle.Kindle, giver: fakes.Phone
) -> None:
    reader.extra = {"home": {"crashes": 2, "closed": True}}
    reader.poll()
    page = giver.get("/admin")
    assert "2 crashes behind the app" in page
    assert "the app has closed it" in page
    assert "has crashed" not in page
    reader.extra = {"home": {"crashes": 9, "failed": 1, "closed": False}}
    reader.poll()
    assert "has crashed" not in giver.get("/admin")  # in months that is nothing
    reader.extra = {"home": {"crashes": 9, "failed": 4, "closed": False}}
    reader.poll()
    assert "Home screen has crashed 4 times in a row behind the app" in giver.get("/admin")
    reader.extra = {"home": "fine"}
    assert reader.poll()["mode"] == "setup"


# --- the end ---------------------------------------------------------------------------------


def test_the_online_part_ends_by_itself_after_a_year(
    reader: kindle.Kindle, set_up: fakes.Phone, clock: fakes.Clock, giver: fakes.Phone
) -> None:
    end = reader.poll()["support_until"]
    assert datetime.datetime.fromtimestamp(end, datetime.UTC).isoformat()[:16] == "2028-01-05T12:00"
    clock.now = end - 30 * 86400 - 86400
    reader.poll()
    assert [message["id"] for message in reader.stored["list"]] == ["jana-welcome"]
    clock.later(days=1)
    reader.poll()
    assert reader.stored["list"][0]["id"] == "jana-end-2028-01-05"
    assert "5. Januar 2028" in reader.stored["list"][0]["text"]
    clock.now = end
    answer = reader.poll()
    assert answer["mode"] == "ended"
    assert [page["kind"] for page in answer["pages"]] == ["farewell"]
    assert answer["next_poll_s"] == 86400

    giver.post(f"/admin/{reader.stored['device']}/mode", mode="online")
    answer = reader.poll()
    assert (answer["mode"], answer["support_until"] - end) == ("online", 386 * 86400)


def test_a_kindle_saved_by_the_first_release_can_still_be_read() -> None:
    """The file holds a record as the first release wrote it; leave it as it is. If this fails, a
    new field has no default, and an update would lock out every Kindle the server knows."""
    saved = (pathlib.Path(__file__).parent / "saved-kindle.json").read_text()
    with store.transaction() as conn:
        conn.execute("INSERT INTO devices VALUES (?, ?)", ("d-0123456789ab", saved))
    record = store.device("d-0123456789ab")
    assert record
    assert record.place
    assert record.place.chosen_stops
    assert (record.place.name, record.main, record.language) == ("Home", "weather", "de")
    assert record.label == ""
    assert record.place.chosen_stops[0].hidden_lines == {"24"}


def test_the_copy_of_the_day_is_renewed(reader: kindle.Kindle, set_up: fakes.Phone) -> None:
    today = datetime.date.today()
    store.back_up(today)
    set_up.post("/setup/name", name="Omas Haus")
    store.back_up(today)
    [copy] = (config.settings.var / "backups").iterdir()
    copy.replace(config.settings.var / "server.db")
    assert reader.poll()["mode"] == "online"
    assert "Omas Haus" in set_up.get("/setup")


def test_a_lost_database_never_replaces_its_copies(
    reader: kindle.Kindle, set_up: fakes.Phone
) -> None:
    today = datetime.date.today()
    store.back_up(today)
    database = config.settings.var / "server.db"
    [copy] = (config.settings.var / "backups").iterdir()
    good = copy.read_bytes()
    for lose in (database.unlink, lambda: database.write_bytes(b"")):
        lose()
        for start in (store.init, lambda: store.back_up(today)):
            with pytest.raises(RuntimeError, match="put the newest copy"):
                start()
    assert copy.read_bytes() == good
    copy.replace(database)
    store.init()
    assert reader.poll()["mode"] == "online"
