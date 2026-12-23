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
from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
import re
from pathlib import Path

from tabetai.localization.menu_language import displayable, localized_prose, localized_source, without_readings
from tabetai.localization.i18n import (
    GLOSSARY,
    I18N,
    _normalize_place,
    _translate_dish,
    _translate_text,
    to_simplified,
)

# Generic simplified -> traditional script conversion (zh-TW only). Script
# conversion, not place-name correction: traditional forms that match the
# Japanese kanji / zh convention (线->線, 车->車, 铁->鐵).
_S2T = str.maketrans({
    "线": "線", "车": "車", "离": "離", "铁": "鐵", "桥": "橋", "乐": "樂",
    "难": "難", "涩": "澀", "滨": "濱", "锦": "錦", "叶": "葉", "广": "廣",
    "内": "內", "银": "銀", "东": "東", "门": "門", "绫": "綾", "学": "學",
    "艺": "藝", "纲": "綱", "横": "橫", "国": "國", "时": "時", "这": "這",
    "们": "們", "个": "個", "为": "為", "来": "來", "开": "開", "关": "關",
    "见": "見", "长": "長", "鹤": "鶴", "绿": "綠", "斋": "齋", "云": "雲",
    "风": "風", "气": "氣", "电": "電", "话": "話", "号": "號", "场": "場",
    "区": "區", "县": "縣", "岛": "島", "湾": "灣", "宫": "宮", "馆": "館",
    "厅": "廳", "楼": "樓", "层": "層", "间": "間", "点": "點", "钟": "鐘",
    "饭": "飯", "面": "麵", "汤": "湯", "烧": "燒", "鸡": "雞", "鱼": "魚",
    "虾": "蝦", "贝": "貝", "猪": "豬", "鸭": "鴨", "盐": "鹽", "酱": "醬",
    "价": "價", "万": "萬", "圆": "圓", "总": "總", "无": "無", "现": "現",
    "实": "實", "应": "應", "该": "該", "还": "還", "进": "進", "远": "遠",
    "运": "運", "达": "達", "边": "邊", "过": "過",
})


def to_traditional(text):
    return text.translate(_S2T) if text else text


_WALK_RE = re.compile(
    r"(?P<body>.*?)(?:步行|徒步|徒歩|walk(?:ing)?)\s*(?:約|约|about)?\s*"
    r"(?P<min>\d+)\s*(?:分鐘|分钟|分|min(?:utes?)?)", re.I | re.S)
_DIST_RE = re.compile(r"(?:距离|距離|distance)[^。;；]*?(\d+)\s*(?:米|メートル|m\b)", re.I)
_EXIT_RE = re.compile(r"[（(]([^（）()]{1,12}?口)[）)]")
_STATION_RE = re.compile(r"([^\s/／、,，・]+?)(?:車站|站|駅|Station\b)")


