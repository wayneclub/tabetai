"""Exact menu label localization; never infer a dish from search synonyms."""
import unicodedata

from tabetai.knowledge.language import canonical_locale


def exact_text(value):
    return unicodedata.normalize("NFC", value) if isinstance(value, str) else None


def _label_locale(locale):
    # These are the bundled languages, not a fallback between Chinese locales.
    return {"ja-JP": "ja", "ko-KR": "ko", "en-US": "en"}.get(locale, locale)


def locale_matches(actual, requested):
    """A specific locale satisfies its supported general-language request."""
    actual, requested = canonical_locale(actual), canonical_locale(requested)
    return actual != "und" and (actual == requested or _label_locale(actual) == requested)


def exact_food_label(text, source_locale, target_locale, catalog=None):
    """Translate only a complete core label with explicit locale and eligibility.

    The immutable registry includes every lexical reference in the collision
    gate, including unknown-locale search aliases. A names-only label, search
    alias, locale fallback or parent identity can never supply a menu label.
    """
    source = _label_locale(canonical_locale(source_locale))
    target = _label_locale(canonical_locale(target_locale))
    if source == "und" or target == "und":
        return None
    text = exact_text(text)
    if not text:
        return None
    # A locally composed preview can be internally consistent without any
    # editorial authority. Its own eligibility bits cannot authorize menu
    # translations. Only the installed trusted bundle may do that.
    if catalog is not None and getattr(catalog, "channel", None) != "bundled":
        return None
    from tabetai.knowledge.catalog import bundled_catalog
    trusted = bundled_catalog()
    if catalog is not None and catalog is not trusted:
        return None
    catalog = trusted
    matches = [row for row in catalog.lookup(text)
               if row["tier"] == "search_only" and exact_text(row["payload"]["labels"].get(source)) == text]
    if len(matches) != 1:
        return None
    match = matches[0]
    if not catalog.menu_eligible(match["id"], source):
        return None
    return match["payload"]["labels"].get(target)
