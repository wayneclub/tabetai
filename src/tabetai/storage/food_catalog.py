"""Local retrieval for recommendation. Draft vocabulary never supplies food facts."""
from functools import lru_cache
import json
from pathlib import Path

from tabetai.storage.food_index import FoodIndex, fold, normalize

ROOT = Path(__file__).resolve().parents[1] / "knowledge"
_FOOD = ("dish_variant", "dish_family", "beverage", "ingredient")


def _read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _entities():
    names = _read("food_names.json")
    if names["status"] != "names_only":
        raise ValueError("Expected lexical food data")
    return names["entities"]


@lru_cache(maxsize=1)
def food_catalog():
    """(traits by category, category by normalized name, place evidence). Never loads the dish names."""
    features = {key: frozenset(tags) for key, (_, tags) in _read("categories.json").items()}
    return features, _read("category_names.json"), _read("place_evidence.json")


def _every_name(item):
    return [name for language in item["labels"]
            for name in (item["labels"][language], *item["aliases"].get(language, ())) if name]


def cuisine_endings():
    """Cuisine by what a Japanese dish name ends in."""
    return {normalize(word): key for key, words in _read("dish_cuisines.json").items() for word in words}


def names_of(term):
    """Every name of the food, Japanese first, and how many of them are Japanese. Empty when it is not listed."""
    foods = [(key, item) for key, item in _entities().items() if key.split(":")[0] in _FOOD]
    hits = next((hits for form in (normalize, fold) if (wanted := form(term)) and
                 (hits := [food for food in foods if any(form(name) == wanted for name in _every_name(food[1]))])), None)
    if not hits:
        return [], 0
    _, item = min(hits, key=lambda hit: _FOOD.index(hit[0].split(":")[0]))
    japanese = [name for name in (item["labels"].get("ja"), *item["aliases"].get("ja", ())) if name]
    return list(dict.fromkeys((*japanese, *_every_name(item)))), len(japanese)


def _names(*kinds, languages=None):
    return {name for key, item in _entities().items() if key.split(":")[0] in kinds
            for language in languages or item["labels"]
            for name in [item["labels"].get(language), *item["aliases"].get(language, ())] if name}


def dish_names():
    """Every packaged dish name and alias, without beverages or ingredients."""
    return _names("dish_family", "dish_variant")


def drink_names():
    """Every packaged beverage name and alias."""
    return _names("beverage")


def dish_entities():
    """(key, labels, every name) of each dish and beverage, dishes first. An ingredient is not an order."""
    order = ("dish_variant", "dish_family", "beverage")
    foods = [(key, item) for key, item in _entities().items() if key.split(":")[0] in order]
    for key, item in sorted(foods, key=lambda food: order.index(food[0].split(":")[0])):
        yield key, item["labels"], _every_name(item)


def ingredient_names(*languages):
    """Names of the packaged ingredients, in Japanese unless told otherwise."""
    return _names("ingredient", languages=languages or ("ja",))


_LABELS = ("en", "ja", "ko", "zh-CN", "zh-TW")  # every draft entity states these, if only as unknown


def names_index(entities=None):
    """Names and IDs without any claim, for lookups where the draft sources are not installed."""
    records = []
    for key, item in (_entities() if entities is None else entities).items():
        languages = sorted({*_LABELS, *item["labels"], *item["aliases"]})  # the order a stored corpus has
        records.append({
            "id": key, "kind": key.split(":")[0], "review_status": "draft",
            "labels": {name: item["labels"].get(name) for name in languages if name in _LABELS or name in item["labels"]},
            "aliases": {name: item["aliases"].get(name, []) for name in languages}})
    return FoodIndex({"release": "names-only", "status": "draft"}, {"entity": records})


def entity_labels(key):
    return _entities()[key]["labels"]


def lexical_fallback(key, term):
    """Return a stored label and actual locale, never a generated translation."""
    item = _entities()[key]
    labels = item["labels"]
    query = normalize(term)
    for lang, label in sorted(labels.items()):
        if label and query in {normalize(name) for name in (label, *item["aliases"].get(lang, ())) if name}:
            return label, lang
    return next(((label, lang) for lang, label in sorted(labels.items()) if label), (None, None))


def exact_label(term, kind, language):
    """Use a unique canonical label for lexical search expansion, not a claim.

    Aliases are valid lookup candidates but may include narrower concepts
    (e.g. milk under dairy). A collision anywhere in the name index is
    intentionally left unresolved.
    """
    matches = lexical_matches((term,))[term]
    if len(matches) != 1 or not matches[0].startswith(kind + ":"):
        return None
    labels = entity_labels(matches[0])
    if normalize(term) not in {normalize(name) for name in labels.values() if name}:
        return None
    return labels.get(language)


def lexical_matches(terms):
    """Read all existing names into the v2 lookup without rewriting their IDs."""
    matches = {normalize(term): [] for term in terms}
    for key, item in _entities().items():
        for name in {normalize(word) for word in _every_name(item)} & matches.keys():
            matches[name].append(key)
    return {term: sorted(matches[normalize(term)]) for term in terms}
