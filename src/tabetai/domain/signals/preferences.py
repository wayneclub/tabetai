"""Restaurant evidence for preferences."""
import re

from tabetai.domain.platforms import five_point
from .offers import _AYCE_BOTH_WORDS, _AYCE_DRINK_WORDS, _ayce_info, _ayce_pill
from .text import _info_blob, _word_hit

# Legacy saved preference/feature tags still use the established pill styles.
# Review sentiment now lives in review_topics, with a sample denominator.
WARN_PILLS = {"Crowded at peak", "Many tourists", "Service could improve", "Pricey"}


_VIEW_WORDS = ("夜景", "風景優美", "景色", "眺望", "眺め", "夜景が見", "景色が見", "眺望が", "海が見", "庭園を望", "花園",
               "高層階", "高樓層", "最上階", "最上層", "窓際", "窗邊座位", "window seat")


def _view_info(info, course=None):
    """Detect a view: night-view / scenery / high-floor signals in detail,
    course, or review text. Returns {has_view, evidence}; a high floor in the
    address (>=10F) also counts, with evidence. Never invent a view."""
    info = info or {}
    texts = [info.get(k) for k in ("view_text", "remarks", "address", "seats", "hours", "access", "reservation_policy")]
    for c in (info.get("courses") or []):
        texts += [c.get("name"), c.get("summary"), c.get("rule")]
    if course:
        texts += [course.get("name"), course.get("summary"), course.get("rule")]
    for x in info.get("reviews_recent") or []:
        texts += [x.get("title"), x.get("excerpt")]
    for t in texts:
        if not t: continue
        for w in _VIEW_WORDS:
            if w.lower() in t.lower():
                i = t.lower().find(w.lower())
                return {"has_view": True, "evidence": t[max(0, i-20):i+len(w)+20].strip()}
    m = re.search(r"(\d{1,3})\s*(?:F|階|樓|层)\b", info.get("address") or "")
    if m and int(m.group(1)) >= 10:
        return {"has_view": True, "evidence": (info.get("address") or "")[max(0, m.start()-20):m.end()+10].strip()}
    return {"has_view": False, "evidence": None}


# User-preference-first: matched preferences add points, unmatched ones never
# subtract (no harsh penalty). The more conditions, the harder to satisfy all,
# so there is no hard filter: take the most important ones in the order the
# user described them, with decaying weights (1st 100% / 2nd 75% / 3rd 50% /
# rest 35%), total bonus capped at 8, then rank matches by the overall
# value-first formula.
_VEG_WORDS = ("ベジタリアン", "ヴィーガン", "ビーガン", "ベジ対応", "ヴィーガン対応",
              "菜食", "精進料理", "素食", "蔬食", "純素", "全素", "野菜中心", "野菜料理",
              "vegetarian", "vegan", "plant-based")


_HALAL_WORDS = ("halal", "ハラル", "ハラール", "清真", "muslim friendly", "muslim-friendly", "ムスリムフレンドリー", "할랄")
# No platform has a filter for these diets, so a text search finds the places that call themselves so.
DIET_SEARCHES = {"vegetarian": ("ヴィーガン", "精進料理"), "halal": ("ハラール", "ハラル")}


# "We do not accept vegetarians" names the diet and says the opposite, and so does a vegetarian menu in bonito stock.
_NO = (r"(?:不接受|無法(?:接受|提供|對應|配合)|无法(?:接受|提供|对应|配合)|不提供|不能提供|沒有(?:提供)?|没有(?:提供)?|謝絕|谢绝"
       r"|\bnot?\b|\bnot (?:much|many|any)\b|\bcannot\b|n't\b)")
_NOT_AFTER = (r"(?:できません|できかね|不可|お断り|ありません|いたしかね|対応して(?:い)?ない|無法|无法|不接受|恕不|沒有|没有"
              r"|(?:is|are)? ?not (?:available|possible|accepted))")
_FISH_STOCK = re.compile(r"(?:鰹|鲣|カツオ|かつお|柴魚|柴鱼|魚介?|bonito|fish)[^。]{0,4}(?:高湯|高汤|出汁|だし|stock|broth|dashi)", re.I)


def _diet_hit(info, texts, words, *, fish_stock=False):
    """The text that says a diet can be followed. A refusal by the shop itself outweighs every review."""
    either = "|".join(map(re.escape, words))
    denied = re.compile(rf"{_NO}[^，,。.!！?？\n]{{0,16}}(?:{either})|(?:{either})[^，,。.!！?？\n]{{0,14}}{_NOT_AFTER}", re.I)
    guests = {x.get(key) for x in (info or {}).get("reviews_recent") or [] for key in ("title", "excerpt")}
    found = None
    for text in texts:
        for part in re.split(r"(?<=[。！!\n※])", text):
            if not _word_hit([part], words):
                continue
            if denied.search(part) or fish_stock and _FISH_STOCK.search(part):
                if text not in guests:
                    return None
            else:
                found = found or _word_hit([part], words)
    return found


