"""Indexed local food names and explicit display evidence; never culinary claims."""
from functools import lru_cache

from tabetai.knowledge.db_schema import fold, normalize
from tabetai.storage.food_index import FoodIndex

_FOOD = {"dish_variant", "dish_family", "beverage", "ingredient"}
_LABELS = ("en", "ja", "ko", "zh-CN", "zh-TW")


def _catalog(catalog=None):
    if catalog is None:
        from tabetai.knowledge.catalog import bundled_catalog
        return bundled_catalog()
    return catalog


def _kind(ref):
    # Only imported names have an authored type. A core search concept is
    # not automatically a dish, ingredient or venue format.
    return ref["id"].split(":", 1)[0] if ref["tier"] == "names_only" else "search_concept"


def _forms(ref):
    """Yield the source role and actual tag of stored labels/aliases."""
    row = ref["payload"]
    for locale, name in row["labels"].items():
        if name:
            yield locale, name, "label"
    aliases = row["aliases"]
    if isinstance(aliases, list):
        for name in aliases:
            if name:
                yield "und", name, "alias"
    else:
        for locale, names in aliases.items():
            for name in names:
                if name:
                    yield locale, name, "alias"


def _refs(terms, catalog, *, folded=False):
    return {term: catalog.lookup(term, folded=folded) for term in dict.fromkeys(terms)}


def resolve_identity(term, *, catalog=None, folded=True):
    """All exact canonical candidates; market defaults are never identity evidence.

    References preserve the original names-only vs search-only evidence. If no
    normalized name matches, an explicitly requested folded search may expand
    candidates using the existing CJK comparison. IDs can also be referenced
    directly when no name matches, without overriding an ambiguous name.
    """
    if not isinstance(term, str) or not term.strip() or len(term) > 4096:
        return []
    catalog = _catalog(catalog)
    rows = catalog.lookup(term)
    match_form = normalize
    if not rows and folded:
        rows = catalog.lookup(term, folded=True)
        match_form = fold
    direct = False
    if not rows and (ref := catalog.by_ref(term)):
        rows, direct = [ref], True
    requested = match_form(term)
    grouped = {}
    for ref in rows:
        matched = ([{"text": ref["id"], "language": "und", "role": "id"}] if direct else
                   [{"text": name, "language": locale, "role": role}
                    for locale, name, role in _forms(ref) if match_form(name) == requested])
        if not matched:
            continue
        match = grouped.setdefault(ref["canonical_id"], {
            "id": ref["canonical_id"], "kind": _kind(ref), "evidence": ref["tier"], "matched_refs": []})
        if ref["tier"] == "search_only":
            match["evidence"] = "search_only"
        if match["kind"] == "search_concept" and ref["tier"] == "names_only":
            match["kind"] = _kind(ref)
        match["matched_refs"].append({"id": ref["id"], "evidence": ref["tier"], "matched_names": matched})
    return sorted(grouped.values(), key=lambda match: match["id"])


def _preferred_refs(refs):
    return sorted(refs, key=lambda row: (row["tier"] != "search_only", row["ordinal"], row["id"]))


def display_label(canonical_id, language, *, term=None, catalog=None):
    """Stored preferred label, its actual language, fallback and source ref.

    The reader's language is not the input/menu language. A same-language
    regional fallback is disclosed; Chinese script/region labels are distinct.
    """
    from tabetai.knowledge.language import canonical_locale
    requested = canonical_locale(language)
    rows = _preferred_refs(_catalog(catalog).by_canonical(canonical_id))
    base = requested.split("-")[0]
    wanted = [requested] if requested != "und" else []
    if base != "zh" and base != requested:
        wanted.append(base)

    def result(ref, locale, name):
        return {"name": name, "name_language": locale, "name_fallback": locale != requested or requested == "und",
                "name_source": {"ref_id": ref["id"], "evidence": ref["tier"]}}

    for locale in wanted:
        for ref in rows:
            if name := ref["payload"]["labels"].get(locale):
                return result(ref, locale, name)
    # Prefer an actual label corresponding to the query when there is no
    # requested-language label. The input's language is not guessed.
    if term:
        for ref in rows:
            labels = ref["payload"]["labels"]
            for locale, name, role in _forms(ref):
                if normalize(name) == normalize(term) and labels.get(locale):
                    return result(ref, locale, labels[locale])
    for ref in rows:
        if name := ref["payload"]["labels"].get("en"):
            return result(ref, "en", name)
    for ref in rows:
        for locale, name in sorted(ref["payload"]["labels"].items()):
            if name:
                return result(ref, locale, name)
    raise ValueError("Food identity has no stored label")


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
    """Search words for a unique identity, Japanese first, never a first-hit guess."""
    catalog = _catalog(catalog)
    hits = resolve_identity(term, catalog=catalog)
    if len(hits) != 1:
        return [], 0
    rows = _preferred_refs(catalog.by_canonical(hits[0]["id"]))
    lexical = [ref for ref in rows if _kind(ref) in _FOOD]
    # A core-only search concept has no typed food-kind declaration.
    if not lexical:
        return [], 0
    japanese = list(dict.fromkeys(name for ref in lexical for locale, name, _ in _forms(ref) if locale == "ja"))
    words = list(dict.fromkeys([*japanese, *(name for ref in lexical for _, name, _ in _forms(ref))]))
    return words, len(japanese)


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
    return FoodIndex({"release": "names-only", "status": "draft"}, {"entity": records})


def entity_labels(key, *, catalog=None):
    """Original referenced labels; use display_label for canonical display."""
    ref = _catalog(catalog).by_ref(key)
    if ref is None:
        raise KeyError(key)
    return ref["payload"]["labels"]


def exact_label(term, kind, language, *, catalog=None, allow_ref_id=False):
    """Unique whole label; exclusion may also name an explicit typed ref ID.

    A ref ID opts into its own exact stored label, not an inferred alias or
    another canonical identity's translation. Ordinary text lookup remains
    collision-aware and never treats a search synonym as an exact label.
    """
    catalog = _catalog(catalog)
    if allow_ref_id and isinstance(term, str) and term.startswith(kind + ":"):
        ref = catalog.by_ref(term)
        if ref and ref["id"] == term and ref["tier"] == "names_only" and _kind(ref) == kind:
            return ref["payload"]["labels"].get(language)
        return None
    matches = resolve_identity(term, catalog=catalog, folded=False)
    if len(matches) != 1:
        return None
    rows = [ref for ref in catalog.by_canonical(matches[0]["id"]) if _kind(ref) == kind]
    candidates = {ref["payload"]["labels"].get(language) for ref in rows
                  if normalize(term) in {normalize(name) for name in ref["payload"]["labels"].values() if name}}
    candidates.discard(None)
    return next(iter(candidates)) if len(candidates) == 1 else None


def lexical_matches(terms, *, catalog=None, folded=False):
    """Original lexical ref IDs as source provenance, not resolved identities."""
    return {term: sorted({row["id"] for row in rows if row["tier"] == "names_only"})
            for term, rows in _refs(terms, _catalog(catalog), folded=folded).items()}
