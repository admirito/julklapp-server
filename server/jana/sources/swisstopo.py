"""The official addresses of Switzerland from swisstopo, the federal office of topography
(https://docs.geo.admin.ch), without a key. It knows every house, also those that are named after a
farm or a hamlet, which is how most homes in hilly regions are named."""

import re
import typing

from jana import models, regions
from jana.sources import fetch

URL = "https://api3.geo.admin.ch/rest/services/api/SearchServer"
NAME = "swisstopo"
#: The search takes no more words than this.
MAX_WORDS = 10


class _Attributes(typing.TypedDict):
    """A house: "Bahnhofstrasse 1 <b>4600 Olten</b>", and the same in simple letters with its
    municipality and canton: "bahnhofstrasse 1 4600 olten 2581 olten ch so"."""

    label: str
    detail: str
    lat: float
    lon: float


class _Result(typing.TypedDict):
    attrs: _Attributes


def find_addresses(text: str) -> list[models.Match]:
    """Houses in Switzerland that match a typed text."""
    text = text.replace("ß", "ss")
    params = {
        "type": "locations",
        "origins": "address",
        "searchText": " ".join(text.split()[:MAX_WORDS]),
        "limit": 50,
        "sr": 4326,
    }
    answer = typing.cast(dict[str, list[_Result]], fetch.get_json(URL, params, fetch.SEARCH_S))
    return fetch.read_each(NAME, answer["results"], _match)


def _match(result: _Result) -> models.Match:
    house = result["attrs"]
    label = re.fullmatch(r"(.+?) <b>(\d{4}) (.+)</b>", house["label"])
    detail = re.search(r" \d{4} .+? \d+ (.+) ch (\w\w)$", house["detail"])
    if not label or not detail:
        raise ValueError("not a house in Switzerland")
    name, postcode, town = label.groups()
    name = name.removesuffix(" #")  # a house without a number
    region = f"CH-{detail[2].upper()}"
    return models.Match(
        name=name,
        towns=[town, detail[1]],
        address=models.Address(
            label=f"{name}, {postcode} {town}",
            city=town,
            lat=house["lat"],
            lon=house["lon"],
            tz="Europe/Zurich",
            region=region if region in regions.NAMES else None,
        ),
    )
