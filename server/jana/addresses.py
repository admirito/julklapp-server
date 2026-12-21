"""Finds the address that somebody types, the way people write it.

The searches of our sources are good at finding and bad at choosing: next to the right house they
give the same street in other towns, as if it were as good. So what they find is compared here with
the typed words. What lies in another town is not offered. When the house is not found, what is near
it is, and the town itself.
"""

import difflib
import itertools
import logging
import math
import re
import typing
import unicodedata

from jana import models, regions, sources

log = logging.getLogger(__name__)

#: How many results the phone shows. If the typed address is not among them, the last one is its
#: town.
SHOWN = 5
#: Two words are the same despite a typing mistake, from this likeness on.
ALIKE = 0.8
#: What explains this share of the typed letters is the typed address, together with what explains
#: nearly as much as the best one.
EXACT, AS_GOOD = 0.9, 0.02
#: For a town less is enough, as with "Zürich" and "Zürich-Altstetten".
SAME_TOWN = 0.45
#: Meters to the next town, and between two entries for the same house.
NEXT_TOWN_M, SAME_HOUSE_M = 10_000, 300
#: What people write around a town, and what the searches know instead.
CLEANER = {
    r"\b(schweiz|suisse|svizzera|switzerland|deutschland|germany|kanton \w+)\b": " ",
    r"\b(CH|D)-(?=\d)": " ",
}
#: Short forms, and the long ones that swisstopo knows.
LONG_FORMS = {
    r"str\.|straße|str\b": "strasse ",
    r"\bav\.": "Avenue",
    r"\bch\.": "Chemin",
    r"\brte\b\.?": "Route",
    r"\bpl\.": "Place",
    r"\bbd\b\.?": "Boulevard",
    r"\bp\.za\b": "Piazza",
    r"\bsankt\b": "St.",
}
#: More words that have several spellings. In "strasse" a letter is often missing. "HB" is a
#: station, but behind "Bremen" it is the state.
SAME_WORDS = {
    r"[ -]*(st?ra?|sta|tra|star)s+e\b": "str ",
    r"\bhbf\b|(?<!bremen )(?<!bremen \()\bhb\b": "hauptbahnhof",
    r"\b[dl]['’]": "",
    r"\bbhf\b": "bahnhof",
    r"\bsaint\b": "st",
    r"\b(sainte|santa|sta)\b": "ste",
    r"\b(\d+) ([a-z])(?![a-z.])": r"\1\2",
}


class Found(typing.NamedTuple):
    """What the search found, the best first."""

    addresses: list[models.Address]
    #: The text that says what these are, or "" if the typed address is among them.
    remark: str


def find(text: str) -> Found:
    """The typed address, or what is near it."""
    typed = _Typed(text)
    if not typed.words and not typed.numbers:
        return Found([], "error_nothing_found")
    matches: list[models.Match] = []
    towns: list[models.Match] = []
    failed = down = False
    try:
        matches = typed.possible(sources.transit.find_addresses(typed.text))
        if typed.town and not typed.fitting(matches):
            towns = typed.possible(sources.transit.find_towns(typed.town))
    except Exception as error:
        log.warning("the address search of %s failed: %r", sources.transit.NAME, error)
        failed = down = True
    if typed.maybe_swiss(matches + towns):
        try:
            houses = sources.swiss_addresses.find_addresses(_replace(LONG_FORMS, typed.text))
            matches = typed.possible(houses) + matches
        except Exception as error:
            log.warning("the search of %s failed: %r", sources.swiss_addresses.NAME, error)
            failed = True

    exact = typed.fitting(matches)
    if not exact:
        # People write the village, where the search names only the municipality.
        for match, town in itertools.product(matches, typed.best(towns)):
            if match.address.city == town.address.city:
                match.towns.append(town.name)
        exact = typed.fitting(matches)
    if exact and exact[0].is_town:
        exact = [match for match in exact if match.is_town]
    elif not typed.has_town and len({match.address.city for match in exact}) > SHOWN:
        return Found([], "error_nothing_found")  # a street that many towns have
    if exact:
        return _found(exact[:SHOWN], "")
    if down and typed.town:
        try:
            towns = typed.possible(sources.weather.find_towns(typed.town))
        except Exception as error:
            log.warning("the search for towns failed too: %r", error)
    towns = typed.best(towns) if down else typed.fitting(towns, at_least=0)
    near = typed.near(matches + towns)[: SHOWN - 1] or typed.next_town(matches, towns)
    found = [*near, *towns][:SHOWN]
    if failed:
        return _found(found, "error_search_part" if found else "error_search")
    return _found(found, "address_near" if found else "error_nothing_found")


