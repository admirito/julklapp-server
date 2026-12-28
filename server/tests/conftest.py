"""Every test gets its own data folder, its own keys, and sources that need no network."""

import collections.abc
import datetime
import pathlib
import subprocess
import time

import pytest

from jana import __main__ as command_line, config, live, minute, models, pictures, sources, store
from jana.sources import fetch, opentransportdata
from jana.web import http, owner
from tests import fakes, kindle, ojp

PASSWORD = "secret"


@pytest.fixture(scope="session")
def keys(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    """A folder as `tools/keys.sh` makes it."""
    folder = tmp_path_factory.mktemp("keys")
    tools = config.PACKAGE.parents[1] / "tools"
    subprocess.run([tools / "keys.sh", folder], check=True, capture_output=True)
    (folder / "admin-password").write_text(PASSWORD + "\n")
    return folder


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> fakes.Clock:
    """The time, under the test's control."""
    clock = fakes.Clock()
    monkeypatch.setattr(store, "now", lambda: clock.now)
    monkeypatch.setattr(minute, "time", clock)
    return clock


@pytest.fixture(autouse=True)
def server(
    tmp_path: pathlib.Path,
    keys: pathlib.Path,
    clock: fakes.Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty server."""
    assert command_line.PAGES
    monkeypatch.setattr(
        config,
        "settings",
        config.Settings(
            var=tmp_path / "var",
            keys=keys,
            public_url="https://jana.example",
            contact="giver@jana.example",
            giver="Karl",
        ),
    )
    for memory in (live._deliveries, live._phones, pictures._kept, fetch.states, owner._typed):
        memory.clear()
    store.init()


@pytest.fixture(autouse=True)
def world(clock: fakes.Clock, monkeypatch: pytest.MonkeyPatch) -> fakes.World:
    """All sources. No address is in Switzerland, and there is no key for the Swiss timetable."""
    world = fakes.World(clock)
    monkeypatch.setattr(sources, "transit", world)
    monkeypatch.setattr(sources, "weather", world)
    monkeypatch.setattr(sources, "swiss_addresses", fakes.Switzerland())
    return world


@pytest.fixture
def swiss(
    keys: pathlib.Path, clock: fakes.Clock, monkeypatch: pytest.MonkeyPatch
) -> collections.abc.Iterator[ojp.Service]:
    """The Swiss timetable service, with a key for it."""
    service = ojp.Service(clock)
    monkeypatch.setattr(time, "time", clock.time)
    monkeypatch.setattr(fetch, "post", service.post)
    cache = opentransportdata._cache
    # The table of the sources was emptied for this test, so the cache gets a new row in it.
    monkeypatch.setattr(cache, "state", fetch.states.setdefault(cache.name, fetch.SourceState()))
    for name in ("_values", "_failed_at"):
        monkeypatch.setattr(cache, name, {})
    for name in ("_stops", "_most", "_ends"):
        monkeypatch.setattr(opentransportdata, name, {})
    file = keys / "swiss-key"
    file.write_text(ojp.KEY + "\n")
    yield service
    file.unlink(missing_ok=True)


@pytest.fixture
def reader(keys: pathlib.Path) -> kindle.Kindle:
    """A Kindle that the installer has registered."""

    def send(method: str, path: str, headers: dict[str, str], body: bytes) -> bytes:
        lower = {name.lower(): value for name, value in headers.items()}
        response = http.respond(http.Request(method=method, path=path, headers=lower, body=body))
        if response.status != 200:
            raise fakes.HttpError(response.status)
        return response.body

    reader = kindle.Kindle(send, keys / "server-pub.pem")
    reader.register(PASSWORD)
    return reader


@pytest.fixture
def phone() -> fakes.Phone:
    """A browser with a cookie jar."""
    return fakes.Phone()


@pytest.fixture
def set_up(reader: kindle.Kindle, phone: fakes.Phone) -> fakes.Phone:
    """The phone after the first setup; the Kindle has everything."""
    phone.scan(reader.poll()["setup_url"])
    phone.post("/setup/place", address=fakes.ADDRESS.model_dump_json())
    reader.poll()
    return phone


@pytest.fixture
def giver() -> fakes.Phone:
    """A browser that is logged in to the giver's page."""
    return fakes.Phone(password=PASSWORD)


@pytest.fixture
def device(reader: kindle.Kindle) -> collections.abc.Callable[[], models.Device]:
    """The server's current record of the Kindle."""

    def read() -> models.Device:
        record = store.device(reader.stored["device"])
        assert record
        return record

    return read


@pytest.fixture
def today(clock: fakes.Clock) -> datetime.date:
    """The date at the Kindle."""
    return clock.local.date()