def _veg_info(info, course=None):
    """Detect vegetarian options from detail/course/menu/review text.
    Returns {has_vegetarian, evidence}."""
    ev = _diet_hit(info, _info_blob(info, course), _VEG_WORDS, fish_stock=True)
    return {"has_vegetarian": bool(ev), "evidence": ev}


# key: (pill label, base bonus, detection words); hard needs (diet/seating)
# score higher than vibe preferences
_PREF_DEFS = {
 "vegetarian": ("Vegetarian", 4, _VEG_WORDS),
 "halal": ("Halal", 4, _HALAL_WORDS),
 "private_room": ("Private room", 3, ("完全個室", "個室", "包廂", "包厢", "private room")),
 "ayce": ("All-you-can-eat", 3, ("食べ放題", "吃到飽", "無限暢吃", "all you can eat", "all-you-can-eat")),
 "ayce_drink": ("All-you-can-drink", 3, _AYCE_DRINK_WORDS),
 "child_friendly": ("Kid-friendly", 3, ("子連れ可", "お子様可", "お子様歓迎", "兒童可", "歡迎兒童", "欢迎儿童", "親子", "kid-friendly", "children welcome")),
 "view": ("View", 2, _VIEW_WORDS),
 "quiet": ("Quiet", 2, ("寧靜", "安靜", "平靜的環境", "平静的环境", "静か", "落ち着いた", "quiet")),
 "non_smoking": ("Non-smoking", 2, ("禁煙", "禁菸", "禁烟", "禁止吸煙", "禁止吸烟", "non-smoking", "non smoking", "no smoking")),
 "counter": ("Counter", 2, ("カウンター", "吧台", "吧檯", "吧臺", "counter seat")),
 "date": ("Good for dates", 2, ("約會", "デート", "date night")),
 "celebration": ("Good for celebrations", 2, ("紀念日", "記念日", "生日", "誕生日", "慶祝", "anniversary", "birthday")),
}


_PREF_ALIASES = {"景觀": "view", "夜景": "view", "view": "view",
 "素食": "vegetarian", "蔬食": "vegetarian", **dict.fromkeys(("吃素", "素", "全素", "純素", "纯素", "蛋奶素", "奶素", "蛋素", "채식"), "vegetarian"), "vegetarian": "vegetarian", "vegan": "vegetarian", "veg": "vegetarian",
 "halal": "halal", "muslim": "halal", "清真": "halal", "穆斯林": "halal", "ハラール": "halal", "ハラル": "halal",
 "放題": "ayce", "吃到飽": "ayce", "ayce": "ayce",
 **dict.fromkeys(("飲み放題", "飲放題", "喝到飽", "飲到飽", "暢飲", "無限暢飲", "nomihodai", "ayce_drink"), "ayce_drink"),
 "安靜": "quiet", "quiet": "quiet",
 "包廂": "private_room", "包厢": "private_room", "private": "private_room", "private_room": "private_room",
 "禁菸": "non_smoking", "禁烟": "non_smoking", "non_smoking": "non_smoking", "nonsmoking": "non_smoking",
 "吧台": "counter", "counter": "counter",
 "約會": "date", "date": "date",
 "慶祝": "celebration", "celebration": "celebration",
 **{word: key for key, words in {
     "view": "야경 전망 뷰 眺望 夜景餐廳 景觀餐廳", "quiet": "安静 静か 조용한 조용 隠れ家", "private_room": "個室 包間 包间 包房 룸 개인실 privateroom",
     "non_smoking": "禁煙 금연 無菸 smoke-free", "counter": "カウンター 吧檯 板前 카운터 바자리", "date": "約会 约会 デート 데이트 romantic 浪漫",
     "celebration": "庆祝 生日 誕生日 記念日 紀念日 纪念日 お祝い 생일 기념일 birthday anniversary",
     "child_friendly": "亲子 儿童 小孩 帶小孩 带小孩 子連れ 子供 子ども キッズ 아이 어린이 孩子 kids kid children family kid-friendly kid_friendly",
     "ayce": "吃到饱 食べ放題 무한리필", "ayce_drink": "喝到饱 畅饮 무제한주류", "vegetarian": "ベジタリアン ヴィーガン ビーガン 비건 plant-based", "halal": "할랄",
 }.items() for word in words.split()},
 "親子": "child_friendly", "兒童": "child_friendly", "child": "child_friendly", "child_friendly": "child_friendly"}


PREF_BONUS_CAP = 8


def preference(word):
    """The condition that a word names, or None."""
    return _PREF_ALIASES.get(word.lower()) or _PREF_ALIASES.get(word)



_PREF_SCALE = (1.0, 0.75, 0.5, 0.35)


