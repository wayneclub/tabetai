"""Resolve one bundled lexical identity for the advisory-only domain matcher.

Repository access and failure policy belong to the application; the matching
rules consume only bounded, canonicalized values and never open a catalog.
"""
import sqlite3

from tabetai.domain.named_public_title import PublicTitleMatcher
from tabetai.knowledge.db_schema import CatalogError, normalize
from tabetai.storage.food_repository import FoodRepository

_TYPED_DISH = frozenset(("dish_variant", "dish_family", "beverage"))
_INGREDIENT = frozenset(("ingredient", "ingredient_variant"))


def public_title_matcher(names, requested=None):
    """Read exact lexical refs for one requested identity; abstain on collisions."""
    terms = tuple(t for t in names[:64] if isinstance(t, str) and 1 < len(t) <= 180)
    if not terms:
        return PublicTitleMatcher("", "ambiguous", ())
    word = requested if isinstance(requested, str) and requested.strip() else terms[0]
    literal = normalize(word)
    try:
        repo = FoodRepository()
        hits = repo.resolve_identity(word, folded=False)
        if len(hits) > 1:
            return PublicTitleMatcher(literal, "ambiguous", ())
        if not hits:
            return PublicTitleMatcher(literal, "literal", ())
        subject = hits[0]["id"]
        kinds = {ref["id"].partition(":")[0] for ref in repo.catalog.by_canonical(subject)
                 if ref["tier"] == "names_only"}
        if not kinds:
            return PublicTitleMatcher(literal, "literal", ())
        kind = "dish" if kinds <= _TYPED_DISH else "ingredient" if kinds <= _INGREDIENT else "ambiguous"
        # Only uniquely resolved, typed names-only labels are eligible. Market
        # search defaults and broader/narrower food relations do not qualify.
        labels = set()
        for term in dict.fromkeys(repo.names_of(subject)[0][:48]):
            if not isinstance(term, str) or not 1 < len(term) <= 180:
                continue
            resolved = repo.resolve_identity(term, folded=False)
            if (len(resolved) == 1 and resolved[0]["id"] == subject
                    and any(ref["evidence"] == "names_only" for ref in resolved[0]["matched_refs"])):
                labels.add(normalize(term))
        return PublicTitleMatcher(literal, kind, tuple(sorted(labels)))
    except (CatalogError, sqlite3.Error, OSError, ValueError):
        return PublicTitleMatcher(literal, "literal", ())
