"""What the user cannot or will not eat. Evidence for the host, never a verdict."""
from functools import lru_cache
import json
import re

from tabetai.domain.ranking import _genre_tokens
from tabetai.domain.signals import (_ALLERGENS, _PREF_ALIASES, _RAW_WORDS, _allergy_list, _allergy_warnings,
                                    _avoid_info, _avoid_list, _avoid_words, _no_raw, _pref_list, _pref_matches,
                                    _raw_info, _word_hit)
from tabetai.localization.i18n import GLOSSARY
from tabetai.storage.food_catalog import dish_names

SELF = {"", "self", "user", "me", "本人", "自己", "我"}
SHOWN = ("type", "ingredient", "scope", "person", "severity", "stated_at")


def _entries(data):
    if isinstance(data, dict):
        data = next((value for value in data.values() if isinstance(value, list)), None)
    if not isinstance(data, list) or not all(isinstance(entry, dict) for entry in data):
        raise ValueError("Unexpected dietary memory")
    return [entry for entry in data if entry.get("status", "active") == "active"]


def apply_memory(args, path):
    """Add the user's own standing entries to the options. Pass on the rest unjudged."""
    args.saved_needs = []
    try:
        path = path.expanduser()
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("schema_version") == 1 and "dietary" in data:
            from tabetai.application.food.memory import Preferences
            entries = Preferences(path).dietary(None)
        else:
            entries = _entries(data)
    except FileNotFoundError:
        return
    except (OSError, ValueError, KeyError, TypeError):
        # Silence here could look like "no allergies".
        args.saved_needs = [{"error": "Dietary memory could not be read"}]
        return
    for entry in entries:
        kind, ingredient = entry.get("type"), str(entry.get("ingredient") or "").strip()
        own = str(entry.get("person") or "").strip().lower() in SELF and entry.get("scope") != "meal"
        if own and kind == "no_raw":
            args.no_raw = True
        elif own and ingredient and kind == "allergy":
            args.allergy = ",".join(filter(None, (args.allergy, ingredient)))
        elif own and _PREF_ALIASES.get(ingredient.lower()) == "vegetarian":
            args.prefer_vegetarian = True
        elif own and ingredient and kind in ("dislike", "religious_ethical"):
            args.avoid = ",".join(filter(None, (args.avoid, ingredient)))
        else:
            args.saved_needs.append({k: entry[k] for k in SHOWN if entry.get(k)})


def needs(args):
    """The user's conditions, or an empty dict when none were given."""
    found = {"allergy": _allergy_list(args), "avoid": _avoid_list(args), "no_raw": _no_raw(args),
             "preferences": _pref_list(args), "saved": getattr(args, "saved_needs", None)}
    return {key: value for key, value in found.items() if value}


def evidence(row, info, course, args):
    """Words found for each condition. A missing key means nothing was found."""
    raw = _raw_info(row, info, course)
    found = {
        "allergy": [{k: w[k] for k in ("allergen", "level", "evidence")}
                    for w in _allergy_warnings(info, course, _allergy_list(args))],
        "avoid": [{k: w[k] for k in ("food", "level", "evidence")}
                  for w in _avoid_info(row, info, course, _avoid_list(args)) if w["level"] != "none"],
        "raw": raw if _no_raw(args) and raw["level"] != "none" else None,
        "preferences": {m["key"]: m["evidence"] for m in _pref_matches(info, course, _pref_list(args))},
    }
    return {key: value for key, value in found.items() if value}


# The glossary's dish group also holds dining words that are not food.
_NOT_FOOD = set("""食券 餐券 店內 午餐 晚餐 排隊 預約 特製 限定 濃郁 濃厚 清爽 氛圍 服務 性價比 份量 大份 中份
    小份 普通份 配料 鮮味 套餐 和食""".split())


@lru_cache(maxsize=1)
def _known_dishes():
    """Dish names in the page languages, longest first."""
    names = {name for name in dish_names() if len(name) > 1}
    names |= {entry[key] for entry in GLOSSARY if entry["category"] == "dish"
              for key in ("source", "zh-TW", "en") if len(entry.get(key) or "") > 1}
    return sorted(names - _NOT_FOOD, key=len, reverse=True)


def _whole_word(name, text):
    """A short or Latin name must stand alone: スパイス is no パイ, and "piece" is no pie."""
    return re.search(rf"(?<![A-Za-zァ-ー]){re.escape(name)}(?![A-Za-zァ-ー])", text)


def _mentioned(texts):
    """Known dishes named in reviews. A longer name hides the shorter ones inside it."""
    found = []
    for text in texts:
        for name in _known_dishes():
            if name in text and (len(name) > 2 and not name.isascii() or _whole_word(name, text)):
                found.append(name)
                text = text.replace(name, " ")
    return list(dict.fromkeys(found))


def dishes(info, args, most=12):
    """What the place serves, split by the words that conflict with the user's needs.

    One place sells many dishes, so the split shows how much is left to eat.
    """
    items = [item for key in ("courses", "menu", "lunch_menu") for item in info.get(key) or []]
    names = [item.get("name") for item in items]
    listed = {}  # a course often names its dishes only in its text
    for item in items:
        listed.setdefault(item.get("name"), []).extend(filter(None, (item.get("summary"), item.get("summary_original"))))
    reviews = (info.get("reviews_recent") or [])[:3]
    titles = [r["title"] for r in reviews if r.get("title")]
    names += _mentioned(titles + [r["excerpt"] for r in reviews if r.get("excerpt")])
    words = {key: _ALLERGENS[key][2] if key in _ALLERGENS else (key,) for key in _allergy_list(args)}
    words.update({key: _avoid_words(key)[1] for key in _avoid_list(args)})
    if _no_raw(args):
        words["raw"] = _RAW_WORDS
    conflict, other = {}, []
    for name in dict.fromkeys(filter(None, names)):
        hits = [key for key, known in words.items() if _word_hit([name, *listed.get(name, ())], known)]
        if hits:
            conflict[name] = hits
        else:
            other.append(name)
    found = {"no_conflict_found": other[:most], "conflict": dict(list(conflict.items())[:most]),
             "totals": [len(other), len(conflict)], "review_titles": titles}
    return {key: value for key, value in found.items() if value}


# These labels cover several meats, so they never settle a dislike of one.
_MIXED = ("焼肉", "燒肉", "焼き肉", "yakiniku", "しゃぶ", "涮涮")


def built_around(row, args):
    """True only when every label names food the user cannot or will not eat."""
    labels = _genre_tokens(row)
    excluded = [_avoid_words(key)[0] for key in dict.fromkeys(_allergy_list(args) + _avoid_list(args))]
    return bool(labels and excluded) and all(
        not _word_hit([label], _MIXED) and any(_word_hit([label], words) for words in excluded) for label in labels)
