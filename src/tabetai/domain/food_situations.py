"""Typical dishes for a wish such as "late at night". Never a fact about a restaurant."""
from functools import lru_cache


def _prepare(data):
    words = {word.casefold(): key for key, row in data["situations"].items() for word in (key, *row["words"])}
    return data, words


@lru_cache(maxsize=1)
def _bundled_data():
    from tabetai.knowledge.catalog import bundled_catalog
    return _prepare(bundled_catalog().situations())


def _data(catalog=None):
    return _bundled_data() if catalog is None else _prepare(catalog.situations())


def identify(text, *, catalog=None):
    """Return the wish that these words mean, or None."""
    return _data(catalog)[1].get(" ".join(text.casefold().split()))


def dishes(topic, market, *, catalog=None):
    """Return (what the wish means, dish ids with the best first), or (None, ()) where no list exists."""
    data, words = _data(catalog)
    key = words.get(" ".join((topic or "").casefold().split()))
    listed = data["markets"].get(market, {}).get(key, ())
    if not listed:
        return None, ()
    return {"id": key, "scope": data["scope"], "confirm": data["situations"][key]["confirm"]}, tuple(listed)


def in_japan(topic, prefecture=None, *, catalog=None):
    """Return (what the wish means, directions as search values), or (None, []) for words that are no wish.

    Every usual cuisine stays. At most two dishes that the prefecture is known for go before them.
    """
    data, words = _data(catalog)
    key = words.get(" ".join((topic or "").casefold().split()))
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
