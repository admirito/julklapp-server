"""Polite HTTP for the data sources, with a cache that survives their bad moments."""

import collections.abc
import contextlib
import gzip
import json
import logging
import threading
import time
import typing
import urllib.parse
import urllib.request

import pydantic

from jana import config

log = logging.getLogger(__name__)

#: A source that says nothing for this long, or is not done after the second time, has failed.
SILENCE_S = 8
DEADLINE_S = 15
#: The same for a search, while somebody waits with the phone in the hand.
SEARCH_S = 5
#: After a failure it gets this much rest, so a board that is renewed every minute asks again with
#: the next one.
RETRY_S = 45
#: When there is an older answer that is still good, or another source, nobody waits longer than
#: this for a new one.
PATIENCE_S = 3
#: Without them, it is as long as the source may take.
LONG_WAIT_S = 2 * DEADLINE_S


class Fetched[T](typing.NamedTuple):
    """A value, and when which source gave it."""

    value: T
    at: float
    source: str


class SourceState(pydantic.BaseModel):
    """How a source is doing, for the giver's page."""

    last_ok: float | None = None
    last_error: str | None = None
    last_error_at: float | None = None


#: One entry per cache that was used since the start.
states: dict[str, SourceState] = {}


class Unavailable(Exception):
    """The source does not answer, and no earlier answer is young enough."""


class _Asked(typing.NamedTuple):
    """A request that is on its way."""

    thread: threading.Thread
    #: By the clock that nobody sets.
    started: float


class Cache[T]:
    """The last good answer per key. It is reused while fresh, and for longer when a new fetch
    fails or takes long, so a source that hiccups is never visible on the Kindle."""

    def __init__(self, name: str, fresh_s: float, keep_s: float) -> None:
        self.fresh_s = fresh_s
        self.keep_s = keep_s
        self.state = states.setdefault(name, SourceState())
        self.name = name
        self._values: dict[str, Fetched[T]] = {}
        self._failed_at: dict[str, float] = {}
        self._asked: dict[str, _Asked] = {}
        self._lock = threading.Lock()

    def last(self, key: str) -> T | None:
        """The last answer, however old."""
        known = self._values.get(key)
        return known.value if known else None

    def get(
        self,
        key: str,
        fetch: collections.abc.Callable[[], T],
        fresh_s: float | None = None,
        wait_s: float = LONG_WAIT_S,
    ) -> Fetched[T]:
        """The value for `key`, from the source if the cached one is no longer fresh. A source that
        is slow goes on in the background, and its answer is there for the next one who asks.
        `wait_s` is for whoever has no older answer."""
        fresh_s = self.fresh_s if fresh_s is None else fresh_s
        with self._lock:
            now = time.time()
            last = self._values.get(key)
            if last and now - last.at < fresh_s:
                return last
            asked = self._asked.get(key)
            if asked is None and now - self._failed_at.get(key, 0) >= RETRY_S:
                thread = threading.Thread(target=self._read, args=(key, fetch), daemon=True)
                asked = self._asked[key] = _Asked(thread, time.monotonic())
                thread.start()
        if asked:
            good = last is not None and now - last.at < self.keep_s
            until = asked.started + (PATIENCE_S if good else wait_s)
            asked.thread.join(max(0, until - time.monotonic()))
        known = self._values.get(key)
        if known and time.time() - known.at < self.keep_s:
            return known
        raise Unavailable(self.name)

    def _read(self, key: str, fetch: collections.abc.Callable[[], T]) -> None:
        """Ask the source."""
        try:
            value = fetch()
            self._values[key] = Fetched(value, time.time(), self.name)
            self.state.last_ok = time.time()
        except Exception as error:
            log.warning("%s: %r", self.name, error)
            self._failed_at[key] = time.time()
            self.state.last_error = f"{type(error).__name__}: {error}"[:200]
            self.state.last_error_at = time.time()
        finally:
            with self._lock:
                del self._asked[key]


def get_json(
    url: str, params: collections.abc.Mapping[str, object], within_s: float = DEADLINE_S
) -> object:
    """GET `url` and parse the JSON answer."""
    return json.loads(_read(f"{url}?{urllib.parse.urlencode(params)}", None, {}, within_s))


def post(url: str, body: str, headers: dict[str, str]) -> bytes:
    """POST `body` to `url`; returns the answer."""
    return _read(url, body.encode(), headers, DEADLINE_S)


def _read(url: str, body: bytes | None, headers: dict[str, str], within_s: float) -> bytes:
    """Send a request and read the whole answer. It asks for gzip: a timetable answer is up to
    fifteen times as large without."""
    ours = {"User-Agent": config.settings.user_agent, "Accept-Encoding": "gzip"}
    request = urllib.request.Request(url, body, headers | ours)
    deadline = time.monotonic() + within_s
    answer = bytearray()
    with urllib.request.urlopen(request, timeout=min(SILENCE_S, within_s)) as response:
        while piece := response.read1():
            answer += piece
            if time.monotonic() > deadline:
                raise TimeoutError("the answer takes too long")
        if response.headers.get("Content-Encoding") == "gzip":
            return gzip.decompress(answer)
    return bytes(answer)


def read_each[E, T](name: str, entries: list[E], read: collections.abc.Callable[[E], T]) -> list[T]:
    """The entries of an answer, without those that cannot be read: one odd place on the map must
    not cost the others."""
    found = []
    for entry in entries:
        with contextlib.suppress(KeyError, ValueError):
            found.append(read(entry))
    if entries and not found:
        log.warning("%s: none of the %d results can be read", name, len(entries))
    return found
