"""Local retrieval for recommendation. Draft vocabulary never supplies food facts."""
from functools import lru_cache
import json
from pathlib import Path

from tabetai.storage.food_index import FoodIndex, normalize

ROOT = Path(__file__).resolve().parents[1] / "knowledge"


@lru_cache(maxsize=1)
def food_catalog():
    def read(name):
        return json.loads((ROOT / name).read_text(encoding="utf-8"))

    names = read("food_names.json")
    if names["status"] != "names_only":
        raise ValueError("Expected lexical food data")
    records = [{"id": key, "kind": key.split(":")[0], "review_status": "draft",
                "labels": item["labels"], "aliases": item["aliases"]}
               for key, item in names["entities"].items()]
    index = FoodIndex({"release": "lexical-v1", "status": "draft"}, {"entity": records})
    features, aliases, entity_categories = {}, {}, {}
    for key, (labels, tags) in read("categories.json").items():
        features[key] = frozenset(tags)
        for label in labels:
            token = normalize(label)
            if token in aliases and aliases[token] != key:
                raise ValueError("Ambiguous category label")
            aliases[token] = key
            for hit in index.resolve(label):
                if hit["kind"] in {"dish_family", "dish_variant", "venue_format"}:
                    entity_categories.setdefault(hit["id"], set()).add(key)
    # Bridge extra locale names only when the same entity maps unambiguously.
    for name in index.names:
        hits = index.resolve(name)
        if len(hits) == 1:
            found = entity_categories.get(hits[0]["id"], set())
            if len(found) == 1:
                aliases.setdefault(name, next(iter(found)))
    return features, aliases, read("place_evidence.json")


def _names(*kinds, languages=None):
    entities = json.loads((ROOT / "food_names.json").read_text(encoding="utf-8"))["entities"]
    return {name for key, item in entities.items() if key.split(":")[0] in kinds
            for language in languages or item["labels"]
            for name in [item["labels"].get(language), *item["aliases"].get(language, ())] if name}


def dish_names():
    """Every packaged dish name and alias, without beverages or ingredients."""
    return _names("dish_family", "dish_variant")


def drink_names():
    """Every packaged beverage name and alias."""
    return _names("beverage")


def ingredient_names(*languages):
    """Names of the packaged ingredients, in Japanese unless told otherwise."""
    return _names("ingredient", languages=languages or ("ja",))
