"""What the forecast means for somebody who wants to go out, in plain words."""

import collections
import datetime
import itertools

from jana import models, texts

#: From harmless to bad. A day or a few hours together show the worst of these.
WET: tuple[models.Sky, ...] = ("drizzle", "rain", "heavy_rain", "snow", "thunder", "ice")
#: From one wet hour to the next. A shorter break does not end a rainy stretch.
BREAK_HOURS = 3
#: Gusts worth a warning, in km/h: from here they break twigs off trees.
STORMY = 62
#: A day with more wet hours than this has "a lot of rain".
SOME_HOURS = 4


def sky(hours: list[models.Hour]) -> models.Sky:
    """One sky for several hours: the worst wet one, else the most common."""
    skies = [hour.sky for hour in hours]
    wet = [one for one in skies if one in WET]
    return max(wet, key=WET.index) if wet else collections.Counter(skies).most_common(1)[0][0]


def day_word(hours: list[models.Hour], lang: models.Lang) -> str:
    """A day in a word or two, such as "some rain"."""
    worst = sky(hours)
    if max(hour.gusts for hour in hours) >= STORMY:
        word = "stormy"
    elif worst in ("snow", "ice", "thunder"):
        word = worst
    else:
        wet = sum(hour.sky in WET for hour in hours)
        word = "dry" if not wet else "some_rain" if wet <= SOME_HOURS else "much_rain"
    return texts.t(f"day_{word}", lang)


def steady(hours: list[models.Hour]) -> list[models.Hour]:
    """The hours without short dry breaks in the rain. The sentence and the pictures of the hours
    are both made from this, so they agree."""
    hours = [hour.model_copy() for hour in hours]
    wet = [i for i, hour in enumerate(hours) if hour.sky in WET]
    for before, after in itertools.pairwise(wet):
        if after - before <= BREAK_HOURS:
            for hour in hours[before + 1 : after]:
                hour.sky = hours[before].sky
    return hours


def sentence(hours: list[models.Hour], now: datetime.datetime, lang: models.Lang) -> str:
    """The next hours in one sentence: a storm, or when it rains. It wants `steady` hours."""
    strongest = max(hours, key=lambda hour: hour.gusts)
    if strongest.gusts >= STORMY:
        time = _day_time(strongest, now, lang)
        return texts.t("stormy", lang, n=round(strongest.gusts), time=time)
    wet = [hour.sky in WET for hour in hours]
    if True not in wet:
        return texts.t("dry", lang)
    first = wet.index(True)
    what = "snow" if hours[first].sky == "snow" else "rain"
    if first > 0:
        return texts.t(f"{what}_from", lang, time=_day_time(hours[first], now, lang))
    if False not in wet:
        return texts.t(f"{what}_all_day", lang)
    end = wet.index(False)
    key = f"{what}_until_again" if True in wet[end:] else f"{what}_until"
    return texts.t(key, lang, time=_day_time(hours[end], now, lang))


def _day_time(hour: models.Hour, now: datetime.datetime, lang: models.Lang) -> str:
    """Such as "about 17:00", "midnight" or "about 8:00 tomorrow"."""
    if hour.start.hour == 0:
        return texts.t("midnight", lang)
    key = "around_tomorrow" if hour.start.date() > now.date() else "around"
    return texts.t(key, lang, h=hour.start.hour)
