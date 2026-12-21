"""A pretend Kindle: polls, checks and downloads exactly like the real one. The tests use it, and
it also runs by hand against the server at JANA_PUBLIC_URL (or --url):

uv run python -m tests.kindle --state FILE [--battery] [--lang en] [--out DIR]
"""

import argparse
import base64
import collections.abc
import hashlib
import json
import pathlib
import secrets
import subprocess
import tempfile
import time
import typing
import urllib.request

from jana import config

type Json = dict[str, typing.Any]
#: (method, path, headers, body) to the answer's body.
type Send = collections.abc.Callable[[str, str, dict[str, str], bytes], bytes]


def verify(envelope: bytes, public_key: pathlib.Path) -> Json:
    """The payload, if the `openssl` command line accepts its signature."""
    parts = json.loads(envelope)
    with tempfile.TemporaryDirectory() as folder:
        payload, signature = pathlib.Path(folder, "payload"), pathlib.Path(folder, "sig")
        payload.write_bytes(base64.b64decode(parts["payload"]))
        signature.write_bytes(base64.b64decode(parts["sig"]))
        subprocess.run(
            ["openssl", "dgst", "-sha256", "-verify", public_key, "-signature", signature, payload],
            check=True,
            capture_output=True,
        )
        answer: Json = json.loads(payload.read_bytes())
    return answer


class Kindle:
    """One Kindle with its identity and everything it has stored."""

    def __init__(self, send: Send, public_key: pathlib.Path, stored: Json | None = None) -> None:
        self.send = send
        self.public_key = public_key
        self.stored: Json = stored or {
            "device": "d-" + secrets.token_hex(6),
            "token": secrets.token_hex(16),
            "messages": "",
            "list": [],
            "read": [],
        }
        self.pictures: dict[str, bytes] = {}
        #: Fields added to the next polls, to pretend anything.
        self.extra: Json = {}

    @property
    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.stored['token']}"}

    def register(self, password: str) -> None:
        """What the installer does."""
        login = base64.b64encode(f"admin:{password}".encode()).decode()
        token_sha256 = hashlib.sha256(self.stored["token"].encode()).hexdigest()
        body = {"device": self.stored["device"], "token_sha256": token_sha256}
        headers = {"Authorization": f"Basic {login}"}
        self.send("POST", "/v1/register", headers, json.dumps(body).encode())

    def poll(self, *, battery: bool = False, download: bool = True) -> Json:
        """One poll with its checks and downloads."""
        nonce = secrets.token_hex(16)
        request = {
            "v": 1,
            "device": self.stored["device"],
            "nonce": nonce,
            "app": 1,
            "pack": 1,
            "koreader": "v2026.07.1",
            "clock": int(time.time()),
            "lang": "de",
            "power": {"source": "battery" if battery else "mains", "battery": 80},
            "battery_interval_s": 1800,
            "showing": "page",
            "state": {"page": "online", "last_ok": 0, "fails": 0, "bad_sigs": 0},
            "have": {"pages": list(self.pictures), "messages": self.stored["messages"]},
            "read": self.stored["read"],
        } | self.extra
        envelope = self.send("POST", "/v1/poll", self._auth, json.dumps(request).encode())
        answer = verify(envelope, self.public_key)
        assert (answer["v"], answer["type"]) == (1, "poll")
        assert (answer["device"], answer["nonce"]) == (self.stored["device"], nonce)
        self.stored["messages"] = answer["messages"]["rev"]
        self.stored["list"] = answer["messages"].get("list", self.stored["list"])
        if download:
            self.download(answer)
        return answer

    def download(self, answer: Json) -> None:
        """Fetch the pictures the answer names and this Kindle does not have."""
        for page in answer["pages"]:
            for picture in (page, page.get("battery")):
                if picture and picture["sha256"] not in self.pictures:
                    path = f"/v1/picture/{picture['sha256']}"
                    png = self.send("GET", path, self._auth, b"")
                    assert hashlib.sha256(png).hexdigest() == picture["sha256"]
                    assert len(png) == picture["bytes"]
                    self.pictures[picture["sha256"]] = png


def _over_http(url: str) -> Send:
    def send(method: str, path: str, headers: dict[str, str], body: bytes) -> bytes:
        request = urllib.request.Request(
            url + path, data=body or None, headers=headers, method=method
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            content: bytes = response.read()
        return content

    return send


def main() -> None:
    """Poll once, print the answer, and write its pages to a folder."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=config.settings.public_url)
    parser.add_argument("--state", type=pathlib.Path, required=True)
    parser.add_argument("--battery", action="store_true")
    parser.add_argument("--lang", choices=("de", "en"), default="de")
    parser.add_argument("--out", type=pathlib.Path)
    args = parser.parse_args()
    stored = json.loads(args.state.read_text()) if args.state.exists() else None
    kindle = Kindle(_over_http(args.url), config.settings.keys / "server-pub.pem", stored)
    if stored is None:
        kindle.register((config.settings.keys / "admin-password").read_text().strip())
    kindle.extra = {"lang": args.lang}
    answer = kindle.poll(battery=args.battery)
    print(json.dumps(answer, indent=1, ensure_ascii=False))
    args.state.write_text(json.dumps(kindle.stored))
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        for page in answer["pages"]:
            (args.out / f"{page['kind']}.png").write_bytes(kindle.pictures[page["sha256"]])
            if "battery" in page:
                png = kindle.pictures[page["battery"]["sha256"]]
                (args.out / f"{page['kind']}-battery.png").write_bytes(png)


if __name__ == "__main__":
    main()
