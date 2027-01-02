"""Release-pinned food identity queries on the existing read-only catalog.

The query facade separates culinary names and search routing from factual
claims. It never caches a preview's authority or changes its trust state;
every underlying read retains the catalog's own authorization checks.
"""
from tabetai.knowledge.db_schema import fold, normalize

_FOOD = {"dish_variant", "dish_family", "beverage", "ingredient"}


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

def _preferred_refs(refs):
    return sorted(refs, key=lambda row: (row["tier"] != "search_only", row["ordinal"], row["id"]))


class FoodRepository:
    """One selected release for an operation; exact, folded and typed reads.

    The catalog remains the sole owner of database identity, SQL, provenance
    and authorization. Do not turn a market search route into a food identity.
    """

    def __init__(self, catalog=None):
        self._catalog = catalog

    @property
    def catalog(self):
        if self._catalog is None:
            self._catalog = _catalog()
        return self._catalog

    def resolve_identity(self, term, *, folded=True):
        """All exact canonical candidates; market defaults are never identity evidence.

        References preserve the original names-only vs search-only evidence. If no
        normalized name matches, an explicitly requested folded search may expand
        candidates using the existing CJK comparison. IDs can also be referenced
        directly when no name matches, without overriding an ambiguous name.
        """
        if not isinstance(term, str) or not term.strip() or len(term) > 4096:
            return []
        catalog = self.catalog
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

    def display_label(self, canonical_id, language, *, term=None):
        """Stored preferred label, its actual language, fallback and source ref.

        The reader's language is not the input/menu language. A same-language
        regional fallback is disclosed; Chinese script/region labels are distinct.
        """
        from tabetai.knowledge.language import canonical_locale
        requested = canonical_locale(language)
        rows = _preferred_refs(self.catalog.by_canonical(canonical_id))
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

    def names_of(self, term):
        """Search words for a unique identity, Japanese first, never a first-hit guess."""
        catalog = self.catalog
        hits = self.resolve_identity(term)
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

    def exact_label(self, term, kind, language, *, allow_ref_id=False):
        """Unique whole label; exclusion may also name an explicit typed ref ID.

        A ref ID opts into its own exact stored label, not an inferred alias or
        another canonical identity's translation. Ordinary text lookup remains
        collision-aware and never treats a search synonym as an exact label.
        """
        catalog = self.catalog
        if allow_ref_id and isinstance(term, str) and term.startswith(kind + ":"):
            ref = catalog.by_ref(term)
            if ref and ref["id"] == term and ref["tier"] == "names_only" and _kind(ref) == kind:
                return ref["payload"]["labels"].get(language)
            return None
        matches = self.resolve_identity(term, folded=False)
        if len(matches) != 1:
            return None
        rows = [ref for ref in catalog.by_canonical(matches[0]["id"]) if _kind(ref) == kind]
        candidates = {ref["payload"]["labels"].get(language) for ref in rows
                      if normalize(term) in {normalize(name) for name in ref["payload"]["labels"].values() if name}}
        candidates.discard(None)
        return next(iter(candidates)) if len(candidates) == 1 else None

    def lexical_matches(self, terms, *, folded=False):
        """Original lexical ref IDs as source provenance, not resolved identities."""
        return {term: sorted({row["id"] for row in rows if row["tier"] == "names_only"})
                for term, rows in self._lookup_terms(terms, folded=folded).items()}

    def _lookup_terms(self, terms, *, folded=False):
        return {term: self.catalog.lookup(term, folded=folded) for term in dict.fromkeys(terms)}

    def reference_examples(self, entity_id, term, market):
        """The pinned catalog alone decides whether an exact example is allowed."""
        return self.catalog.reference_examples(entity_id, term, market)

    def claims(self, *, subject=None, predicate=None, object_id=None, market, as_of, limit=24):
        """Return a bounded batch of current, reviewed, release-pinned evidence."""
        return self.catalog.claims(subject=subject, predicate=predicate, object_id=object_id,
                                   market=market, as_of=as_of, limit=limit)

    def context_claims(self, market, as_of, *, predicates=("contextual_affinity", "seasonal_window"),
                       month=None, region_ids=(), year=None, limit=24):
        """Select scoped candidate claims; pure context evaluation owns applicability."""
        return self.catalog.context_claims(market, as_of, predicates=predicates, month=month,
                                   region_ids=region_ids, year=year, limit=limit)

    def provisional_context_claims(self, market, as_of, *, predicates=("contextual_affinity", "seasonal_window", "associated_with_place"),
                                   month=None, region_ids=(), year=None, limit=24):
        """Separate bounded, non-authoritative context; never a reviewed claim."""
        return self.catalog.provisional_context_claims(market, as_of, predicates=predicates, month=month,
                                   region_ids=region_ids, year=year, limit=limit)

    def trends(self, market, as_of, *, region_id=None, limit=12):
        """Dated observations, never a claim of actual restaurant popularity."""
        return self.catalog.trends(market, as_of, region_id=region_id, limit=limit)
