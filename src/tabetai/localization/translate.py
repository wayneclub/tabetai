"""Three-layer localization: structured templates, agent batch translation
with a shared seed + local overlay cache, and a generic linter.

Why: Tabelog's localized pages are rough machine translation with no
proofreading (日比谷線 -> 日比穀線, 御徒町 -> 禦徒町, simplified leaks).
Correcting that with an ever-growing enumeration dictionary does not scale.

1. Structured fields (access / station / walk minutes) are parsed into
   route + station + exit + minutes and re-rendered from i18n templates.
   Proper nouns (place / station / line names) are never translated --
   日比谷 is already kanji; the corruption came from machine-translating
   it. Only generic script conversion (simplified -> traditional) and,
   as a last safety net, PLACE_I18N touch them.
2. Free text (course / dish / menu names, review titles) is translated
   by the user's own agent (an LLM) in ONE batch per recommend run --
   never by trusting Tabelog's machine translation. Correctness comes
   from that batch step, which SKILL.md makes mandatory before full
   cards are presented, so a first-time user is also correct; the cache
   only saves tokens on repeats. Cache layers: repo seed
   (seed_translations.json, generic vocabulary, read-only, ships with
   the skill so every install starts warm) with a local overlay on top
   (user's own Muse only, never pushed; local wins).
   `export-translations` dumps local additions in seed format so they
   can be contributed back to the repo and grow the shared seed.
3. A generic linter (kana residue, simplified characters, known
   machine-translation patterns, untranslated Japanese terms) flags
   anything suspicious instead of silently putting it on a card.
   DISH/FOOD/PILL dictionaries are a consistency glossary + offline
   fallback, not the correction engine.
"""

import hashlib
import re
import unicodedata
import json
import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from tabetai.localization.access import parse_access as parse_access
from tabetai.localization.access import place_label as place_label
from tabetai.localization.access import render_access as render_access
from tabetai.localization.access import render_station as render_station
from tabetai.localization.access import to_traditional as to_traditional
from tabetai.localization.i18n import (
    GLOSSARY,
    _japanese_prose,
    _translate_dish,
    _translate_text,
    to_simplified,
)
from tabetai.localization.kinds import known_kinds
from tabetai.localization.lint import lint_text as lint_text
from tabetai.localization.menu_language import (
    displayable,
    localized_prose,
    localized_source,
    without_readings,
)

# ------------------------------------------------- seed + local overlay
_seed_cache = None  # seed = glossary.json exact entries (single source)
_local_cache = None


def cache_path():
    return Path(os.environ.get(
        "TABETAI_TRANSLATION_CACHE",
        str(Path.home() / "workspace" / "tabetai-translations.json")))


def _load_seed():
    """Seed cache built from the single-source glossary: every install
    starts warm on common vocabulary; read-only at runtime."""
    global _seed_cache
    if _seed_cache is None:
        _seed_cache = {}
        for e in GLOSSARY:
            for lang in ("zh-TW", "en", "ko"):
                if e.get(lang):
                    _seed_cache.setdefault(lang, {})[e["source"]] = e[lang]
            if e.get("zh-TW"):
                _seed_cache.setdefault("zh-CN", {})[e["source"]] = to_simplified(e["zh-TW"])
    return _seed_cache


def _load_local():
    global _local_cache
    known = _local_cache  # reload_local may clear it meanwhile
    if known is None:
        try:
            known = json.loads(cache_path().read_text(encoding="utf-8"))
        except Exception:
            known = {}
        _local_cache = known
    return known


def reload_local():
    """Read the local additions again. Another command may have added some."""
    global _local_cache
    _local_cache = None


def _key(source, lang):
    return hashlib.sha1(f"{lang}\0{source}".encode("utf-8")).hexdigest()[:16]


_preserved = ContextVar("preserved_labels", default=frozenset())


@contextmanager
def preserve_labels(labels):
    """Keep host confirmations scoped to this render, even on failure."""
    token = _preserved.set(labels)
    try:
        yield
    finally:
        _preserved.reset(token)


def lookup(source, lang):
    """Local overlay wins over the read-only repo seed."""
    if not source:
        return None
    source = source.strip()
    if (lang, source) in _preserved.get():
        return source
    local = _load_local().get(lang, {})
    if source in local:
        return local[source]
    return _load_seed().get(lang, {}).get(source)


def translate_dish_cached(name, lang):
    """Seed/local cache first, dictionary glossary as offline fallback.
    A miss is NOT final: recommend() lists it for the agent's mandatory
    batch translation before full cards are presented."""
    if not name:
        return name
    return lookup(name, lang) or (name if displayable(name, lang) else _translate_dish(name, lang))


def translate_title_cached(title, lang):
    if not title:
        return title
    return lookup(title, lang) or (title if displayable(title, lang) or localized_prose(title, lang)
                                   else _translate_text(title, lang))


def translate_description_cached(text, lang):
    """A shop introduction in the reader's language: the host batch
    translation when it ran, else the dictionary. Untranslated Japanese
    prose stays hidden on a non-Japanese card rather than showing raw."""
    if not text:
        return text
    text = text.strip()
    hit = lookup(text, lang)
    if hit:
        return hit
    if lang != "ja" and _japanese_prose(text):
        return ""
    return _translate_text(text, lang)


