"""Two Kindles at one server, one in Germany and one in Switzerland: nothing of one reaches the
other."""

import datetime
import pathlib
import typing
import urllib.parse

import pytest

from jana import config, models, store
from jana.sources import opentransportdata
from tests import conftest, fakes, kindle, ojp


class Home(typing.NamedTuple):
    """A Kindle with the phone of its owner."""

    kindle: kindle.Kindle
    phone: fakes.Phone

    def record(self) -> models.Device:
        """What the server knows about it."""
        record = store.device(self.kindle.stored["device"])
        assert record
        return record

    def texts(self) -> list[str]:
        """Its messages after the next poll."""
        self.kindle.poll()
        return [message["text"] for message in self.kindle.stored["list"]]


@pytest.fixture
def german(reader: kindle.Kindle, set_up: fakes.Phone) -> Home:
    """The first Kindle, in Freiburg."""
    return Home(reader, set_up)


@pytest.fixture
def swiss_home(german: Home, swiss: ojp.Service, keys: pathlib.Path) -> Home:
    """The second one, in Zurich. It comes to a server that has the first one already."""
    before = german.record()
    second = kindle.Kindle(german.kindle.send, keys / "server-pub.pem")
    second.register(conftest.PASSWORD)
    first_answer = second.poll()
    assert first_answer["mode"] == "setup"
    phone = fakes.Phone()
    phone.scan(first_answer["setup_url"])
    phone.post("/setup/place", address=ojp.ADDRESS.model_dump_json())
    second.poll()
    assert german.record() == before
    return Home(second, phone)


def test_each_has_its_own_place_and_pictures(german: Home, swiss_home: Home) -> None:
    ours, theirs = german.kindle.poll(), swiss_home.kindle.poll()
    assert (ours["place"]["name"], theirs["place"]["name"]) == ("Freiburg", "Zürich")
    for name in ("setup_url", "message_url"):
        assert ours[name] != theirs[name]
    [secret, *_] = [
        page["sha256"] for page in theirs["pages"] if page["sha256"] not in german.kindle.pictures
    ]
    with pytest.raises(fakes.HttpError) as refused:
        german.kindle.send("GET", f"/v1/picture/{secret}", german.kindle._auth, b"")
    assert refused.value.status == 404


def test_each_has_its_own_source(
    german: Home,
    swiss_home: Home,
    swiss: ojp.Service,
    world: fakes.World,
    clock: fakes.Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked = []
    departures = world.departures

    def transitous(address: models.Address, reach_m: int, wait_s: float) -> object:
        asked.append(address.city)
        return departures(address, reach_m)

    monkeypatch.setattr(world, "departures", transitous)
    clock.later(minutes=5)
    before = len(swiss.asked)
    german.kindle.poll()
    assert (set(asked), len(swiss.asked)) == ({"Freiburg"}, before)
    asked.clear()
    swiss_home.kindle.poll()
    assert (asked, len(swiss.asked)) == ([], before + 1)
    # Both go on while the Swiss service is down.
    swiss.trouble = ojp.refusal(500)
    clock.later(minutes=5)
    soon = clock.local + datetime.timedelta(minutes=5)
    world.leaving = [fakes.departure(soon), ojp.tram(soon)]
    for home in (german, swiss_home):
        assert [page["kind"] for page in home.kindle.poll()["pages"]] == ["transit", "weather"]
    assert set(asked) == {"Freiburg", "Zürich"}


def test_the_settings_of_one_are_not_those_of_the_other(german: Home, swiss_home: Home) -> None:
    before = swiss_home.record()
    german.phone.post("/setup/name", name="Omas Haus")
    german.phone.post("/setup/stops", stop="Bertoldsbrunnen", line="Bertoldsbrunnen\t4")
    assert swiss_home.record() == before
    assert "Omas Haus" in german.phone.get("/setup")
    assert "Omas Haus" not in swiss_home.phone.get("/setup")
    before = german.record()
    swiss_home.phone.post("/setup/stops", stop="Rathaus", line="Rathaus\t4")
    assert german.record() == before
    place = swiss_home.record().place
    assert place
    assert place.chosen_stops
    assert place.chosen_stops[0].name == "Rathaus"


def test_messages_go_to_one_kindle(
    german: Home, swiss_home: Home, clock: fakes.Clock, giver: fakes.Phone
) -> None:
    link = urllib.parse.urlparse(swiss_home.kindle.poll()["message_url"]).path
    day = clock.local.date().isoformat()
    fakes.Phone().post(link, name="Oma", text="Nur für Zürich", day=day)
    assert "Nur für Zürich" in swiss_home.texts()
    assert "Nur für Zürich" not in german.texts()
    giver.post(f"/admin/{german.record().id}/delete-recent")
    assert "Nur für Zürich" in swiss_home.texts()


@pytest.mark.parametrize("action", ["start-over", "forget"])
def test_starting_over_with_one_leaves_the_other(
    german: Home, swiss_home: Home, clock: fakes.Clock, giver: fakes.Phone, action: str
) -> None:
    link = urllib.parse.urlparse(german.kindle.poll()["message_url"]).path
    fakes.Phone().post(link, name="Oma", text="Hallo", day=clock.local.date().isoformat())
    german.texts()
    before = german.record()
    giver.post(f"/admin/{swiss_home.record().id}/{action}")
    assert german.record() == before
    assert "Hallo" in german.texts()
    assert german.kindle.poll()["mode"] == "online"
    german.phone.get("/setup")
    assert german.phone.status == 200
    swiss_home.phone.get("/setup")
    assert swiss_home.phone.status == 403


def test_the_giver_tells_them_apart(
    german: Home, swiss_home: Home, clock: fakes.Clock, giver: fakes.Phone
) -> None:
    ours, theirs = german.record().id, swiss_home.record().id
    giver.post(f"/admin/{ours}/label", label="  First\n<b>")
    giver.post(f"/admin/{theirs}/label", label="Second")
    link = urllib.parse.urlparse(swiss_home.kindle.poll()["message_url"]).path
    fakes.Phone().post(link, name="Oma", text="Hallo", day=clock.local.date().isoformat())
    page = giver.get("/admin")
    assert "<h2>First &lt;b&gt;: Home" in page
    assert "<h2>Second: Home" in page
    [row] = [line for line in page.splitlines() if "<td>Hallo</td>" in line]
    assert row.startswith("<tr><td>Second</td>")
    assert "Second: forget the address" in page  # before the button does it
    # The owner never sees it, and it outlives the owner.
    assert "Second" not in swiss_home.phone.get("/setup")
    giver.post(f"/admin/{theirs}/start-over")
    assert "<h2>Second: Not set up yet" in giver.get("/admin")
    giver.post(f"/admin/{theirs}/label", label="")
    assert f'<h2>Not set up yet <small class="small">{theirs}' in giver.get("/admin")


def test_the_key_is_shown_nowhere(
    german: Home,
    swiss_home: Home,
    swiss: ojp.Service,
    giver: fakes.Phone,
    clock: fakes.Clock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    swiss.trouble = ojp.refusal(403)
    clock.later(minutes=5)
    swiss_home.kindle.poll()
    page = giver.get("/admin")
    assert opentransportdata.NAME in page
    assert "HTTP Error 403" in page
    assert (config.settings.keys / "swiss-key").read_text().strip() == ojp.KEY
    for said in (page, giver.get("/health"), caplog.text, swiss_home.phone.get("/setup")):
        assert ojp.KEY not in said
