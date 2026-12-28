"""The offline cards: what is drawn, in which order, and what the index says about it."""

import collections
import hashlib
import itertools
import json
import pathlib
import typing

import PIL.Image
import PIL.ImageChops
import pytest

from jana import pack, puzzles, releases
from jana.drawing import canvas, cards, typeset

NAMES = {"de": "Name", "en": "Name"}
ONE = {"kind": "thing", "strength": 2, "mix": True, "source": "us", "license": "own"}

#: One card of every type.
EVERY_TYPE: dict[str, list[dict[str, typing.Any]]] = {
    "stories": [
        {"id": "s-1", "type": "short", "lang": "de", "label": "Wort", "text": "Ein kurzer Satz."},
        {"id": "s-2", "type": "story", "lang": "en", "label": "Tale", "title": "Long",
         "text": "A long sentence. " * 100, "date": "12-24", "mix": False},
        {"id": "s-3", "type": "verse", "lang": "de", "label": "Saadi", "text": "Alle Menschen",
         "original": "بنی آدم اعضای یکدیگرند\nکه در آفرینش ز یک گوهرند", "date": "nowruz"},
        {"id": "s-5", "type": "talk", "lang": "en", "label": "For the table", "text": "And you?"},
    ],
    "puzzles": [
        {"id": "p-1", "type": "qa", "lang": "en", "label": "Riddle", "question": "What?",
         "answer": "That.", "file": "dots.png"},
        {"id": "p-2", "type": "chess", "lang": "any", "fen": "6k1/5ppp/8/8/8/8/1R6/R5K1 b - - 0 1",
         "moves": ["g8h8", "a1a7", "h8g8", "b2b8"], "mate_in": 2, "mix": False},
    ],
    "pictures": [
        {"id": "i-1", "type": "picture", "lang": "any", "file": "dots.png",
         "title": {"de": "Punkte", "en": "Dots"}, "caption": {"de": "Viele.", "en": "Many."}},
    ],
}  # fmt: skip


def _write(folder: pathlib.Path, content: dict[str, list[dict[str, typing.Any]]]) -> None:
    for name, mine in content.items():
        (folder / name / "images").mkdir(parents=True, exist_ok=True)
        PIL.Image.linear_gradient("L").save(folder / name / "images" / "dots.png")
        (folder / name / "cards.json").write_text(json.dumps([ONE | card for card in mine]))
    described = {
        "version": 7,
        "dashboards": [{"id": "mix", "name": NAMES, "mix": True}]
        + [{"id": name, "name": NAMES} for name in content],
        "moving_days": {"nowruz": ["2027-03-21", "2028-03-20"]},
    }
    (folder / "pack.json").write_text(json.dumps(described))


