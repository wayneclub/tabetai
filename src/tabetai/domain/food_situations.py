"""Typical dishes for a wish such as "late at night". Never a fact about a restaurant."""
from functools import lru_cache
import json
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "knowledge/food-situations.json"


@lru_cache(maxsize=1)
def _data():
    data = json.loads(_PATH.read_text(encoding="utf-8"))
    words = {word.casefold(): key for key, row in data["situations"].items() for word in (key, *row["words"])}
    return data, words


def identify(text):
    """Return the wish that these words mean, or None."""
    return _data()[1].get(" ".join(text.casefold().split()))


def dishes(topic, market):
    """Return (what the wish means, dish ids with the best first), or (None, ()) where no list exists."""
    data, key = _data()[0], identify(topic or "")
    listed = data["markets"].get(market, {}).get(key, ())
    if not listed:
        return None, ()
    return {"id": key, "scope": data["scope"], "confirm": data["situations"][key]["confirm"]}, tuple(listed)
