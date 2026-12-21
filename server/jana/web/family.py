"""The page where family and friends write a message, behind a link that the owner shares."""

import datetime

from jana import messages, models, store, texts
from jana.web import http

DAYS_AHEAD = 90
MAX_NAME, MAX_TEXT = 40, 200
#: Enough for a big family on Christmas Eve, and a limit if the link ends up in wrong hands.
MAX_PER_DAY = 40


def _days(device: models.Device, now: int) -> tuple[datetime.date, datetime.date]:
    """The first and the last day a message can be for."""
    today = messages.today(device, now)
    return today, min(today + datetime.timedelta(days=DAYS_AHEAD), messages.last_day(device))


def _receipt(device: models.Device, message_id: str) -> str:
    """Names a sent message on the thank-you page, so that only its sender can see it there."""
    return store.sha256(f"{device.token_sha256} {message_id}")[:16]


def _form(
    request: http.Request, device: models.Device, now: int, *, error: str = "", **typed: str
) -> http.Response:
    first, last = _days(device, now)
    values = {"name": "", "text": "", "day": first.isoformat()} | typed
    return http.page(
        "message.html",
        request.lang,
        first=first,
        last=last,
        last_text=texts.full_date(last, request.lang),
        error=error,
        max_name=MAX_NAME,
        max_text=MAX_TEXT,
        status=400 if error else 200,
        **values,
    )


@http.route("GET", "/m/([A-Za-z0-9_-]{22})")
def show(request: http.Request, link: str) -> http.Response:
    """The form, or the thanks after sending."""
    device = store.device_by_link(link)
    if device is None:
        return http.page("gone.html", request.lang, status=404)
    now = store.now()
    if device.mode_at(now) == "ended":
        return http.page("ended.html", request.lang)
    if "sent" in request.query:
        receipts = {_receipt(device, one.id): one for one in store.messages()}
        sent = receipts.get(request.query["sent"])
        if sent:
            today = sent.day <= messages.today(device, now)
            day = texts.day_month(sent.day, request.lang)
            return http.page("sent.html", request.lang, message=sent, today=today, day=day)
    return _form(request, device, now, name=http.clean(request.query.get("name", ""), MAX_NAME))


@http.route("POST", "/m/([A-Za-z0-9_-]{22})")
def send(request: http.Request, link: str) -> http.Response:
    """Keep the message. It is posted at once, with no approval."""
    device = store.device_by_link(link)
    now = store.now()
    if device is None or device.mode_at(now) == "ended":
        return show(request, link)
    name = http.clean(request.field("name"), MAX_NAME)
    text = http.clean(request.field("text"), MAX_TEXT)
    first, last = _days(device, now)
    try:
        day = datetime.date.fromisoformat(request.field("day") or first.isoformat())
    except ValueError:
        day = first
    day = max(day, first)  # a page from yesterday, sent after midnight

    error = ""
    if not name:
        error = "error_name"
    elif not text:
        error = "error_text"
    elif not first <= day <= last:
        error = "error_day"
    elif store.messages_since(device.id, now - 86400) >= MAX_PER_DAY:
        error = "error_limit"
    if error:
        return _form(request, device, now, error=error, name=name, text=text, day=day.isoformat())
    message_id = store.add_message(device.id, name, text, day, now)
    return http.redirect(f"/m/{link}?sent={_receipt(device, message_id)}&lang={request.lang}")
