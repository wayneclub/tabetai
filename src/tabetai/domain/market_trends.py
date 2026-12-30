"""Dishes on the rise in Taiwan, Korea and the US. A trend adds an idea: it never states a restaurant fact."""
from datetime import date, timedelta
from functools import lru_cache
import json
from pathlib import Path
from urllib.parse import urlencode

from tabetai.domain.food_trends import KEEP_DAYS

_FOLDER = Path(__file__).resolve().parents[1] / "knowledge"
MARKETS = ("TW", "KR", "US")
GROWN = 1.5        # Google searches of the last 13 weeks against the same weeks of last year
QUARTER = 13
PARTS = ((0, 4), (4, 8), (8, 13))
MAX_EMPTY = 1      # weeks without a number in the quarter: a rarely searched word jumps by chance


def growth(weeks):
    """(growth of the quarter, growth of its three parts), or None where the searches are too few to compare."""
    if len(weeks) < 52 + QUARTER:
        return None
    new, old = weeks[-QUARTER:], weeks[-QUARTER - 52:-52]
    if new.count(0) > MAX_EMPTY:
        return None
    # A dish that nobody searched a year ago has zeros there. One point a week keeps the ratio finite.
    ratio = lambda start, end: round(sum(new[start:end]) / max(sum(old[start:end]), end - start), 2)
    return ratio(0, QUARTER), [ratio(*part) for part in PARTS]


def _holds(row):
    """High over the quarter, still high in its last weeks, and not only there."""
    parts = row["parts"]
    return (len(parts) == len(PARTS) and all(0 <= part <= 100 for part in parts) and GROWN <= row["searches"] <= 100
            and parts[-1] >= GROWN and max(parts[:-1]) >= GROWN)


def adopt(market, measured, today):
    """`measured` is {dish: weekly numbers}. A fad that already fades and a single loud week both stay out."""
    trends = []
    for dish, weeks in measured.items():
        if found := growth(weeks):
            row = {"dish": dish, "searches": found[0], "parts": found[1]}
            if _holds(row):
                trends.append(row)
    return {"schema_version": 1, "market": market, "learned": today.isoformat(),
            "expires": (today + timedelta(days=KEEP_DAYS)).isoformat(),
            "trends": sorted(trends, key=lambda row: (-row["searches"], row["dish"]))}


@lru_cache(maxsize=1)
def watched():
    """{market: {dish: the wishes it suits}}: dishes that may rise and that a usual local list lacks."""
    return json.loads((_FOLDER / "food-watch.json").read_text(encoding="utf-8"))


def current(data, today):
    try:
        learned, expires = date.fromisoformat(data["learned"]), date.fromisoformat(data["expires"])
        if data["schema_version"] != 1 or data["market"] not in MARKETS or not learned <= today <= expires <= (
                learned + timedelta(days=KEEP_DAYS)):
            return []
        listed = watched()[data["market"]]  # The file may come from the network: only a listed word reaches the host.
        return [row for row in data["trends"][:30] if row["dish"] in listed and _holds(row)]
    except (KeyError, TypeError, ValueError, AttributeError):
        return []


def latest(market, files, today):
    """The rows of the last file learned for this market. A newer file without trends counts too."""
    usable = [data for data in files if isinstance(data, dict) and data.get("market") == market
              and isinstance(data.get("learned"), str) and data["learned"] <= today.isoformat()]
    return current(max(usable, key=lambda data: data["learned"]), today) if usable else []


@lru_cache(maxsize=4)
def bundled(market):
    try:
        return json.loads((_FOLDER / f"food-trends-{market.lower()}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def direction(row, market):
    link = {"geo": market, "cat": 71, "date": "today 5-y", "q": row["dish"]}
    return {"keyword": row["dish"], "search": row["dish"], "scope": "trend",
            "why": {"searches": row["searches"], "url": "https://trends.google.com/trends/explore?" + urlencode(link)}}


def join(wish, directions, trends, market):
    """Put the strongest rising dish that suits the wish after the city dishes. Nothing usual is dropped."""
    named = {row.get("search") for row in directions}
    row = next((row for row in trends if row["dish"] not in named
                and wish in watched()[market].get(row["dish"], ())), None)
    if not row:
        return directions
    city = sum(item["scope"] == "city" for item in directions)
    return [*directions[:city], direction(row, market), *directions[city:]]
