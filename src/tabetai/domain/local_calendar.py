"""Public holidays are a reason to verify ordinary hours, never proof of closure."""

import json
from functools import lru_cache
from pathlib import Path

_DATA = Path(__file__).resolve().parents[1] / "knowledge"


@lru_cache(maxsize=2)
def _read(name):
    return json.loads((_DATA / name).read_text(encoding="utf-8"))


def destination_for(args):
    destination = getattr(args, "destination", None)
    if isinstance(destination, dict) and destination.get("market"):
        return destination
    return getattr(args, "resolved_market", None) or getattr(args, "market", None)


def market_of(args):
    """The country code of the search, or None when it is not known."""
    destination = destination_for(args)
    return destination["market"] if isinstance(destination, dict) else destination


def _location(location):
    if isinstance(location, dict):
        market = str(location.get("market") or "").upper()
        cities = _read("calendar-policy.json").get(market, {}).get("city_regions", {})
        city = str(location.get("city") or "").casefold()
        return market, str(location.get("subdivision") or cities.get(city, "")).upper()
    # Legacy Japanese providers do not supply a destination.
    return str(location or "JP").upper(), ""


def year_end(day, location):
    market, _ = _location(location)
    span = _read("calendar-policy.json").get(market, {}).get("year_end")
    return bool(span and (day.strftime("%m%d") >= span[0] or day.strftime("%m%d") <= span[1]))


def public_holiday(day, location):
    """Return None when no calendar covers this market and year."""
    market, region = _location(location)
    data = _read("public-holidays.json")["markets"].get(market)
    year = str(day.year)
    if not data or year not in data["national"]:
        return None
    local = data["regions"].get(region, {})
    dates = local.get(year, data["national"][year])
    return day.strftime("%m%d") in dates.split()