def _found(matches: list[models.Match], remark: str) -> Found:
    return Found([match.address for match in matches], remark)


# --- comparing -------------------------------------------------------------------------------


class _Typed:
    """What somebody typed, and how well an address fits it."""

    def __init__(self, text: str) -> None:
        self.text = " ".join(_replace(CLEANER, text).split()).strip(" ,")
        words = _words(self.text)
        self.words = [word for word in words if word.isalpha()]
        self.numbers = [word for word in words if not word.isalpha()]
        names = [name.strip() for name in re.split(r",|\b\d+ ?[a-zA-Z]?\b", self.text)]
        names = [name for name in names if any(map(str.isalpha, name))]
        after_postcode = re.search(r"\b(\d{4,5}) +([^\d,]+)", self.text)
        #: How the code of its state or canton begins, going by the length of the postcode or by
        #: "Wald AR". "SH" is in both countries.
        self.region = ""
        code = words[-1].upper() if words else ""
        if any(re.fullmatch(r"\d{5}", number) for number in self.numbers):
            self.region = "DE"
        elif after_postcode:
            self.region = "CH"
        elif {f"CH-{code}", f"DE-{code}"} & regions.NAMES.keys():
            self.region = f"..-{code}"
        #: Whether the town can be told from the rest.
        self.has_town = len(names) > 1 or bool(after_postcode)
        #: The part of the text with the town, "" if there is only a postcode.
        self.town = names[-1] if names else ""
        if not self.has_town:
            self.town = ([""] + [word for word in self.town.split() if len(word) > 2])[-1]
        if after_postcode:
            self.town = after_postcode[2].strip()
        elif re.search(r"\b\d{4,5}$", self.text) and len(self.numbers) > 1:
            self.town = ""
        elif re.search(r"\d ?[a-zA-Z]?$", self.text) and names:
            self.town = names[0]

    def possible(self, matches: list[models.Match]) -> list[models.Match]:
        """Those in the typed canton or country, or without a known one."""
        return [one for one in matches if re.match(self.region, one.address.region or self.region)]

    def best(self, matches: list[models.Match]) -> list[models.Match]:
        """Those in the typed town, the best first, each only once. A town that only sounds like it
        gives way to the one that is written like it."""
        towns = [self._same_town(match) for match in matches]
        least = max(SAME_TOWN, max(towns, default=0) - AS_GOOD)
        kept = [match for match, same in zip(matches, towns, strict=True) if same >= least]
        return _once(sorted(kept, key=lambda one: (self._score(one), one.is_town), reverse=True))

    def fitting(self, matches: list[models.Match], at_least: float = EXACT) -> list[models.Match]:
        """The best one, if it fits well enough, and those that fit as well: towns can share their
        name."""
        best = self.best(matches)
        least = max(at_least, self._score(best[0]) - AS_GOOD) if best else 0
        return [match for match in best if self._score(match) >= least]

    def near(self, matches: list[models.Match]) -> list[models.Match]:
        """Those that have more in common with the typed text than the town."""
        return [
            match
            for match in self.best(matches)
            if _share(self.words, _words(match.name) + _towns(match))
            > _share(self.words, _towns(match))
        ]

    def next_town(
        self, matches: list[models.Match], towns: list[models.Match]
    ) -> list[models.Match]:
        """The house of exactly this name, if there is only one and it is close to the typed town:
        some lie just outside of the town that is in their address."""
        typed = {*self.words, *self.numbers}
        houses = _once(
            [
                one
                for one in matches
                if self.numbers[:1] == _numbers(one) and typed >= {*_words(one.name)}
            ]
        )
        close = [one for one in houses for town in towns if _within(NEXT_TOWN_M, one, town)]
        return close[:1] if len(houses) == 1 else []

    def maybe_swiss(self, matches: list[models.Match]) -> bool:
        """Whether the address can be in Switzerland: not with a German postcode, and not in a town
        that is known only in Germany."""
        known = [match for match in matches if self._same_town(match) == 1]
        swiss = any(match.address.tz == "Europe/Zurich" for match in known)
        return self.region == "CH" or (self.region != "DE" and (swiss or not known))

    def _same_town(self, match: models.Match) -> float:
        """From 0 to 1: how well its town is the typed one."""
        if _postcode(match) in self.numbers:
            return 1
        towns = _towns(match)
        if self.has_town:
            return _share([word for word in _words(self.town) if word.isalpha()], towns)
        if self._score(match) >= EXACT:
            return 1
        return max((_share([word], towns) for word in self.words if len(word) > 2), default=0)

    def _score(self, match: models.Match) -> float:
        """The share of the typed letters that an address explains, less what differs."""
        # Some streets have a name in two languages: "Zentralstrasse / Rue Centrale".
        names = [
            [word for word in _words(name) if word.isalpha()] for name in match.name.split(" / ")
        ]
        numbers = _numbers(match)
        score = _share(self.words, [*itertools.chain(*names), *_towns(match)])
        # What nobody typed, such as the first word of "Alte Dorfstrasse". A town can go without
        # the words behind its name: "Halle (Saale)", "Wil SG".
        score -= 0.35 * (
            1 - max(_share(name[:1] if match.is_town else name, self.words) for name in names)
        )
        if numbers and numbers[0] not in self.numbers:
            score -= 0.05 + (_apart(numbers[0], self.numbers[0]) if self.numbers else 0)
        postcode = _postcode(match)
        for number in self.numbers:
            if number not in (*numbers, postcode):
                # It can be the postcode that the source does not know.
                score -= 0.05 if len(number) > 3 and not postcode else 0.15
        return score


