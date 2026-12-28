"""The offline card pack: turns the data in `content/` into pictures and an index.

`content/pack.json` names the offline dashboards and the version of the pack. Each dashboard has a
folder with any number of JSON files, and each file is a list of cards of the types below. New
cards need no change of the code; see content/README.md.
"""

import collections
import collections.abc
import concurrent.futures
import datetime
import hashlib
import itertools
import json
import pathlib
import typing

import pydantic

from jana import config, models, puzzles
from jana.drawing import canvas, cards, jana_cards

CONTENT = config.PACKAGE.parent / "content"

#: The order of the cards comes from this word and their ids. Another word gives another order; this
#: one was picked among many, because it begins with a good mix of cards.
SHUFFLE = "Julklapp 2129"

type InBoth = typing.Annotated[dict[models.Lang, str], pydantic.Field(min_length=2)]
type FileName = typing.Annotated[str, pydantic.Field(pattern=r"^[\w-]+\.(jpg|png)$")]


# --- the content -----------------------------------------------------------------------------


class _Card(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")

    #: Never used again for another card.
    id: str = pydantic.Field(pattern=r"^[A-Za-z0-9-]+$")
    #: A word for what it is about; cards of one kind keep apart.
    kind: str
    #: The same in a card and its translation.
    pair: str | None = None
    #: 3 is loved, 2 is good, 1 is a calm filler.
    strength: typing.Literal[1, 2, 3]
    #: Whether it also belongs to Jana's mix.
    mix: bool
    #: Its day of the year such as "12-24", or a name from `Contents.moving_days`.
    date: str | None = None
    #: The small line at its bottom. It names the license where that asks for it.
    source: str
    license: typing.Literal["own", "public domain", "CC0", "CC BY 4.0", "CC BY-SA 4.0"]

    @property
    def idea(self) -> str:
        """The name that a card shares with its translation."""
        return self.pair or self.id


class Short(_Card):
    """A few sentences in very large letters."""

    type: typing.Literal["short"]
    lang: models.Lang
    #: The small line at the top.
    label: str
    text: str


class Talk(_Card):
    """A question without an answer, for people to talk about."""

    type: typing.Literal["talk"]
    lang: models.Lang
    label: str
    text: str


class Story(_Card):
    """A text with a title. A long one gets several pages."""

    type: typing.Literal["story"]
    lang: models.Lang
    label: str
    title: str
    text: str


class Verse(_Card):
    """Persian verse or prose with its translation."""

    type: typing.Literal["verse"]
    lang: models.Lang
    label: str
    #: One line for each half of a verse.
    original: str
    title: str = ""
    text: str


class Question(_Card):
    """A question; its answer is the next page. Both may have a picture."""

    type: typing.Literal["qa"]
    lang: models.Lang
    label: str
    question: str
    answer: str
    file: FileName | None = None
    #: The picture of the answer, when it is another one.
    answer_file: FileName | None = None


class Picture(_Card):
    """A painting, print or photo."""

    type: typing.Literal["picture"]
    lang: typing.Literal["any"]
    file: FileName
    title: InBoth
    #: The artist and the year, or nothing if nobody knows them.
    by: str = ""
    caption: InBoth | None = None


class Chess(_Card):
    """A mate puzzle in the form of the Lichess database; the answer is the next page."""

    type: typing.Literal["chess"]
    lang: typing.Literal["any"]
    fen: str
    #: The opponent's first move, then the solution.
    moves: list[str]
    mate_in: int = pydantic.Field(ge=2)


type Card = typing.Annotated[
    Short | Talk | Story | Verse | Question | Picture | Chess, pydantic.Field(discriminator="type")
]
CARD: pydantic.TypeAdapter[Card] = pydantic.TypeAdapter(Card)
_CARDS: pydantic.TypeAdapter[list[Card]] = pydantic.TypeAdapter(list[Card])


class Dashboard(pydantic.BaseModel):
    """An offline dashboard, as the Kindle's menu shows it."""

    id: str = pydantic.Field(pattern=r"^[a-z0-9-]+$")
    name: InBoth
    #: It has no folder of its own, but the cards of all others that belong to the mix.
    mix: bool = False


class Contents(pydantic.BaseModel):
    """`content/pack.json`."""

    #: Grows with every change of the content, or Kindles do not fetch it.
    version: int
    #: In menu order. The first one is what a new Kindle shows.
    dashboards: list[Dashboard]
    #: The days of feasts that move, for as many years as somebody has worked out.
    moving_days: dict[str, list[datetime.date]] = {}

    def dates(self, card: Card) -> list[str]:
        """The days of a card as the index has them."""
        if card.date is None:
            return []
        if card.date in self.moving_days:
            return [str(day) for day in self.moving_days[card.date]]
        datetime.date.fromisoformat(f"2028-{card.date}")  # raises if there is no such day
        return [card.date]


# --- the order -------------------------------------------------------------------------------


def _chance(name: str) -> float:
    """A number from 0 to 1 that belongs to a name for good."""
    digest = hashlib.sha256(f"{SHUFFLE} {name}".encode()).digest()
    return int.from_bytes(digest[:8]) / 2**64


def shuffled(found: list[Card], *evenly: collections.abc.Callable[[Card], object]) -> list[Card]:
    """The cards in an order that looks like chance but is even: those with the same value of the
    first function come at equal distances, among them those with the same value of the second one,
    and so on. A few more cards slip in between and leave the others nearly where they were."""
    if not evenly:
        return sorted(found, key=lambda card: _chance(card.idea))
    groups: dict[object, list[Card]] = collections.defaultdict(list)
    for card in found:
        groups[evenly[0](card)].append(card)
    placed = []
    for value, group in groups.items():
        start = _chance(str(value))
        for number, card in enumerate(shuffled(group, *evenly[1:])):
            placed.append(((number + start) / len(group), card))
    placed.sort(key=lambda one: one[0])
    return [card for _, card in placed]


# --- the pack --------------------------------------------------------------------------------


class Entry(pydantic.BaseModel):
    """One picture in a dashboard of `index.json` (CONTRACT.md 4)."""

    id: str
    dashboard: str
    lang: models.Lang
    file: str
    #: The card that must follow: an answer, or the next page of a story.
    next: str | None
    dates: list[str]


def draw(card: Card, images: pathlib.Path) -> dict[models.Lang, list[cards.Page]]:
    """The pages of a card in each of its languages."""

    def path(name: str | None) -> pathlib.Path | None:
        return images / name if name else None

    match card:
        case Short():
            return {card.lang: cards.short(card.label, card.text, card.source)}
        case Talk():
            return {card.lang: cards.talk(card.label, card.text, card.lang)}
        case Story():
            return {card.lang: cards.story(card.label, card.title, card.text, card.source)}
        case Verse():
            pages = cards.verse(card.label, card.original, card.title, card.text, card.source)
            return {card.lang: pages}
        case Question():
            pages = cards.qa(
                card.label, card.question, card.answer, card.source, card.lang,
                path(card.file), path(card.answer_file),
            )  # fmt: skip
            return {card.lang: pages}
        case Picture():
            return {
                lang: cards.picture(
                    images / card.file,
                    card.title[lang],
                    card.by,
                    card.caption[lang] if card.caption else "",
                    card.source,
                )
                for lang in models.LANGS
            }
        case Chess():
            solved = puzzles.solve_chess(card.fen, card.moves)
            return {
                lang: cards.chess(solved, card.mate_in, card.source, lang) for lang in models.LANGS
            }


def _save(page: cards.Page, target: pathlib.Path) -> str:
    """Write a page into a file that is named by its content; returns the name."""
    png = canvas.png(page)
    name = f"{hashlib.sha256(png).hexdigest()}.png"
    (target / name).write_bytes(png)
    return name


def _draw_into(
    card: Card, images: pathlib.Path, target: pathlib.Path
) -> dict[models.Lang, list[str]]:
    """Draw a card and save its pages; returns the names of the files."""
    try:
        drawn = draw(card, images)
    except (OSError, ValueError) as error:
        raise ValueError(f"{card.id}: {error}") from None
    return {lang: [_save(page, target) for page in pages] for lang, pages in drawn.items()}


def read(contents: Contents) -> dict[str, list[Card]]:
    """The cards in the folder of each dashboard."""
    found = {}
    for dashboard in contents.dashboards:
        if not dashboard.mix:
            files = sorted((CONTENT / dashboard.id).glob("*.json"))
            found[dashboard.id] = [
                card for file in files for card in _CARDS.validate_json(file.read_bytes())
            ]
    ids = collections.Counter(card.id for mine in found.values() for card in mine)
    if twice := [card_id for card_id, times in ids.items() if times > 1]:
        raise ValueError(f"used twice: {twice}")
    return found


def entries(
    contents: Contents,
    content: dict[str, list[Card]],
    files: dict[str, dict[models.Lang, list[str]]],
) -> list[Entry]:
    """The index: every dashboard with its cards in their order. `files` are those of each card."""
    home = {card.id: name for name, mine in content.items() for card in mine}
    everything = [card for mine in content.values() for card in mine]
    result = []
    for dashboard, lang in itertools.product(contents.dashboards, models.LANGS):
        mine = [
            card
            for card in everything
            if lang in files[card.id]
            and (card.mix if dashboard.mix else home[card.id] == dashboard.id)
        ]
        order = shuffled(
            mine, lambda card: card.strength, lambda card: home[card.id], lambda card: card.kind
        )
        for card in order:
            pages = files[card.id][lang]
            stem = card.id if card.lang == lang else f"{card.id}-{lang}"
            names = [stem, *(f"{stem}-{page}" for page in range(2, len(pages) + 1))]
            for name, following, file in zip(names, [*names[1:], None], pages, strict=True):
                result.append(
                    Entry(
                        id=name,
                        dashboard=dashboard.id,
                        lang=lang,
                        file=file,
                        next=following,
                        dates=contents.dates(card),
                    )
                )
    return result


def build(out: pathlib.Path) -> str:
    """Write `cards/`, `icon.png` and the gift card of each gift Kindle into `out`; returns a line
    about the result."""
    contents = Contents.model_validate_json((CONTENT / "pack.json").read_bytes())
    content = read(contents)
    target = out / "cards"
    target.mkdir(parents=True, exist_ok=True)
    for old in target.iterdir():
        old.unlink()

    with concurrent.futures.ProcessPoolExecutor() as pool:
        running = {
            card.id: pool.submit(_draw_into, card, CONTENT / name / "images", target)
            for name, mine in content.items()
            for card in mine
        }
        files = {card_id: one.result() for card_id, one in running.items()}
    special = {
        name: {lang: _save(page(lang), target) for lang in models.LANGS}
        for name, page in (("farewell", jana_cards.farewell), ("charge", jana_cards.charge))
    }

    index = {
        "version": contents.version,
        "dashboards": [dashboard.model_dump(exclude={"mix"}) for dashboard in contents.dashboards],
        "special": special,
    }
    lines = [entry.model_dump_json() for entry in entries(contents, content, files)]
    start = json.dumps(index, ensure_ascii=False, indent=1).removesuffix("\n}")
    (target / "index.json").write_text(start + ',\n "cards": [\n' + ",\n".join(lines) + "\n]}\n")
    (out / "icon.png").write_bytes(canvas.small_png(jana_cards.library_icon()))
    gift = jana_cards.gift_card()
    (out / "sleep-original.png").write_bytes(canvas.png(gift))
    (out / "sleep-zweitschrift.png").write_bytes(canvas.png(jana_cards.stamped(gift)))
    pictures = list(target.glob("*.png"))
    size = sum(file.stat().st_size for file in pictures)
    return f"card pack {contents.version}: {len(pictures)} pictures, {size // 10**6} MB, in {out}"