@pytest.fixture
def content(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    """A folder with a small content."""
    folder = tmp_path / "content"
    _write(folder, EVERY_TYPE)
    monkeypatch.setattr(pack, "CONTENT", folder)
    return folder


def _built(out: pathlib.Path) -> dict[str, typing.Any]:
    pack.build(out)
    index: dict[str, typing.Any] = json.loads((out / "cards" / "index.json").read_text())
    return index


def test_the_pack_is_complete(content: pathlib.Path, tmp_path: pathlib.Path) -> None:
    index = _built(tmp_path)
    files = {file.name for file in (tmp_path / "cards").iterdir()} - {"index.json"}
    assert files == releases.Index.model_validate(index).pictures()
    for name in files:
        data = (tmp_path / "cards" / name).read_bytes()
        assert name == hashlib.sha256(data).hexdigest() + ".png"
        with PIL.Image.open(tmp_path / "cards" / name) as image:
            assert (image.mode, image.size) == ("L", (1264, 1680))
    assert index["version"] == 7
    assert [dashboard["id"] for dashboard in index["dashboards"]] == ["mix", *EVERY_TYPE]
    assert (tmp_path / "icon.png").exists()


def test_only_the_zweitschrift_has_a_stamp_on_its_gift_card(
    content: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    pack.build(tmp_path)
    with (
        PIL.Image.open(tmp_path / "sleep-original.png") as original,
        PIL.Image.open(tmp_path / "sleep-zweitschrift.png") as stamped,
    ):
        box = PIL.ImageChops.difference(original, stamped).getbbox()
    assert box
    assert box[1] > 300 and box[3] < 720  # below the title and above the words


def test_the_index_says_what_belongs_together(
    content: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    entries = _built(tmp_path)["cards"]
    shown: dict[tuple[str, str], list[str]] = collections.defaultdict(list)
    for entry in entries:
        shown[entry["dashboard"], entry["lang"]].append(entry["id"])
    assert shown["puzzles", "de"] == ["p-2-de", "p-2-de-2"]
    assert sorted(shown["puzzles", "en"]) == ["p-1", "p-1-2", "p-2-en", "p-2-en-2"]
    assert sorted(shown["mix", "de"]) == ["i-1-de", "s-1", "s-3"]
    assert sorted(shown["mix", "en"]) == ["i-1-en", "p-1", "p-1-2", "s-5"]
    for before, entry in itertools.pairwise(entries):
        if before["next"]:
            assert before["next"] == entry["id"]  # an answer follows its question at once
    dates = {entry["id"]: entry["dates"] for entry in entries}
    assert dates["s-2"] == dates["s-2-2"] == ["12-24"]
    assert dates["s-3"] == ["2027-03-21", "2028-03-20"]
    assert dates["s-1"] == []


def test_a_new_card_brings_only_its_own_pictures(
    content: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    before = releases.Index.model_validate(_built(tmp_path)).pictures()
    new = {"id": "s-4", "type": "short", "lang": "de", "label": "Neu", "text": "Noch einer."}
    _write(content, EVERY_TYPE | {"stories": [*EVERY_TYPE["stories"], new]})
    after = releases.Index.model_validate(_built(tmp_path)).pictures()
    assert before < after
    assert len(after - before) == 1


@pytest.mark.parametrize(
    ("wrong", "why"),
    [
        ({"id": "s-1"}, "used twice"),
        ({"text": "word " * 400}, "x-1: too long"),
        ({"text": "\N{CUNEIFORM SIGN A}"}, "x-1: no font"),
        ({"date": "02-30"}, "day"),
        ({"date": "easter"}, "Invalid"),
        ({"license": "unknown"}, "license"),
        ({"file": "x.png"}, "file"),
    ],
)
def test_a_mistake_stops_the_build(
    content: pathlib.Path, tmp_path: pathlib.Path, wrong: dict[str, str], why: str
) -> None:
    card = {"id": "x-1", "type": "short", "lang": "de", "label": "Neu", "text": "Gut."} | wrong
    _write(content, EVERY_TYPE | {"stories": [*EVERY_TYPE["stories"], card]})
    with pytest.raises(ValueError, match=why):
        pack.build(tmp_path)


# --- the order -------------------------------------------------------------------------------


def _many(count: int, first: int = 0) -> list[pack.Card]:
    """Cards of which a quarter is loved and a half are places."""
    return [
        pack.Short(
            id=f"c-{number}", type="short", lang="de", label="", text="", mix=True, source="",
            license="own", strength=3 if number % 4 == 0 else 2,
            kind="place" if number % 8 < 4 else f"kind-{number % 5}",
        )
        for number in range(first, first + count)
    ]  # fmt: skip


def _order(found: list[pack.Card]) -> list[pack.Card]:
    return pack.shuffled(found, lambda card: card.strength, lambda card: card.kind)


def test_loved_cards_come_at_equal_distances() -> None:
    order = _order(_many(200))
    assert order != _many(200)
    loved = [place for place, card in enumerate(order) if card.strength == 3]
    assert {b - a for a, b in itertools.pairwise(loved)} <= {3, 4, 5}


def test_new_cards_leave_the_others_nearly_in_place() -> None:
    before = [card.id for card in _order(_many(200))]
    after = [card.id for card in _order(_many(210)) if card.id in before]
    moved = [abs(after.index(name) - place) for place, name in enumerate(before)]
    assert sum(moved) / len(moved) < 6


# --- the cards of this Kindle ----------------------------------------------------------------


@pytest.mark.skipif(
    not (pack.CONTENT / "pack.json").exists(), reason="the public copy of the code has no cards"
)
def test_the_content_is_in_order() -> None:
    contents = pack.Contents.model_validate_json((pack.CONTENT / "pack.json").read_bytes())
    content = pack.read(contents)
    for name, mine in content.items():
        used = set()
        for card in mine:
            assert card.source, card.id
            contents.dates(card)
            if card.license.startswith("CC BY"):
                assert card.license in card.source, card.id
            if isinstance(card, pack.Short | pack.Story):
                # Whoever reads this word waits for an answer, and these cards have none.
                assert not {"frage", "question"} & set(card.label.lower().split()), card.id
            if isinstance(card, pack.Picture | pack.Question):
                used |= {card.file, getattr(card, "answer_file", None)} - {None}
        there = {file.name for file in (pack.CONTENT / name / "images").glob("*")}
        assert used == there, name
        pairs = collections.Counter(card.pair for card in mine if card.pair)
        assert set(pairs.values()) <= {2}, name
        for lang in ("de", "en"):
            assert len([card for card in mine if card.lang in (lang, "any")]) > 50
    for feast, days in contents.moving_days.items():
        years = {day.year for day in days}
        assert set(range(2027, 2041)) <= years, feast


# --- drawing ---------------------------------------------------------------------------------


def test_persian_words_stand_where_they_belong() -> None:
    face = canvas.font(canvas.SANS, 40)
    runs = [text for text, _ in typeset._runs("Wiktionary: بنی آدم (a word)", face)]
    assert runs == ["Wiktionary:", " ", "بنی آدم", " ", "(a word)"]


def test_a_long_line_of_a_poem_goes_on_indented() -> None:
    def lines(line: str) -> list[str]:
        poem = "\n".join([line] * 4)
        box = (cards.TEXT_WIDTH, 1300)
        return typeset.fit(poem, canvas.SERIF, box, cards.LARGE, 1.36).lines

    assert lines("A shorter line of a poem") == ["A shorter line of a poem"] * 4
    first, rest, *others = lines("A line of a poem that is longer than the card")
    assert not first.startswith(typeset.INDENT)
    assert rest.startswith(typeset.INDENT)
    assert others == [first, rest] * 3


def test_nobody_takes_a_claim_for_a_fact(monkeypatch: pytest.MonkeyPatch) -> None:
    written: dict[str, int] = {}

    def write(pen: object, x: float, y: float, text: str, face: canvas.Font, *_: object) -> None:
        written.setdefault(text, round(face.size))  # the answer repeats the question, small

    monkeypatch.setattr(typeset, "write", write)
    cards.qa("True or false?", "Fish fly.", "False!", "us", "en")
    assert written["True or false?"] > written["Fish fly."] >= 56
    cards.qa("Riddle", "Who flies?", "A fish.", "us", "en")
    assert written["Riddle"] < written["Who flies?"]


def test_a_number_stays_with_what_it_counts() -> None:
    face = canvas.font(canvas.SERIF, 60)
    for text, together in (("about 12.5 meters", True), ("the year 1828 began", False)):
        (line,) = typeset.block(text, face, 2000, 1.4).lines
        assert ("\u00a0" in line) == together


def test_persian_prose_stands_in_the_middle() -> None:
    face = canvas.font(typeset.NASTALIQ, 60)
    ((right, _, width, _),) = cards._placed(["مشک آنست که ببوید"], face, 1000) or []
    assert right - width / 2 == cards.MIDDLE


def test_chess_moves() -> None:
    board = puzzles._board("r3k2r/8/8/3pP3/8/8/8/R3K2R")
    assert puzzles._play(board, "e1g1") == "0-0"
    assert (board["f1"], board["g1"], "h1" in board) == ("R", "K", False)
    assert puzzles._play(board, "e5d6") == "e5xd6"  # en passant
    assert "d5" not in board
    solved = puzzles.solve_chess("6k1/5ppp/8/8/8/8/8/R5K1 b - - 0 1", ["g8h8", "a1a8"])
    assert (solved.moves, solved.white_to_move) == (["1. ♖a1-a8#"], True)
