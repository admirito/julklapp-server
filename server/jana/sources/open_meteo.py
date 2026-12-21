"""The weather forecast, and a search for towns, from Open-Meteo (https://open-meteo.com), free
for private use and without a key."""

import datetime
import typing
import zoneinfo

from jana import models, regions
from jana.sources import fetch

URL = "https://api.open-meteo.com/v1/forecast"
TOWNS_URL = "https://geocoding-api.open-meteo.com/v1/search"
NAME = "Open-Meteo"

#: The weather codes of the World Meteorological Organization that the service uses.
SKIES: dict[int, models.Sky] = {
    0: "clear",
    1: "clear",
    2: "partly",
    3: "cloudy",
    45: "fog",
    48: "fog",
    **dict.fromkeys((51, 53, 55), "drizzle"),
    **dict.fromkeys((61, 63, 80, 81), "rain"),
    **dict.fromkeys((65, 82), "heavy_rain"),
    **dict.fromkeys((56, 57, 66, 67), "ice"),
    **dict.fromkeys((71, 73, 75, 77, 85, 86), "snow"),
    **dict.fromkeys((95, 96, 99), "thunder"),
}


class _Hourly(typing.TypedDict):
    """No chance of rain: it comes from another model than the weather code, and the two contradict
    each other."""

    time: list[str]
    temperature_2m: list[float | None]
    apparent_temperature: list[float | None]
    weather_code: list[int | None]
    is_day: list[int]
    wind_gusts_10m: list[float | None]


class _Daily(typing.TypedDict):
    time: list[str]
    temperature_2m_min: list[float]
    temperature_2m_max: list[float]
    sunrise: list[str]
    sunset: list[str]


class _Answer(typing.TypedDict):
    hourly: _Hourly
    daily: _Daily


class _Town(typing.TypedDict, total=False):
    name: str
    admin1: str
    country_code: str
    latitude: float
    longitude: float
    timezone: str


_cache = fetch.Cache[models.Forecast](NAME, fresh_s=900, keep_s=6 * 3600)


def forecast(address: models.Address) -> fetch.Fetched[models.Forecast]:
    """The forecast for an address, at most 15 minutes old while the service answers. It gets the
    position to about a kilometer, which is all it needs."""
    lat, lon = round(address.lat, 2), round(address.lon, 2)
    return _cache.get(f"{lat},{lon}", lambda: _fetch(lat, lon, address.tz))


def _fetch(lat: float, lon: float, tz: str) -> models.Forecast:
    params = {
        "latitude": lat,
        "longitude": lon,
        "timezone": tz,
        "forecast_days": 7,
        "hourly": ",".join(key for key in _Hourly.__annotations__ if key != "time"),
        "daily": ",".join(key for key in _Daily.__annotations__ if key != "time"),
    }
    answer = typing.cast(_Answer, fetch.get_json(URL, params))
    zone = zoneinfo.ZoneInfo(tz)

    def local(text: str) -> datetime.datetime:
        return datetime.datetime.fromisoformat(text).replace(tzinfo=zone)

    # The last hours of the week can be empty; they are left out.
    hourly, daily = answer["hourly"], answer["daily"]
    hours = [
        models.Hour(
            start=local(start),
            temperature=temperature,
            feels_like=feels_like if feels_like is not None else temperature,
            sky=SKIES.get(code or 0, "cloudy"),
            is_day=bool(is_day),
            gusts=gusts or 0,
        )
        for start, temperature, feels_like, code, is_day, gusts in zip(
            hourly["time"],
            hourly["temperature_2m"],
            hourly["apparent_temperature"],
            hourly["weather_code"],
            hourly["is_day"],
            hourly["wind_gusts_10m"],
            strict=True,
        )
        if temperature is not None and code is not None
    ]
    days = [
        models.Day(
            date=datetime.date.fromisoformat(day),
            low=daily["temperature_2m_min"][i],
            high=daily["temperature_2m_max"][i],
            sunrise=local(daily["sunrise"][i]),
            sunset=local(daily["sunset"][i]),
        )
        for i, day in enumerate(daily["time"])
        if hours and local(f"{day}T21:00") <= hours[-1].start
    ]
    return models.Forecast(hours=hours, days=days)


def find_towns(name: str) -> list[models.Match]:
    """The towns with such a name, for when the address search does not answer."""
    answer = typing.cast(
        dict[str, list[_Town]],
        fetch.get_json(TOWNS_URL, {"name": name, "count": 20, "language": "de"}, fetch.SEARCH_S),
    )
    return [
        models.Match(
            name=one["name"],
            towns=[one["name"]],
            is_town=True,
            address=models.Address(
                label=", ".join(part for part in (one["name"], one.get("admin1")) if part),
                city=one["name"],
                lat=one["latitude"],
                lon=one["longitude"],
                tz=one["timezone"],
                region=regions.code(one["country_code"], one.get("admin1", "")),
            ),
        )
        for one in answer.get("results", [])
        if one.get("country_code") in ("DE", "CH")
    ]
