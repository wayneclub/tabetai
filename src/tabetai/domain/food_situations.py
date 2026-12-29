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


def in_japan(topic, prefecture=None):
    """Return (what the wish means, directions as search values), or (None, []) for words that are no wish.

    Every usual cuisine stays. At most two dishes that the prefecture is known for go before them.
    """
    data, key = _data()[0], identify(topic or "")
    wish = data["japan"]["wishes"].get(key)
    if not wish:
        return None, []
    known_for = [dish for dish in data["japan"]["local"].get(prefecture, ()) if key in dish["fits"]][:2]
    # A dish is a keyword: the best izakaya of Nagoya are not the ones known for 手羽先.
    local = [{"scope": "local", **({"keyword": dish["dish"]} if "dish" in dish else {"genre": dish["genre"]})}
             for dish in known_for]
    # A local soba shop answers "soba" too, but Hakata ramen does not replace other ramen.
    plain = {dish["genre"] for dish in local if "genre" in dish}
    usual = [{"genre": genre, "scope": "japan"} for genre in wish["genres"] if genre not in plain]
    return {"id": key, "scope": data["scope"], "confirm": data["situations"][key]["confirm"],
            **({"prefer": wish["prefer"]} if wish["prefer"] else {})}, local + usual
