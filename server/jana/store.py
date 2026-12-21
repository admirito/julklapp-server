"""Everything that must survive a restart, in one SQLite file: Kindles, messages, phone logins.

A Kindle is one JSON document (`models.Device`), so a new setting needs only a default, not a
change of the tables. Pictures are not here: they are drawn again when needed.
"""

import collections.abc
import contextlib
import datetime
import hashlib
import secrets
import sqlite3
import time

from jana import config, models

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY,
    data TEXT NOT NULL                  -- models.Device as JSON
);
CREATE TABLE IF NOT EXISTS messages (
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    device TEXT NOT NULL REFERENCES devices (id),
    name TEXT NOT NULL,
    text TEXT NOT NULL,
    day TEXT NOT NULL,                  -- YYYY-MM-DD, the first day it shows
    created INTEGER NOT NULL,
    delivered INTEGER                   -- when the Kindle first said it holds it
);
CREATE TABLE IF NOT EXISTS sessions (
    token_sha256 TEXT PRIMARY KEY,
    device TEXT NOT NULL REFERENCES devices (id),
    used INTEGER NOT NULL
);
"""

#: No letters or digits that look alike, since people type the code.
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LENGTH = 8
#: A phone stays logged in this long after its last visit.
SESSION_S = 30 * 86400
#: A copy is made every hour; without one for this long, something is wrong.
COPY_LATE_S = 2 * 3600


def now() -> int:
    """The current time in Unix seconds."""
    return int(time.time())


def sha256(text: str) -> str:
    """Secrets are stored and compared as this hash."""
    return hashlib.sha256(text.encode()).hexdigest()


def new_setup_code() -> str:
    """A fresh random code for the phone setup."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def new_message_link() -> str:
    """The secret part of a message link: 22 URL-safe characters."""
    return secrets.token_urlsafe(16)


@contextlib.contextmanager
def transaction() -> collections.abc.Iterator[sqlite3.Connection]:
    """One short transaction. It takes the write lock at once, so a read followed by a write
    cannot lose the change of another thread."""
    conn = sqlite3.connect(config.settings.var / "server.db", timeout=10, autocommit=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    finally:
        conn.close()


def init() -> None:
    """Create the data folder and the tables if they are missing."""
    config.settings.var.mkdir(parents=True, exist_ok=True)
    _refuse_a_lost_database()
    with transaction() as conn:
        for statement in SCHEMA.split(";\n"):
            conn.execute(statement)


def _refuse_a_lost_database() -> None:
    """Better no server than a new database in place of a lost one: it would know no Kindle, and its
    copies would replace the good ones day by day."""
    file = config.settings.var / "server.db"
    lost = not file.exists() or file.stat().st_size == 0
    if lost and any((config.settings.var / "backups").glob("*.db")):
        raise RuntimeError(f"{file} is lost; put the newest copy from backups/ in its place")


# --- Kindles ---------------------------------------------------------------------------------


def devices() -> list[models.Device]:
    """All Kindles, the newest first."""
    with transaction() as conn:
        rows = conn.execute("SELECT data FROM devices").fetchall()
    found = [models.Device.model_validate_json(row["data"]) for row in rows]
    return sorted(found, key=lambda device: device.created, reverse=True)


def device(device_id: str) -> models.Device | None:
    """The Kindle with this id."""
    return next((one for one in devices() if one.id == device_id), None)


def device_by_code(code: str) -> models.Device | None:
    """The Kindle whose setup code this is, with or without the dash."""
    code = code.replace("-", "").replace(" ", "").upper()
    return next((one for one in devices() if code in (one.setup_code, one.old_setup_code)), None)


def device_by_link(link: str) -> models.Device | None:
    """The Kindle a message link belongs to."""
    return next((one for one in devices() if secrets.compare_digest(one.message_link, link)), None)


def save_new_device(new: models.Device) -> None:
    """Add a Kindle."""
    with transaction() as conn:
        conn.execute("INSERT INTO devices VALUES (?, ?)", (new.id, new.model_dump_json()))


@contextlib.contextmanager
def editing(device_id: str) -> collections.abc.Iterator[models.Device]:
    """The Kindle's record, saved at the end of the block."""
    with transaction() as conn:
        row = conn.execute("SELECT data FROM devices WHERE id = ?", (device_id,)).fetchone()
        record = models.Device.model_validate_json(row["data"])
        yield record
        conn.execute(
            "UPDATE devices SET data = ? WHERE id = ?", (record.model_dump_json(), device_id)
        )


def start_over(fresh: models.Device) -> None:
    """Replace a Kindle's record, and forget its messages and phone logins."""
    with transaction() as conn:
        conn.execute("DELETE FROM messages WHERE device = ?", (fresh.id,))
        conn.execute("DELETE FROM sessions WHERE device = ?", (fresh.id,))
        conn.execute(
            "UPDATE devices SET data = ? WHERE id = ?", (fresh.model_dump_json(), fresh.id)
        )


def forget_device(device_id: str) -> None:
    """Remove a Kindle, its messages and its phone logins."""
    with transaction() as conn:
        for statement in (
            "DELETE FROM messages WHERE device = ?",
            "DELETE FROM sessions WHERE device = ?",
            "DELETE FROM devices WHERE id = ?",
        ):
            conn.execute(statement, (device_id,))


# --- messages --------------------------------------------------------------------------------


def _message(row: sqlite3.Row) -> models.StoredMessage:
    return models.StoredMessage(
        id=f"m-{row['number']}",
        device=row["device"],
        name=row["name"],
        text=row["text"],
        day=row["day"],
        created=row["created"],
        delivered=row["delivered"],
    )


def messages() -> list[models.StoredMessage]:
    """All messages of all Kindles, the newest day first."""
    with transaction() as conn:
        rows = conn.execute("SELECT * FROM messages ORDER BY day DESC, number DESC").fetchall()
    return [_message(row) for row in rows]


def add_message(device_id: str, name: str, text: str, day: datetime.date, when: int) -> str:
    """Keep a message and return its id. Sending the same one twice keeps it once."""
    values = (device_id, name, text, day.isoformat())
    with transaction() as conn:
        row = conn.execute(
            "SELECT number FROM messages WHERE device = ? AND name = ? AND text = ? AND day = ?",
            values,
        ).fetchone()
        if row:
            return f"m-{row['number']}"
        cursor = conn.execute(
            "INSERT INTO messages (device, name, text, day, created) VALUES (?, ?, ?, ?, ?)",
            (*values, when),
        )
    return f"m-{cursor.lastrowid}"


def messages_since(device_id: str, when: int) -> int:
    """How many messages came for a Kindle after `when`."""
    with transaction() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM messages WHERE device = ? AND created > ?",
            (device_id, when),
        ).fetchone()
    return int(row["n"])


