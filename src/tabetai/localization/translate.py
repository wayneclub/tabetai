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
   (glossary.json, generic vocabulary, read-only, ships with
   the skill so every install starts warm) with an expiring private overlay
   keyed by exact source, role, source scope and locale (local wins only there).
   Local additions are private, unreviewed source-derived text and are
   never exported into the shared seed.
3. A generic linter (kana residue, simplified characters, known
   machine-translation patterns, untranslated Japanese terms) flags
   anything suspicious instead of silently putting it on a card.
   DISH/FOOD/PILL dictionaries are a consistency glossary + offline
   fallback, not the correction engine.
"""

import re
import unicodedata
import json
import os
import stat
import math
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from tabetai.private_json import MAX_BYTES, decode, save
from tabetai.localization.card_text import CONTEXTS, POLICY, TextRef, as_ref, from_entry, ref
from tabetai.localization.menu_translation import canonical_locale, exact_food_label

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
_local_cache_key = None
_local_cache_writable = False
CACHE_SCHEMA = 2
CACHE_TTL = 7*24*60*60


def cache_path():
    return Path(os.environ.get(
        "TABETAI_TRANSLATION_CACHE",
        str(Path.home() / "workspace" / "tabetai-translations-v2.json")))


def _load_seed():
    """Seed cache built from the single-source glossary: every install
    starts warm on common vocabulary; read-only at runtime."""
    global _seed_cache
    if _seed_cache is None:
        _seed_cache = {}
        for e in GLOSSARY:
            for lang in ("zh-TW", "en", "ko", "es"):
                if e.get(lang):
                    _seed_cache.setdefault(lang, {})[e["source"]] = (e["category"],e[lang])
            if e.get("zh-TW"):
                _seed_cache.setdefault("zh-CN", {})[e["source"]] = (e["category"],to_simplified(e["zh-TW"]))
    return _seed_cache


def _cache_enabled():
    return os.environ.get("TABETAI_NO_CACHE") != "1"


def _clean_text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 8000:
        return None
    if any((ord(c)<32 and c not in "\n\t") or 0xD800<=ord(c)<=0xDFFF for c in value):
        return None
    return value.strip()


def _echo(source, translated):
    return unicodedata.normalize("NFC", source) == unicodedata.normalize("NFC", translated)


def _private_overlay(path):
    """Read only bounded owner-private regular files; unsafe entries are misses."""
    try:
        if path.is_symlink() or path.parent.is_symlink():
            return None
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES or info.st_mode & 0o077
                    or hasattr(os, "getuid") and info.st_uid != os.getuid()):
                return None
            raw = handle.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return None
        value = decode(raw)
        if (type(value) is not dict or set(value)!={"schema_version","policy","entries"}
                or type(value["schema_version"]) is not int or value["schema_version"]!=CACHE_SCHEMA
                or value["policy"]!=POLICY or type(value["entries"]) is not dict):
            return None  # no scope/source-language attestation on older overlays
        clean = {}
        now=time.time()
        for key,row in value["entries"].items():
            if type(row) is not dict or set(row)!={"identity","translated","stored_at","expires_at"}:
                continue
            identity=row["identity"]
            if type(identity) is not dict:
                continue
            candidate=from_entry(identity)
            lang=identity.get("target_locale")
            rendered=_clean_text(row["translated"])
            if (candidate.cacheable and _clean_text(candidate.source) and rendered
                    and not _echo(candidate.source,rendered) and canonical_locale(lang)!="und"
                    and candidate.identity(lang)==identity and candidate.key(lang)==key
                    and _fresh(row,now)):
                clean[key]=row
        return clean
    except FileNotFoundError:
        return {}  # new cache path, no old file to preserve
    except (OSError, ValueError, TypeError, RecursionError, OverflowError):
        return None


def _fresh(row,now):
    stored,expires=row.get("stored_at"),row.get("expires_at")
    return (type(stored) in (int,float) and type(expires) in (int,float)
            and all(map(math.isfinite,(stored,expires,now))) and stored<=now<expires
            and 0<expires-stored<=CACHE_TTL and now<stored+CACHE_TTL)


def _load_local():
    global _local_cache, _local_cache_key, _local_cache_writable
    path, enabled = cache_path().absolute(), _cache_enabled()
    key = (path, enabled)
    if _local_cache is None or _local_cache_key != key:
        _local_cache_key = key
        loaded = _private_overlay(path) if enabled else None
        _local_cache_writable = loaded is not None
        _local_cache = loaded if loaded is not None else {}
    return _local_cache


def reload_local():
    """Drop per-command state. The next command reads its own cache path."""
    global _local_cache, _local_cache_key, _local_cache_writable
    _local_cache = _local_cache_key = None
    _local_cache_writable = False




_preserved = ContextVar("preserved_labels", default=frozenset())
_rendered = ContextVar("rendered_translations", default={})


@contextmanager
def preserve_labels(labels, translations=None):
    """Keep host confirmations and current answers scoped to this render."""
    token = _preserved.set(labels)
    rendered = _rendered.set(translations or {})
    try:
        yield
    finally:
        _rendered.reset(rendered)
        _preserved.reset(token)


_SEED_ROLES={
    "menu_item":{"dish","food_label"}, "course":{"dish","food_label","booking"},
    "description":{"dish","food_label","booking"}, "review_dish":{"dish","food_label"},
    "menu_link":{"dish","food_label"}, "venue_cuisine":{"dish","food_label"},
    "venue_area":{"place","place_mt_correction"},
}


def _seed(source,lang,context):
    value=_load_seed().get(lang,{}).get(source)
    return value[1] if value and value[0] in _SEED_ROLES.get(context,()) else None


def lookup(source,lang,context=None,*,reference=None,item=None,origin=None):
    """Only same exact role/scope/source language can reuse a private answer."""
    if not source:
        return None
    candidate=reference or ref(source,context,item=item,origin=origin)
    if not candidate.source or candidate.context not in CONTEXTS:
        return None
    lang=canonical_locale(lang)
    key=(lang,candidate)
    if candidate.renderable and key in _preserved.get():
        return candidate.source
    current=_rendered.get().get(key) if candidate.renderable else None
    if current:
        return current
    if candidate.cacheable and _cache_enabled():
        row=_load_local().get(candidate.key(lang))
        if row and _fresh(row,time.time()) and row["identity"]==candidate.identity(lang):
            return row["translated"]
    if candidate.context=="menu_item" and candidate.source_locale!="und":
        known=exact_food_label(candidate.source,candidate.source_locale,lang)
        if known:
            return known
    return _seed(candidate.source,lang,candidate.context)


def translate_dish_cached(name,lang,*,context="menu_item",item=None,origin=None):
    """Scoped local or reviewed generic label; dictionary as offline fallback."""
    if not name:
        return name
    return lookup(name,lang,context,item=item,origin=origin) or (name if displayable(name,lang) else _translate_dish(name,lang))


def translate_title_cached(title,lang,*,item=None):
    if not title:
        return title
    return lookup(title,lang,"review_title",item=item) or (title if displayable(title,lang) or localized_prose(title,lang)
                                                           else _translate_text(title,lang))


def translate_description_cached(text,lang,*,item=None,origin="venue"):
    if not text:
        return text
    text=text.strip()
    hit=lookup(text,lang,"description",item=item,origin=origin)
    if hit:
        return hit
    if lang!="ja" and _japanese_prose(text):
        return ""
    return _translate_text(text,lang)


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
    """One exact source/role/scope per pending ID; ambiguous manual edits stay pending."""
    seen, pending, cached = set(),[],0
    kept={"neutral":0,"target":0}
    refs=list(dict.fromkeys(as_ref(value) for value in items))
    raw_groups={}
    repeated={}
    for candidate in refs:
        if candidate.source:
            raw_groups.setdefault((candidate.branch,candidate.source),set()).add(candidate)
            repeated.setdefault(candidate.source,set()).add(candidate)
    for candidate in refs:
        source,context=candidate.source,candidate.context
        if not source or context not in CONTEXTS:
            continue
        seen.add(candidate)
        if lookup(source,lang,reference=candidate):
            cached+=1
            continue
        if context=="venue_cuisine" and known_kinds(source,lang) is not None:
            continue
        if context in ("venue_address","venue_area","venue_cuisine"):
            unread=context=="venue_cuisine" and lang=="ja" and not re.search("[ぁ-ヶ]",source) and not source.isascii()
            if _name_in_language(source,lang) and not unread:
                kept["target"]+=1
                continue
            fallback,lint=source,[]
        else:
            if context=="venue_name" and _name_in_language(source,lang):
                kept["target"]+=1
                continue
            reason=displayable(source,lang)
            if not reason and context=="review_title" and localized_prose(source,lang):
                reason="target"
            if reason and not lint_text(source,lang,context):
                kept[reason]+=1
                continue
            fallback=source if context=="venue_name" else (_translate_text(source,lang) if context=="review_title"
                                                             else _translate_dish(source,lang))
            bare=without_readings(source) if lang in ("zh-TW","zh-CN") else source
            if context!="venue_name" and localized_source(bare,lang) and not lint_text(
                    fallback if bare==source else _translate_dish(bare,lang),lang,context):
                kept["target"]+=1
                continue
            lint=lint_text(fallback,lang,context)
        pending.append({"id":candidate.key(lang)[:32],**candidate.payload(),"fallback":fallback,"lint":lint,
                        "manual_ambiguous":len(raw_groups[(candidate.branch,source)])>1,
                        **({"context_hint":dict(candidate.hint)} if len(repeated[source])>1 and candidate.hint else {})})
    return pending,{"unique_strings":len(seen),"cache_hits":cached,"pending":len(pending),"preserved":kept}


def save_translations(mapping,lang):
    """Persist only scoped, source-attested answers in a versioned private overlay."""
    if type(mapping) is not dict or canonical_locale(lang)=="und":
        raise ValueError("Invalid local translation batch")
    accepted={}
    for candidate,translation in mapping.items():
        if not isinstance(candidate,TextRef):
            continue  # a raw source string has no role or provenance
        source,rendered=_clean_text(candidate.source),_clean_text(translation)
        if not source or not rendered:
            raise ValueError("Invalid local translation text")
        if candidate.cacheable and not _echo(source,rendered):
            accepted[candidate.key(lang)]=(candidate.identity(lang),rendered)
    if not accepted or not _cache_enabled():
        return 0
    local=dict(_load_local())
    if not _local_cache_writable:
        return 0  # do not destroy an unsafe, unknown-schema or legacy file
    now=time.time()
    n=0
    for key,(identity,rendered) in accepted.items():
        old=local.get(key)
        if old and _fresh(old,now) and old["identity"]==identity and old["translated"]==rendered:
            continue
        local[key]={"identity":identity,"translated":rendered,"stored_at":now,"expires_at":now+CACHE_TTL}
        n+=1
    if not n or not _cache_enabled():
        return 0
    path=cache_path().absolute()
    try:
        if path.is_symlink() or path.parent.is_symlink():
            return 0
        if path.exists():
            info=path.lstat()
            if not stat.S_ISREG(info.st_mode) or hasattr(os,"getuid") and info.st_uid!=os.getuid():
                return 0
        entries={key:row for key,row in local.items() if _fresh(row,now)}
        payload={"schema_version":CACHE_SCHEMA,"policy":POLICY,"entries":entries}
        data=(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode("utf-8")
        if len(data)>MAX_BYTES:
            return 0
        save(path,payload)
        _load_local().update(entries)
        return n
    except (OSError,ValueError,TypeError,RecursionError,OverflowError):
        return 0


def export_local_additions():
    """Unreviewed private translations have no public seed export authority."""
    return {}