def parse_access(text):
    """Parse access into {segments:[{route,stations,exit,walk_minutes}],
    distance_m}; None when nothing structured is found. Proper-noun stems
    are kept verbatim (only script conversion)."""
    if not text:
        return None
    src = to_traditional(str(text)).strip()
    distance = None
    m = _DIST_RE.search(src)
    if m:
        distance = int(m.group(1))
        src = _DIST_RE.sub("", src).strip(" 。;；")
    # drop bare distance parentheticals "(460米)" / "(30m)" that machine
    # translation leaves between segments; they garble the route text
    src = re.sub(r"[（(]\s*\d+\s*(?:米|メートル|m)\s*[）)]", "", src)
    segments = []
    for m in _WALK_RE.finditer(src):
        body = m.group("body").strip(" ・•·;；,，、")
        body = re.sub(r"^(?:從|从|from)\s*", "", body, flags=re.I)
        exit_ = None
        em = _EXIT_RE.search(body)
        if em:
            exit_ = em.group(1).strip()
            body = _EXIT_RE.sub("", body).strip()
        for ch in "[]【】「」『』":
            body = body.replace(ch, "")
        body = body.strip()
        stations = []
        for sm in _STATION_RE.finditer(body):
            name = sm.group(1).strip()
            lm = re.match(r"^(.*?(?:線|ライン|Line))\s*(.+)$", name)
            hint = None
            if lm:
                hint, name = lm.group(1), lm.group(2)
            stations.append((name, hint))
        if not stations:
            continue
        first = _STATION_RE.search(body)
        route = body[:first.start()].strip(" /／、,，") if first else ""
        # strip broken fragments machine translation leaves in the route
        # (e.g. "；（、" before a station, stray brackets/commas)
        route = re.sub(r"[（(][、,，]?", "", route)
        route = re.sub(r"[）)]", "", route).strip(" /／、,，;；・")
        # drop lone fragment tokens ("車" split off 車站) from the route
        route = "、".join(t for t in route.split("、")
                           if len(t.strip()) >= 2 or "線" in t or t.strip() in ("JR",))
        hints = [h for _, h in stations if h]
        if hints and hints[0] not in route:
            sep = "、" if "、" in route else ("/" if "/" in route or route.endswith("線") else "")
            route = route + sep + hints[0]
        # operator glued to the station name (JR新橋 / 東京地鐵東銀座)
        cleaned = []
        for name, _h in stations:
            if name in ("車", "站", "駅"):  # fragment split off 車站, not a station
                continue
            for op in ("東京Metro地鐵", "東京地鐵", "東京地下鐵", "都營地下鐵", "JR"):
                if name.startswith(op) and len(name) > len(op):
                    if not route:
                        route = op
                    name = name[len(op):]
                    break
            cleaned.append(name)
        segments.append({"route": route or None,
                         "stations": cleaned,
                         "exit": exit_, "walk_minutes": int(m.group("min"))})
    if not segments:
        return None
    return {"segments": segments, "distance_m": distance}


def _template(lang, key, **kw):
    tpl = I18N.get(lang, I18N["en"]).get(key) or I18N["en"][key]
    return tpl.format(**kw)


def render_access(text, lang):
    """Template rendering of structured access. Unparseable text falls back
    to cleaned original (linter flags it). PLACE_I18N is only the last
    safety net, applied after rendering."""
    if not text:
        return text
    parsed = parse_access(text)
    if not parsed:
        out = to_traditional(str(text)) if lang == "zh-TW" else str(text)
        if lang == "ja":
            out = (out.replace("步行", "徒歩").replace("徒步", "徒歩")
                   .replace("分鐘", "分").replace("車站", "駅")
                   .replace("地鐵", "地下鉄").replace("距離", "距離"))
        out = _normalize_place(out, lang)
        return to_simplified(out) if lang == "zh-CN" else out
    parts = []
    for seg in parsed["segments"]:
        station = ("、" if lang in ("zh-TW", "zh-CN", "ja") else ", ").join(seg["stations"])
        route = seg["route"] or ""
        if lang == "zh-TW":
            route = to_traditional(route)
        if lang == "ja":
            route = route.replace("地鐵", "地下鉄").replace("線", "線")
        exit_part = ""
        if seg["exit"]:
            if seg["exit"].endswith("出口"):
                exit_part = _template(lang, "access_exit", exit=seg["exit"][:-2])
            else:
                exit_part = _template(lang, "access_exit_name", exit=seg["exit"])
        key = "access_walk" if route else "access_walk_noroute"
        parts.append(_template(lang, key, route=route, station=station,
                               exit=exit_part, n=seg["walk_minutes"]).strip())
    sep = "；" if lang in ("zh-TW", "zh-CN", "ja") else "; "
    out = _normalize_place(sep.join(parts), lang)
    return to_simplified(out) if lang == "zh-CN" else out


def render_station(name, lang):
    """Station meta: strip the generic suffix machine translation attached
    (車站/站/駅), re-add it from the template; stem stays original kanji."""
    if not name:
        return name
    base = re.sub(r"\s*\d+\s*m\b", "", str(name)).strip()
    base = re.sub(r"(?:車站|站|駅|Station)$", "", base).strip()
    if not base or base == "-":
        return name
    if lang == "zh-TW":
        base = to_traditional(base)
    out = _normalize_place(_template(lang, "station_name", station=base), lang)
    return to_simplified(out) if lang == "zh-CN" else out


