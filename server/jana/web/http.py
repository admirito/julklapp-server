"""Requests, responses and routes on top of the standard library's HTTP server.

A page is a function from a `Request` to a `Response`; nothing in it touches a socket, so tests
call `respond` directly.
"""

import collections.abc
import functools
import http.cookies
import http.server
import json
import logging
import re
import signal
import sys
import urllib.parse

import jinja2
import pydantic

from jana import config, models, protocol, texts

log = logging.getLogger(__name__)

MAX_BODY = 64 * 1024
#: A phone that stops talking in the middle of a request does not hold a thread for longer.
SOCKET_TIMEOUT_S = 30
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; img-src 'self' data:; style-src 'self'; "
    "script-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; "
    "frame-ancestors 'none'",
    # Links with secrets are never told to other sites. With "no-referrer", browsers would also
    # send "Origin: null" with our own forms, and `same_site` would refuse them.
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex",
}


class Request(pydantic.BaseModel):
    """What a page needs to know about a request."""

    method: str
    path: str
    query: dict[str, str] = {}
    #: Lower-case names.
    headers: dict[str, str] = {}
    body: bytes = b""

    @functools.cached_property
    def form(self) -> dict[str, list[str]]:
        """The fields of a posted form."""
        return urllib.parse.parse_qs(self.body.decode("utf-8", "replace"))

    def field(self, name: str) -> str:
        """One form field, "" if missing."""
        return self.form.get(name, [""])[0]

    def cookie(self, name: str) -> str | None:
        """The value of a cookie."""
        jar = http.cookies.SimpleCookie()
        try:
            jar.load(self.headers.get("cookie", ""))
        except http.cookies.CookieError:
            return None
        return jar[name].value if name in jar else None

    @property
    def lang(self) -> models.Lang:
        """The reader's language: their choice in the address, else the phone's."""
        chosen = self.query.get("lang")
        if chosen in models.LANGS:
            return "de" if chosen == "de" else "en"
        wanted = self.headers.get("accept-language", "de").lower()
        return "de" if wanted.startswith("de") else "en"


class Response(pydantic.BaseModel):
    """What goes back."""

    status: int = 200
    body: bytes = b""
    content_type: str = "text/html; charset=utf-8"
    headers: dict[str, str] = {}


def redirect(location: str, **headers: str) -> Response:
    """Send the browser to another page with GET, so "reload" never sends a form twice."""
    return Response(status=303, headers={"Location": location, **headers})


def as_json(data: pydantic.BaseModel | dict[str, object], status: int = 200) -> Response:
    """A JSON answer."""
    text = data.model_dump_json() if isinstance(data, pydantic.BaseModel) else json.dumps(data)
    return Response(status=status, body=text.encode(), content_type="application/json")


# --- templates -------------------------------------------------------------------------------

_templates = jinja2.Environment(
    loader=jinja2.FileSystemLoader(config.PACKAGE / "web" / "templates"),
    autoescape=True,
    undefined=jinja2.StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


def page(template: str, lang: models.Lang, *, status: int = 200, **values: object) -> Response:
    """A page from `templates/`, with `t("key")` for texts in the reader's language."""
    body = _templates.get_template(template).render(
        lang=lang, t=functools.partial(texts.t, lang=lang), settings=config.settings, **values
    )
    return Response(status=status, body=body.encode())


def clean(text: str, limit: int) -> str:
    """Typed text as one line: no control characters, single spaces, at most `limit` long."""
    joiners = "\u200c\u200d"  # invisible, but Farsi and many emoji need them
    kept = (char if char.isprintable() or char in joiners else " " for char in text)
    return " ".join("".join(kept).split())[:limit].strip()


# --- routes ----------------------------------------------------------------------------------

type Page = collections.abc.Callable[..., Response]

_routes: list[tuple[str, re.Pattern[str], Page]] = []


def route(method: str, pattern: str) -> collections.abc.Callable[[Page], Page]:
    """Serve `pattern` with the decorated function; the pattern's groups become arguments."""

    def register(function: Page) -> Page:
        _routes.append((method, re.compile(pattern), function))
        return function

    return register


def respond(request: Request) -> Response:
    """Answer a request. Never raises."""
    method = "GET" if request.method == "HEAD" else request.method
    try:
        for wanted, pattern, function in _routes:
            match = pattern.fullmatch(request.path)
            if match and wanted == method:
                return function(request, *match.groups())
        return page("gone.html", request.lang, status=404)
    except protocol.Refused as refusal:
        body = f"{refusal}\n".encode()
        headers = {"WWW-Authenticate": 'Basic realm="jana"'} if refusal.login else {}
        return Response(
            status=refusal.status, body=body, content_type="text/plain", headers=headers
        )
    except Exception:
        log.exception("%s %s failed", request.method, _without_secrets(request.path))
        return page("broken.html", request.lang, status=500)


@route("GET", "/static/(style.css|page.js|icon.png)")
def static(request: Request, name: str) -> Response:
    """The few files every page needs."""
    kinds = {"css": "text/css", "js": "text/javascript", "png": "image/png"}
    return Response(
        body=(config.PACKAGE / "web" / "static" / name).read_bytes(),
        content_type=kinds[name.rpartition(".")[2]],
        headers={"Cache-Control": "max-age=300"},
    )


def same_site(request: Request) -> None:
    """Refuse a form that another website sends in the giver's name: browsers add a saved
    password to any request. Our cookie needs no such check, it is `SameSite`."""
    origin = request.headers.get("origin")
    if origin and urllib.parse.urlsplit(origin).netloc != request.headers.get("host"):
        raise protocol.Refused(403, "this form belongs to another website")


def _without_secrets(line: str) -> str:
    """Setup codes and message links stay out of the log."""
    return re.sub(r"/(s|m)/[^/ ?]+", r"/\1/...", line)


class Handler(http.server.BaseHTTPRequestHandler):
    """Turns a connection into a `Request` and writes the `Response`."""

    timeout = SOCKET_TIMEOUT_S
    server_version = "jana"
    sys_version = ""

    def _serve(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            self.send_error(413)
            return
        url = urllib.parse.urlsplit(self.path)
        response = respond(
            Request(
                method=self.command,
                path=url.path,
                query=dict(urllib.parse.parse_qsl(url.query)),
                headers={name.lower(): value for name, value in self.headers.items()},
                body=self.rfile.read(length),
            )
        )
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(response.body)))
        for name, value in {**HEADERS, **response.headers}.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(response.body)

    do_GET = do_HEAD = do_POST = _serve

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        """One line per request, without the visitor's address and without what they typed."""
        path = urllib.parse.urlsplit(getattr(self, "path", "")).path
        log.info("%s %s %s", self.command, _without_secrets(path), code)

    def log_message(self, format: str, *args: object) -> None:
        """The base class reports broken requests here."""
        log.info("broken request: %s", args[0] if args else format)


def serve(host: str, port: int) -> None:
    """Serve until the process is stopped."""
    # As the first process of a container, Python would ignore the request to stop.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    server = http.server.ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    log.info("serving on http://%s:%d as %s, data in %s", host, port,
             config.settings.public_url, config.settings.var)  # fmt: skip
    server.serve_forever()
