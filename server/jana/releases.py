"""Signed releases of the app and the offline cards, published by the giver.

`VAR/releases/` holds one JSON file per release (kind, version, sha256, bytes, sig) and the file
that it signs: the archive of an app, or the index of a card pack. The pictures that an index names
are there too, once for all packs. Every file except the JSON files is named by its sha256.

A release for one Kindle only has its JSON file in a folder with the id of that Kindle, such as
`VAR/releases/d-3f9c2a7b1e4d/app-7.json`. A server that does not know these folders offers it to
nobody.

They are signed on the giver's laptop with a key this server never sees; here they are only kept
and served.
"""

import collections.abc
import hashlib
import logging
import os
import pathlib
import re
import typing

import pydantic

from jana import config, models, signing

log = logging.getLogger(__name__)

type Kind = typing.Literal["app", "cards"]

#: What a release signs lies next to its JSON file, under the same name with this ending.
SIGNED: dict[Kind, str] = {"app": ".tar", "cards": ".index.json"}


class Offer(pydantic.BaseModel):
    """What the Kindle needs to fetch and check the signed file."""

    version: int
    sha256: str = pydantic.Field(pattern=r"^[0-9a-f]{64}$")
    bytes: int
    #: Base64 of the DER signature by the master key over the bytes of the file.
    sig: str


class Release(Offer):
    """One published release."""

    kind: Kind
    #: The id of the only Kindle that gets it; None is every Kindle. The folder says it.
    only: str | None = None


type Picture = typing.Annotated[str, pydantic.Field(pattern=r"^[0-9a-f]{64}\.png$")]


class _Entry(pydantic.BaseModel):
    file: Picture


class Index(pydantic.BaseModel):
    """The part of a card pack's index that says which pictures it needs (CONTRACT.md 4)."""

    version: int
    cards: list[_Entry]
    special: dict[str, dict[str, Picture]]

    def pictures(self) -> set[str]:
        """The names of all pictures."""
        special = {name for names in self.special.values() for name in names.values()}
        return special | {card.file for card in self.cards}


def _folder() -> pathlib.Path:
    return config.settings.var / "releases"


def published() -> list[Release]:
    """Every release whose signed file is here, the newest first."""
    found = []
    for file in (*_folder().glob("*.json"), *_folder().glob("d-*/*.json")):
        try:
            release = Release.model_validate_json(file.read_bytes())
            if file.parent != _folder():
                release.only = file.parent.name
        except (OSError, ValueError) as error:
            # A bad or unreadable file must never cost a Kindle its answer.
            log.warning("%s is no usable release: %r", file.name, error)
            continue
        if stored(release.sha256):
            found.append(release)
    return sorted(found, key=lambda release: release.version, reverse=True)


def stored(sha256: str) -> pathlib.Path | None:
    """The file with this hash: an app, an index, or a picture of a card."""
    path = _folder() / sha256
    return path if path.is_file() and os.access(path, os.R_OK) else None


def offers(device: models.Device) -> dict[Kind, Offer]:
    """The releases for this Kindle that are newer than what it runs, at most one per kind."""
    report = device.report
    installed: dict[Kind, int | None] = {"app": report.app, "cards": report.pack}
    offered: dict[Kind, Offer] = {}
    for release in published():
        version = installed[release.kind]
        refused = release.kind == "app" and release.version == report.refused_app
        newer = version is not None and release.version > version
        ours = release.only in (None, device.id)
        if newer and ours and not refused and release.kind not in offered:
            offered[release.kind] = Offer(**release.model_dump(exclude={"kind", "only"}))
    return offered


def _signed_files(
    description: pathlib.Path, release: Release, content: bytes
) -> collections.abc.Iterator[tuple[str, bytes]]:
    """The files of a release by their hashes. The signed one comes last: the others are there
    before anybody hears of them."""
    if release.kind == "cards":
        index = Index.model_validate_json(content)
        if index.version != release.version:
            raise ValueError(f"the index of {description.name} says version {index.version}")
        for name in sorted(index.pictures()):
            yield name.removesuffix(".png"), (description.parent / "cards" / name).read_bytes()
    yield release.sha256, content


def publish(description: pathlib.Path, only: str | None = None) -> Release:
    """Take over a release that `tools/release.sh` made, by its JSON file. With `only`, the id of a
    Kindle, nobody else is offered it."""
    if only is not None and not re.fullmatch(r"d-[0-9a-f]{12}", only):
        raise ValueError(f"{only!r} is not the id of a Kindle, such as d-3f9c2a7b1e4d")
    release = Release.model_validate_json(description.read_bytes())
    signed = description.with_suffix(SIGNED[release.kind])
    content = signed.read_bytes()
    if len(content) != release.bytes or hashlib.sha256(content).hexdigest() != release.sha256:
        raise ValueError(f"{signed} is not the file that {description.name} describes")
    signing.check_release(content, release.sig)
    _folder().mkdir(parents=True, exist_ok=True)
    for sha256, data in _signed_files(description, release, content):
        if hashlib.sha256(data).hexdigest() != sha256:
            raise ValueError(f"the picture {sha256}.png is damaged")
        if not stored(sha256):
            partial = _folder() / f"{sha256}.partial"
            partial.write_bytes(data)
            partial.replace(_folder() / sha256)
    offered_in = _folder() / only if only else _folder()
    offered_in.mkdir(exist_ok=True)
    (offered_in / f"{release.kind}-{release.version}.json").write_bytes(description.read_bytes())
    release.only = only
    return release