def place_label(row, lang):
    """Where a listed place is. Tabelog names a station, other providers a district."""
    area = (row.get("area_genre") or "").split("/")[0].strip()
    return render_station(area, lang) if (row.get("provider") or "tabelog") == "tabelog" else area


# ------------------------------------------------------------------ linter
_KANA_RE = re.compile(r"[ぁ-ゖァ-ヺー]")
_SIMPLIFIED = set("线车离铁桥乐难涩滨锦叶广内银东门绫学艺纲横国时这们个为来开关见长鹤绿斋云风气电"
                  "话号场区县岛湾宫馆厅楼层间点钟饭面汤烧鸡鱼虾贝猪鸭盐酱价万圆总无现实应该还进远运达边过")
_TRADITIONAL = set("綜網連結啟曆訂預綁認請論變費薦評變裡這們個為來開關見長鶴綠齋雲風氣電話號場區縣島灣宮館廳樓層間點鐘飯麵湯燒雞魚蝦貝豬鴨鹽醬價萬圓總無現實應該還進遠運達邊過線車離鐵橋樂難澀濱錦葉廣內銀東門綾學藝綱橫國時")
_MT_PATTERNS = [
    (re.compile(r"禦(?=[徒堂])"), "mt_place_prefix"),
    (re.compile(r"穀線"), "mt_line_name"),
    (re.compile(r"薰留"), "mt_place_name"),
    (re.compile(r"(車站車站|站站|線線)"), "mt_duplication"),
]
_JP_TERMS = ("煮干", "自家製", "和え玉", "豚骨", "出汁", "雰囲気", "コスパ",
             "行列", "現金のみ", "そば", "うどん", "満点", "かしわ", "中華麵",
             "蕎麥中", "SOBA", "soba", "名様", "食べ頃", "たべごろ")


def lint_text(text, lang, context="text"):
    """Generic checks, not enumeration: kana residue, simplified chars,
    machine-translation patterns, untranslated Japanese terms."""
    if not text:
        return []
    text = str(text)
    if lang == "ja":
        # Source pages are tw/en machine translation, so ja still needs a
        # Chinese-residue check (kana/counters/JP terms are fine in ja).
        issues = []
        for pat, kind in ((re.compile(r"步行|分鐘|車站"), "zh_residue"),
                          (re.compile(r"禦(?=[徒堂])|穀線|薰留"), "mt_place_name")):
            m = pat.search(text)
            if m:
                issues.append({"type": kind, "match": m.group(0),
                               "context": context, "text": text[:80]})
        return issues
    issues = []
    m = _KANA_RE.search(text)
    if m:
        issues.append({"type": "kana_residue", "match": m.group(0),
                       "context": context, "text": text[:80]})
    if lang == "zh-CN":
        bad = sorted({c for c in text if c in _TRADITIONAL})
        if bad:
            issues.append({"type": "traditional_chars", "match": "".join(bad),
                           "context": context, "text": text[:80]})
    if lang == "zh-TW":
        bad = sorted({c for c in text if c in _SIMPLIFIED})
        if bad:
            issues.append({"type": "simplified_chars", "match": "".join(bad),
                           "context": context, "text": text[:80]})
    for pat, kind in _MT_PATTERNS:
        m = pat.search(text)
        if m:
            issues.append({"type": kind, "match": m.group(0),
                           "context": context, "text": text[:80]})
    m = re.search(r"\d+\s*品", text)  # Japanese dish counter: 15品 -> 15道
    if m:
        issues.append({"type": "jp_counter", "match": m.group(0),
                       "context": context, "text": text[:80]})
    for term in _JP_TERMS:
        if term in text and not (term == "中華麵" and "中華拉麵" in text):
            issues.append({"type": "untranslated_term", "match": term,
                           "context": context, "text": text[:80]})
    return issues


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
    if _local_cache is None:
        try:
            _local_cache = json.loads(cache_path().read_text(encoding="utf-8"))
        except Exception:
            _local_cache = {}
    return _local_cache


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
