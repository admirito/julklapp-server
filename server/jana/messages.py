"""The messages a Kindle shows: the family's, and two from Jana herself."""

import datetime
import hashlib
import json

from jana import config, models, store, texts

#: The Kindle keeps this many, the newest ones.
MAX_LIST = 100
#: Jana writes about the end of the online part this long before it.
END_NOTE = datetime.timedelta(days=30)


def today(device: models.Device, now: int) -> datetime.date:
    """The date where the Kindle stands."""
    return datetime.datetime.fromtimestamp(now, device.zone).date()


def last_day(device: models.Device) -> datetime.date:
    """The last day of the online part."""
    return datetime.datetime.fromtimestamp(device.support_until, datetime.UTC).date()


def _from_jana(device: models.Device) -> list[models.Message]:
    """A welcome on the first day, and a note before the online part ends. They are made from the
    Kindle's record, so a new end date moves the note by itself."""
    if device.started is None:
        return []
    lang = device.language
    end = last_day(device)
    note = texts.t(
        "jana_end", lang, date=texts.full_date(end, lang), contact=config.settings.contact
    )
    return [
        models.Message(
            id="jana-welcome", name="Jana", text=texts.t("jana_welcome", lang), day=device.started
        ),
        # A new end date is news, also for somebody who has read the first note.
        models.Message(id=f"jana-end-{end}", name="Jana", text=note, day=end - END_NOTE),
    ]


def for_kindle(device: models.Device, now: int) -> list[models.Message]:
    """Every message up to today, the newest first."""
    day = today(device, now)
    family = [
        models.Message(id=one.id, name=one.name, text=one.text, day=one.day)
        for one in store.messages()
        if one.device == device.id
    ]
    arrived = [one for one in [*family, *_from_jana(device)] if one.day <= day]
    return sorted(arrived, key=lambda one: one.day, reverse=True)[:MAX_LIST]


def rev(messages: list[models.Message]) -> str:
    """A short name for exactly this list, so the Kindle fetches it only when it changed."""
    content = json.dumps([one.model_dump(mode="json") for one in messages])
    return hashlib.sha256(content.encode()).hexdigest()[:8]