def _replace(spellings: dict[str, str], text: str) -> str:
    for written, known in spellings.items():
        text = re.sub(written, known, text, flags=re.IGNORECASE)
    return text


def _words(text: str) -> list[str]:
    """The words and numbers in simple letters, with one spelling for each: "Dorf-Straße 5 a" and
    "dorfstr. 5A" are both "dorfstr" and "5a"."""
    text = _replace(LONG_FORMS, text).lower()
    for letter, simple in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(letter, simple)
    text = "".join(
        char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char)
    )
    return re.findall(r"[a-z]+|\d+[a-z]?(?:\.\d+)?[a-z]?", _replace(SAME_WORDS, text))


def _numbers(match: models.Match) -> list[str]:
    """Its house number, if it has one."""
    return [word for word in _words(match.name) if not word.isalpha()]


def _towns(match: models.Match) -> list[str]:
    """The words of its towns, and the short name of its canton."""
    canton = (match.address.region or "")[3:].lower()
    return [canton, *(word for town in match.towns for word in _words(town))]


def _share(words: list[str], others: list[str]) -> float:
    """The share of `words` that are among the others. Long ones count more, and the "am" or "ZH" of
    a town only enough to tell it from another one."""
    letters = {word: len(word) if len(word) > 2 else 0.5 for word in words}
    best = {word: max((_alike(word, other) for other in others), default=0) for word in letters}
    return sum(letters[word] * best[word] for word in letters) / max(0.5, sum(letters.values()))


def _alike(one: str, other: str) -> float:
    """1 for the same word, less with a typing mistake, 0 for another one. A single letter stands
    for a word, as in "Frankfurt a. M."."""
    if one == other or (len(one) == 1 and other.startswith(one)):
        return 1
    likeness = difflib.SequenceMatcher(None, one, other).ratio()
    return likeness if likeness >= ALIKE else 0


def _apart(one: str, other: str) -> float:
    """A little for each number between two houses, so the nearest comes first."""
    first, second = (int(re.findall(r"\d+", number)[0]) for number in (one, other))
    return min(abs(first - second), 900) / 10_000


def _within(meters: int, one: models.Match, other: models.Match) -> bool:
    """Whether two places are so close to each other."""
    north = one.address.lat - other.address.lat
    east = (one.address.lon - other.address.lon) * math.cos(math.radians(one.address.lat))
    return math.hypot(north, east) * 111_195 <= meters


def _postcode(match: models.Match) -> str:
    found = re.search(r"(?:^|, )(\d{4,5}) [^,]+$", match.address.label)
    return found[1] if found else ""


def _once(matches: list[models.Match]) -> list[models.Match]:
    """Both sources know many houses, and one of them knows some twice."""
    kept: list[models.Match] = []
    for match in matches:
        if not any(
            match.address.label == one.address.label
            or (_words(match.name) == _words(one.name) and _within(SAME_HOUSE_M, match, one))
            for one in kept
        ):
            kept.append(match)
    return kept