def _pref_list(args):
    """User preference conditions in described order (= importance order):
    the --prefer comma list first, then --prefer-view/--prefer-vegetarian
    flags. Nothing mentioned, nothing added; never assume."""
    out = []
    raw = getattr(args, "prefer", None) or ""
    for tok in re.split(r"[,，、/ ]+", raw.strip()):
        key = _PREF_ALIASES.get(tok.lower()) or _PREF_ALIASES.get(tok)
        if key and key not in out: out.append(key)
    if getattr(args, "prefer_vegetarian", False) and "vegetarian" not in out:
        out.append("vegetarian")
    if getattr(args, "prefer_view", False) and "view" not in out:
        out.append("view")
    return out


def unknown_preferences(args):
    """Words of --prefer that name no condition, so that they are not dropped without a word."""
    words = re.split(r"[,，、/ ]+", (getattr(args, "prefer", None) or "").strip())
    return [w for w in words if w and not (_PREF_ALIASES.get(w.lower()) or _PREF_ALIASES.get(w))]


# A field of the shop's page settles these. Reviews and names speak only when it is silent.
_PREF_FIELDS = {"private_room": "private_room", "non_smoking": "non_smoking"}
_NOT_OFFERED = re.compile(r"^(?:不可|無|なし|unavailable)|席なし|席はない|個室(?:は)?(?:なし|無)|喫煙可|可以吸煙|可吸煙|可以吸烟|可吸烟", re.I)


def _drinks_evidence(info, course):
    """A course that is on sale, or the shop's own row. A guest's word can be old or a complaint."""
    info = info or {}
    sold = [*(info.get("courses") or []), *([course] if course else []), *(info.get("menu") or []), *(info.get("lunch_menu") or [])]
    for text in (item.get(key) for item in sold for key in ("name", "summary")):
        if _ayce_info(text)["drink"]:
            return _word_hit([text], _AYCE_DRINK_WORDS + _AYCE_BOTH_WORDS)
    stated = (info.get("drink_plans") or "").strip()
    return stated[:60] if stated and not _NOT_OFFERED.search(stated) else None


def _pref_matches(info, course, prefs):
    """Matched preferences [{key,pill,bonus,evidence}]; unmatched ones neither
    subtract points nor filter anything out."""
    if not prefs: return []
    texts = [t for t in ((info or {}).get(k) for k in ("facilities", "services", "occasions", "children"))
             if isinstance(t, str)] + _info_blob(info, course)
    out = []
    for i, key in enumerate(prefs):
        pill, base, words = _PREF_DEFS[key]
        stated = (info or {}).get(_PREF_FIELDS.get(key))
        if key == "ayce_drink":
            ev = _drinks_evidence(info, course)
        elif isinstance(stated, str) and stated.strip():
            ev = None if _NOT_OFFERED.search(stated.strip()) else stated.strip()[:60]
        elif key in ("vegetarian", "halal"):
            ev = _diet_hit(info, texts, words, fish_stock=key == "vegetarian")
        else:
            ev = (_view_info(info, course)["evidence"] if key == "view" and _view_info(info, course)["has_view"]
                  else _word_hit(texts, words))
        if ev:
            scale = _PREF_SCALE[i] if i < len(_PREF_SCALE) else 0.35
            out.append({"key": key, "pill": pill, "bonus": round(base * scale, 2), "evidence": ev})
    return out


def _pref_bonus(matches):
    return round(min(PREF_BONUS_CAP, sum(m["bonus"] for m in matches)), 2)


def _review_pills(info, course=None, prefs=None, name=None):
    """Keep feature/preference labels; observed review opinions have their own rows.

    Existing preference/ranking behavior is unchanged. These labels represent
    listing/menu facts, not a count of guest opinions.
    """
    info = {**(info or {}), "reviews_recent": []}
    # user-preference pills first (importance order); vegetarian/view are
    # tagged whenever detected, whether or not the user asked
    front = [m["pill"] for m in _pref_matches(info, course, prefs or [])]
    if _veg_info(info, course)["has_vegetarian"] and "Vegetarian" not in front:
        front.append("Vegetarian")
    if _view_info(info, course)["has_view"] and "View" not in front:
        front.append("View")
    _ap = _ayce_pill(info, course, name)
    if _ap and _ap not in front:
        if _ap == "All-you-can-eat & drink":  # says both, so the single ones would repeat it
            front = [x for x in front if x not in ("All-you-can-eat", "All-you-can-drink")]
        front.append(_ap)
    return front


def heat_score(r):
    """Heat 0-100: review volume (log), rating, recent-review share."""
    reviews = r.get("reviews") or 0
    rating = r.get("rating") or 0
    import math
    volume = min(1.0, math.log10(reviews + 1) / 3.7)  # ~5000 reviews = full
    quality = max(0.0, min(1.0, (rating - 3.0) / 1.0))
    return round(100 * (0.65 * volume + 0.35 * quality))

def _quality_tags(r):
    """Quality tags: rating 3.8+ = excellent, 500+ reviews = strong (i18n keys)."""
    tags = []
    if (five_point(r.get("rating_source") or r.get("provider"), r.get("rating")) or 0) >= 3.8: tags.append("excellent")
    if (r.get("reviews") or 0) >= 500: tags.append("strong")
    return tags