def mark_delivered(message_ids: list[str], when: int) -> None:
    """The Kindle holds these messages."""
    with transaction() as conn:
        conn.executemany(
            "UPDATE messages SET delivered = ? WHERE number = ? AND delivered IS NULL",
            [(when, int(one.removeprefix("m-"))) for one in message_ids if one.startswith("m-")],
        )


def delete_message(message_id: str) -> None:
    """Remove a message; the Kindle drops it with its next answer."""
    with transaction() as conn:
        conn.execute("DELETE FROM messages WHERE number = ?", (int(message_id.removeprefix("m-")),))


# --- phone logins ----------------------------------------------------------------------------


def new_session(device_id: str, when: int) -> str:
    """Log a phone in to a Kindle's settings; returns the token for its cookie."""
    token = secrets.token_urlsafe(24)
    with transaction() as conn:
        conn.execute("INSERT INTO sessions VALUES (?, ?, ?)", (sha256(token), device_id, when))
    return token


def session_device(token: str, when: int) -> str | None:
    """The Kindle this phone is logged in to. A visit keeps the login alive."""
    with transaction() as conn:
        conn.execute("DELETE FROM sessions WHERE used < ?", (when - SESSION_S,))
        row = conn.execute(
            "SELECT device, used FROM sessions WHERE token_sha256 = ?", (sha256(token),)
        ).fetchone()
        if row and when - row["used"] > 3600:
            conn.execute(
                "UPDATE sessions SET used = ? WHERE token_sha256 = ?", (when, sha256(token))
            )
    return row["device"] if row else None


def end_sessions(device_id: str) -> None:
    """Log out every phone of a Kindle."""
    with transaction() as conn:
        conn.execute("DELETE FROM sessions WHERE device = ?", (device_id,))


# --- care ------------------------------------------------------------------------------------


def back_up(today: datetime.date) -> None:
    """Write today's consistent copy to `backups/`; one file per weekday."""
    _refuse_a_lost_database()
    folder = config.settings.var / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / f"jana-weekday-{today:%u}.db"
    partial = target.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    source = sqlite3.connect(config.settings.var / "server.db", timeout=10)
    copy = sqlite3.connect(partial)
    try:
        source.backup(copy)
        copy.close()
        partial.replace(target)
    finally:
        copy.close()
        source.close()
        partial.unlink(missing_ok=True)  # on a full disk it would take the last room


def copied_lately() -> bool:
    """Whether the hourly copy works, which takes a database to read and room on the disk."""
    copies = (config.settings.var / "backups").glob("*.db")
    return any(time.time() - one.stat().st_mtime < COPY_LATE_S for one in copies)
