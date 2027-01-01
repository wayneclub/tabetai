"""Exact menu label localization; never infer a dish from search synonyms."""
import re
import unicodedata

_LOCALE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,3}")


def canonical_locale(value):
    """Preserve the requested region/script; only canonicalize tag casing."""
    if not isinstance(value, str) or not _LOCALE.fullmatch(value):
        return "und"
    language, *parts = value.split("-")
    return "-".join([language.lower(), *(part.title() if len(part) == 4 and part.isalpha()
                                        else part.upper() if len(part) == 2 and part.isalpha()
                                        else part.lower() for part in parts)])


def exact_text(value):
    return unicodedata.normalize("NFC", value) if isinstance(value, str) else None


def _label_locale(locale):
    # These are the bundled languages, not a fallback between Chinese locales.
    return {"ja-JP": "ja", "ko-KR": "ko", "en-US": "en"}.get(locale, locale)


def locale_matches(actual, requested):
    """A specific locale satisfies its supported general-language request."""
    actual, requested = canonical_locale(actual), canonical_locale(requested)
    return actual != "und" and (actual == requested or _label_locale(actual) == requested)


def exact_food_label(text, source_locale, target_locale, entities):
    """Translate only a complete, unambiguous language-tagged label.

    The vocabulary's labels describe names, not a restaurant's recipe. Its
    untagged search synonyms, parent labels, market defaults, generic glossary
    entries and draft facts are deliberately not translation evidence.
    """
    source = _label_locale(canonical_locale(source_locale))
    target = _label_locale(canonical_locale(target_locale))
    if source == "und" or target == "und":
        return None
    text = exact_text(text)
    if not text:
        return None
    matches = [row["labels"] for row in entities.values()
               if exact_text(row["labels"].get(source)) == text]
    if matches:
        return matches[0].get(target) if len(matches) == 1 else None
    return None