def glossary(lang, limit=40):
    """Consistency hints for the agent batch translation, from the same
    single-source glossary (confusable dish/booking/place terms first)."""
    out = {}
    for e in GLOSSARY:
        if e["category"] in ("dish", "booking", "place"):
            val = e.get(lang) or (to_simplified(e["zh-TW"]) if lang == "zh-CN" and e.get("zh-TW") else None)
            if val:
                out[e["source"]] = val
        if len(out) >= limit:
            break
    return out


_NAME_SCRIPTS = {
    "zh-TW": r"[一-鿿]", "zh-CN": r"[一-鿿]", "ja": r"[一-鿿ぁ-ゖァ-ヺ]",
    "ko": r"[가-힣]", "en": r"[A-Za-z]",
}
_FOREIGN_SCRIPTS = r"[ぁ-ゖァ-ヺ가-힣฀-๿Ѐ-ӿ]"


def _japanese_characters(name):
    """Whether Japanese text can hold every character. 总 and 驿 are simplified Chinese that a Japanese guest cannot read."""
    han = "".join(c for c in name if "\u4e00" <= c <= "\u9fff")
    try:
        han.encode("cp932")
    except UnicodeEncodeError:
        return False
    return True


def _name_in_language(name, lang):
    """A shop name already written the way the reader reads needs no translation."""
    import re
    script = _NAME_SCRIPTS.get(lang)
    if not script or not re.search(script, name):
        return False
    if lang == "en":
        return not re.search(r"[^\x00-\x7f]", name)
    if lang == "ja":
        return not re.search(r"[가-힣฀-๿Ѐ-ӿ]", name) and _japanese_characters(name)
    if lang == "ko":
        return not re.search(r"[ぁ-ゖァ-ヺ฀-๿Ѐ-ӿ]", name) and not re.search(r"[A-Za-z]{3,}", name)
    return not re.search(_FOREIGN_SCRIPTS, name) and not re.search(r"[A-Za-z]{3,}", name)


def address_gloss(source, translated):
    """A reading aid must preserve numbers, ranges and unit codes in source order."""
    def identifiers(text):
        return re.findall(r"[a-z]?\d+(?:[-/]\d+)*[a-z]?", unicodedata.normalize("NFKC", text).casefold())
    if not source or not isinstance(translated, str) or not translated.strip() or source.strip() == translated.strip():
        return None
    return translated.strip() if identifiers(source) == identifiers(translated) else None


def collect_pending(items, lang):
    """items: [(source, context)]. Dedup; drop seed/local hits and strings
    needing no translation. Pending entries carry the dictionary fallback
    as a hint plus linter issues on that fallback."""
    seen, pending, cached = {}, [], 0
    kept = {"neutral": 0, "target": 0}
    for source, context in items:
        source = (source or "").strip()
        if not source or source in seen:
            continue
        seen[source] = context
        if lookup(source, lang):
            cached += 1
            continue
        if context == "venue_cuisine" and known_kinds(source, lang) is not None:
            continue
        if context in ("venue_address", "venue_area", "venue_cuisine"):
            # Chinese names of a cuisine look like Japanese ones, but only the table or a translator can tell.
            unread = context == "venue_cuisine" and lang == "ja" and not re.search("[ぁ-ヶ]", source) and not source.isascii()
            if _name_in_language(source, lang) and not unread:
                kept["target"] += 1
            else:
                pending.append({"id": _key(source, lang), "source": source,
                                "context": context, "fallback": source, "lint": []})
            continue
        if context == "venue_name" and _name_in_language(source, lang):
            kept["target"] += 1
            continue
        reason = displayable(source, lang)
        if not reason and context == "review_title" and localized_prose(source, lang):
            reason = "target"
        if reason and not lint_text(source, lang, context):
            kept[reason] += 1
            continue
        fallback = (_translate_text(source, lang) if context == "review_title"
                    else _translate_dish(source, lang))
        bare = without_readings(source) if lang in ("zh-TW", "zh-CN") else source
        if localized_source(bare, lang) and not lint_text(
                fallback if bare == source else _translate_dish(bare, lang), lang, context):
            kept["target"] += 1
            continue
        pending.append({"id": _key(source, lang), "source": source,
                        "context": context, "fallback": fallback,
                        "lint": lint_text(fallback, lang, context)})
    return pending, {"unique_strings": len(seen), "cache_hits": cached,
                     "pending": len(pending), "preserved": kept}


def save_translations(mapping, lang):
    """Write agent translations into the LOCAL overlay only; the seed is
    read-only and never overwritten at runtime."""
    local = _load_local()
    bucket = local.setdefault(lang, {})
    n = 0
    for source, translation in mapping.items():
        if source and translation and bucket.get(source) != translation:
            bucket[source] = translation
            n += 1
    path = cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(local, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return n


def export_local_additions():
    """Local entries not already in the seed, in seed format: contribute
    these back to the repo (PR) to grow the shared seed for everyone."""
    seed, local = _load_seed(), _load_local()
    out = {}
    for lang, bucket in local.items():
        extra = {s: t for s, t in bucket.items()
                 if seed.get(lang, {}).get(s) != t}
        if extra:
            out[lang] = extra
    return out
