"""Indexed local food names and explicit display evidence; never culinary claims."""
from functools import lru_cache

from tabetai.knowledge.db_schema import normalize
from tabetai.storage.food_repository import FoodRepository, _catalog, _forms, _kind

_LABELS = ("en", "ja", "ko", "zh-CN", "zh-TW")


def resolve_identity(term, *, catalog=None, folded=True):
    return FoodRepository(catalog).resolve_identity(term, folded=folded)


def display_label(canonical_id, language, *, term=None, catalog=None):
    return FoodRepository(catalog).display_label(canonical_id, language, term=term)


@lru_cache(maxsize=1)
def food_catalog():
    """(traits by category, category by normalized name, place evidence)."""
    catalog = _catalog()
    features = {key: frozenset(tags) for key, (_, tags) in catalog.categories().items()}
    return features, catalog.category_names(), catalog.place_evidence()


def cuisine_endings():
    """Cuisine by what a Japanese dish name ends in."""
    return {normalize(word): key for key, words in _catalog().dish_cuisines().items() for word in words}


def names_of(term, *, catalog=None):
    return FoodRepository(catalog).names_of(term)


def _names(*kinds, languages=None, catalog=None):
    """Detection vocabulary only; occurrence does not attest identity or absence."""
    return {name for ref in _catalog(catalog).refs(tier="names_only", kinds=kinds)
            for locale, name, _ in _forms(ref) if languages is None or locale in languages}


def dish_names():
    return _names("dish_family", "dish_variant")


def drink_names():
    return _names("beverage")


def ingredient_names(*languages):
    return _names("ingredient", languages=languages or ("ja",))


def dish_entities(*, catalog=None):
    """Typed names-only references, not an inferred dish type for core concepts."""
    kinds = ("dish_variant", "dish_family", "beverage")
    rows = _catalog(catalog).refs(tier="names_only", kinds=kinds)
    for ref in sorted(rows, key=lambda row: (kinds.index(_kind(row)), row["ordinal"])):
        yield ref["id"], ref["payload"]["labels"], [name for _, name, _ in _forms(ref)]


def names_index(entities=None):
    """Explicit offline draft retrieval; do not bulk-read for ordinary lookup."""
    if entities is None:
        entities = _catalog().lexical_records()
    records = []
    for key, item in entities.items():
        languages = sorted({*_LABELS, *item["labels"], *item["aliases"]})
        records.append({
            "id": key, "kind": key.split(":")[0], "review_status": "draft",
            "labels": {name: item["labels"].get(name) for name in languages if name in _LABELS or name in item["labels"]},
            "aliases": {name: item["aliases"].get(name, []) for name in languages}})
    from tabetai.storage.food_index import FoodIndex
    return FoodIndex({"release": "names-only", "status": "draft"}, {"entity": records})


def entity_labels(key, *, catalog=None):
    """Original referenced labels; use display_label for canonical display."""
    ref = _catalog(catalog).by_ref(key)
    if ref is None:
        raise KeyError(key)
    return ref["payload"]["labels"]


def exact_label(term, kind, language, *, catalog=None, allow_ref_id=False):
    return FoodRepository(catalog).exact_label(term, kind, language, allow_ref_id=allow_ref_id)


def lexical_matches(terms, *, catalog=None, folded=False):
    return FoodRepository(catalog).lexical_matches(terms, folded=folded)
