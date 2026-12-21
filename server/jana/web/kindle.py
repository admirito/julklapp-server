"""The Kindle's endpoints, and the installer's."""

import re

from jana import live, pictures, protocol, releases, store
from jana.web import giver, http


def _token(request: http.Request) -> str:
    match = re.fullmatch(r"Bearer ([0-9a-f]{32})", request.headers.get("authorization", ""))
    if not match:
        raise protocol.Refused(401, "missing or malformed token")
    return match[1]


@http.route("POST", "/v1/register")
def register(request: http.Request) -> http.Response:
    """The installer makes a Kindle known."""
    giver.authenticate(request)
    protocol.register(request.body, store.now())
    return http.as_json({"ok": True})


@http.route("POST", "/v1/poll")
def poll(request: http.Request) -> http.Response:
    """State in, signed answer out."""
    answer = protocol.poll(_token(request), request.body, store.now())
    return http.Response(body=answer, content_type="application/json")


@http.route("GET", "/v1/picture/([0-9a-f]{64})")
def picture(request: http.Request, sha256: str) -> http.Response:
    """A page of this Kindle."""
    device = protocol.authenticate(_token(request))
    png = pictures.stored(device.id, sha256)
    if png is None:
        raise protocol.Refused(404, "no such picture")
    live.downloaded(device.id, sha256)
    return http.Response(body=png, content_type="image/png")


@http.route("GET", "/v1/file/([0-9a-f]{64})")
def file(request: http.Request, sha256: str) -> http.Response:
    """A file of a signed release."""
    protocol.authenticate(_token(request))
    path = releases.stored(sha256)
    if path is None:
        raise protocol.Refused(404, "no such file")
    return http.Response(body=path.read_bytes(), content_type="application/octet-stream")


@http.route("GET", "/v1/time")
def time(request: http.Request) -> http.Response:
    """The signed time."""
    device, nonce = request.query.get("d", ""), request.query.get("n", "")
    answer = protocol.time_answer(device, nonce, store.now())
    return http.Response(body=answer, content_type="application/json")
