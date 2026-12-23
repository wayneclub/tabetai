"""Tabetai signals."""

import re


# Review-keyword pills: fixed rules extract short tags from review excerpts
# (ingredients/vibe/service/portions/occasion/cautions), sorted by hit count,
# top 2-4; omit when nothing fits, never invent. Keys are canonical English;
# detection words match the source review language.
REVIEW_PILL_RULES = [
    ("Fresh ingredients", ["新鮮"]),
    ("Quality ingredients", ["高級食材", "食材優良", "食材原味", "食材都非常濃郁", "原味濃郁"]),
    ("Delicious", ["美味", "好吃", "出色", "盛讚"]),
    ("Generous portions", ["份量足", "分量也很足", "分量足", "吃不完", "份量適中"]),
    ("Quiet vibe", ["寧靜", "安靜"]),
    ("Lively vibe", ["熱鬧", "喧鬧", "歡樂", "活力十足"]),
    ("Bright interior", ["明亮"]),
    ("Clean", ["乾淨"]),
    ("Great vibe", ["氛圍很好", "氛圍不錯", "氣氛好"]),
    ("Friendly service", ["關心周到", "態度也很好", "態度很好", "服務都非常出色", "服務親切"]),
    ("Fast service", ["服務速度", "動作迅速", "服務快速", "上菜快"]),
    ("Good value", ["性價比高", "相對便宜", "划算", "CP值"]),
    ("Good for dates", ["約會"]),
    ("Good for groups", ["聚餐", "女子聚", "媽媽聚會"]),
    ("Good for celebrations", ["紀念日", "生日", "慶祝"]),
    ("Spacious private rooms", ["包廂也很寬敞", "包廂寬敞"]),
    ("Repeat visitors", ["再來的", "第二次來", "回訪", "半年來第一次"]),
    ("Crowded at peak", ["擁擠", "擠滿", "都滿了"]),
    ("Many tourists", ["外國客人", "觀光客"]),
    ("Service could improve", ["服務不夠周到", "服務待加強"]),
    ("View", ["夜景", "景觀", "景色", "眺望", "眺め", "view", "高樓", "高層"]),
    ("Vegetarian", ["素食", "蔬食", "ベジタリアン", "ヴィーガン", "vegetarian", "vegan"]),
    ("Private room", ["包廂", "個室"]),
    ("Pricey", ["酒的價格", "酒價", "價格偏高"]),
]

# Caution pills: always rendered after the positive pills, never before.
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
              "菜食", "精進料理", "素食", "蔬食", "野菜中心", "野菜料理",
              "vegetarian", "vegan", "plant-based")


def _info_blob(info, course=None):
    info = info or {}
    texts = [info.get(k) for k in ("name", "cuisine", "view_text", "remarks", "seats",
             "hours", "access", "reservation_policy", "budget")]
    for c in (info.get("courses") or []):
        texts += [c.get("name"), c.get("summary"), c.get("summary_original"), c.get("rule")]
    for m in (info.get("lunch_menu") or []) + (info.get("menu") or []):
        texts += [m.get("name"), m.get("desc")]
    if course:
        texts += [course.get("name"), course.get("summary"), course.get("rule")]
    for x in info.get("reviews_recent") or []:
        texts += [x.get("title"), x.get("excerpt")]
    return [t for t in texts if t]


def _word_hit(texts, words):
    for t in texts:
        low = t.lower()
        for w in words:
            if w.lower() in low:
                i = low.find(w.lower())
                return t[max(0, i-20):i+len(w)+20].strip()
    return None


def _veg_info(info, course=None):
    """Detect vegetarian options from detail/course/menu/review text.
    Returns {has_vegetarian, evidence}."""
    ev = _word_hit(_info_blob(info, course), _VEG_WORDS)
    return {"has_vegetarian": bool(ev), "evidence": ev}


# key: (pill label, base bonus, detection words); hard needs (diet/seating)
# score higher than vibe preferences
_PREF_DEFS = {
 "vegetarian": ("Vegetarian", 4, _VEG_WORDS),
 "private_room": ("Private room", 3, ("完全個室", "個室", "包廂", "包厢", "private room")),
 "ayce": ("All-you-can-eat", 3, ("食べ放題", "吃到飽", "無限暢吃", "all you can eat", "all-you-can-eat")),
 "child_friendly": ("Kid-friendly", 3, ("子連れ可", "お子様可", "お子様歓迎", "兒童可", "親子", "kid-friendly", "children welcome")),
 "view": ("View", 2, _VIEW_WORDS),
 "quiet": ("Quiet", 2, ("寧靜", "安靜", "静か", "落ち着いた", "quiet")),
 "non_smoking": ("Non-smoking", 2, ("禁煙", "禁菸", "禁烟", "non-smoking", "no smoking")),
 "counter": ("Counter", 2, ("カウンター", "吧台", "counter seat")),
 "date": ("Good for dates", 2, ("約會", "デート", "date night")),
 "celebration": ("Good for celebrations", 2, ("紀念日", "記念日", "生日", "誕生日", "慶祝", "anniversary", "birthday")),
}


_PREF_ALIASES = {"景觀": "view", "夜景": "view", "view": "view",
 "素食": "vegetarian", "蔬食": "vegetarian", "vegetarian": "vegetarian", "vegan": "vegetarian", "veg": "vegetarian",
 "放題": "ayce", "吃到飽": "ayce", "ayce": "ayce",
 "安靜": "quiet", "quiet": "quiet",
 "包廂": "private_room", "包厢": "private_room", "private": "private_room", "private_room": "private_room",
 "禁菸": "non_smoking", "禁烟": "non_smoking", "non_smoking": "non_smoking", "nonsmoking": "non_smoking",
 "吧台": "counter", "counter": "counter",
 "約會": "date", "date": "date",
 "慶祝": "celebration", "celebration": "celebration",
 "親子": "child_friendly", "兒童": "child_friendly", "child": "child_friendly", "child_friendly": "child_friendly"}


PREF_BONUS_CAP = 8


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


def _pref_matches(info, course, prefs):
    """Matched preferences [{key,pill,bonus,evidence}]; unmatched ones neither
    subtract points nor filter anything out."""
    if not prefs: return []
    texts = _info_blob(info, course)
    out = []
    for i, key in enumerate(prefs):
        pill, base, words = _PREF_DEFS[key]
        ev = (_view_info(info, course)["evidence"] if key == "view" and _view_info(info, course)["has_view"]
              else _word_hit(texts, words))
        if ev:
            scale = _PREF_SCALE[i] if i < len(_PREF_SCALE) else 0.35
            out.append({"key": key, "pill": pill, "bonus": round(base * scale, 2), "evidence": ev})
    return out


def _pref_bonus(matches):
    return round(min(PREF_BONUS_CAP, sum(m["bonus"] for m in matches)), 2)


def _review_pills(info, course=None, prefs=None, name=None):
    texts = []
    for x in info.get("reviews_recent") or []:
        texts.append((x.get("title") or "") + " " + (x.get("excerpt") or ""))
    blob = " ".join(texts)
    scored = []
    for idx, (pill, keys) in enumerate(REVIEW_PILL_RULES):
        hits = sum(blob.count(k) for k in keys)
        if hits:
            scored.append((-hits, idx, pill))
    scored.sort()
    pills = [pill for _, _, pill in scored[:4]]
    # user-preference pills first (importance order); vegetarian/view are
    # tagged whenever detected, whether or not the user asked
    front = [m["pill"] for m in _pref_matches(info, course, prefs or [])]
    if _veg_info(info, course)["has_vegetarian"] and "Vegetarian" not in front:
        front.append("Vegetarian")
    if _view_info(info, course)["has_view"] and "View" not in front:
        front.append("View")
    _ap = _ayce_pill(info, course, name)
    if _ap and _ap not in front:
        front.append(_ap)
    pills = front + [x for x in pills if x not in front]
    # Positive pills first, cautions/weaknesses last (stable within each group).
    pills = [x for x in pills if x not in WARN_PILLS] + [x for x in pills if x in WARN_PILLS]
    return pills[:max(4, len(front))]


def _quality_tags(r):
    """Quality tags: rating 3.8+ = excellent, 500+ reviews = strong (i18n keys)."""
    tags = []
    if (r.get("rating") or 0) >= 3.8: tags.append("excellent")
    if (r.get("reviews") or 0) >= 500: tags.append("strong")
    return tags


# 放題 alone is ambiguous (food? drink?) and must never count as food AYCE:
# 食べ放題 = all-you-can-eat (food), 飲み放題 = all-you-can-drink,
# 食べ飲み放題 = both. A drink-only plan is not an eat-all-you-can plan.
_AYCE_FOOD_WORDS = ("食べ放題", "吃到飽", "無限暢吃", "all you can eat", "all-you-can-eat")
_AYCE_DRINK_WORDS = ("飲み放題", "喝到飽", "飲到飽", "無限暢飲", "飲料暢飲", "all you can drink", "all-you-can-drink")
_AYCE_BOTH_WORDS = ("食べ飲み放題", "飲み食べ放題", "吃喝到飽", "吃喝無限暢享", "all you can eat and drink")
# side-only AYCE (rice/salad) is not a food-AYCE course
_AYCE_LIMITED = ("白飯吃到飽", "米飯吃到飽", "沙拉吃到飽", "ご飯食べ放題", "ライス食べ放題", "サラダ食べ放題", "野菜食べ放題")


def _ayce_info(*texts):
    """{food, drink} AYCE detection, kept separate: food=食べ放題,
    drink=飲み放題, both phrase sets both. Bare 放題 counts as neither."""
    t = " ".join(str(x or "") for x in texts).lower()
    for neg in ("食べ放題ではありません", "食べ放題ではない", "飲み放題ではありません",
                "飲み放題ではない", "不是吃到飽", "不是喝到飽", "no all-you-can-eat",
                "not all-you-can-eat", "no all-you-can-drink", "not all-you-can-drink"):
        t = t.replace(neg, "")
    for w in _AYCE_LIMITED:
        t = t.replace(w.lower(), "")
    both = any(w.lower() in t for w in _AYCE_BOTH_WORDS)
    return {"food": both or any(w.lower() in t for w in _AYCE_FOOD_WORDS),
            "drink": both or any(w.lower() in t for w in _AYCE_DRINK_WORDS)}


_CHILD_WORDS = ("小学生不可", "小學生不可", "中学生以上", "中學生以上", "年齢制限", "年齡限制", "年齢制限あり",
                "お子様不可", "お子様の入店不可", "子供不可", "兒童不可", "未就学児不可", "未就學兒童不可",
                "小学生以下不可", "小學生以下不可", "18歳未満不可", "未滿18歲不可", "未成年不可",
                "お子様連れ不可", "兒童同行不可", "子連れ不可")


_NO_BOOKING_WORDS = ("無法預約", "不可預訂", "不能預訂", "不接受預約", "不接受預訂",
                     "予約不可", "予約を受け付けていません", "予約を受け付けておりません", "予約受付不可", "予約は受け付けていません", "ネット予約不可",
                     "reservations not accepted", "reservations are not accepted",
                     "no reservations", "not accepting reservations", "예약 불가", "예약할 수 없")


_YES_BOOKING_WORDS = ("可以預訂", "可預訂", "接受預約", "予約可能", "ネット予約可", "予約を受け付けています", "予約受付中",
                      "reservations accepted", "online booking available", "예약 가능")


def _online_booking(info, r=None):
    """Whether online booking is possible: True/False/None (unknown).
    Decided only from explicit reservation-policy text or a booking entry
    point; a missing entry on a localized page does not mean the Japanese
    site cannot book, so unknown returns None rather than a false negative."""
    info = info or {}
    if isinstance(info.get("online_booking"), bool) and info.get("reservation_policy"):
        pass  # re-decide from explicit text anyway; an old bool may be wrong
    policy = str(info.get("reservation_policy") or "")
    low = policy.lower()
    if any(w.lower() in low for w in _NO_BOOKING_WORDS):
        return False
    if any(w.lower() in low for w in _YES_BOOKING_WORDS):
        return True
    if info.get("online_booking") is True or (r or {}).get("available_times"):
        return True
    if info.get("courses"):
        return True
    return None


def _no_booking_penalty(info, r=None):
    """Penalty for no online booking: it must not be the top pick when the user
    wants to book; unknown is not penalized."""
    return 12 if _online_booking(info, r) is False else 0


def _is_ayce(*texts):
    """Food AYCE only (食べ放題); drink-only 飲み放題 is not AYCE food."""
    return _ayce_info(*texts)["food"]


def _ayce_offer(info=None, course=None, name=None):
    """Restaurant-level AYCE offer {food, drink, evidence}: any course/menu
    item or the restaurant name advertising 食べ放題 (food) / 飲み放題
    (drink) / 食べ飲み放題 (both). Drink-only never counts as food."""
    info = info or {}
    texts = [name, info.get("name")]
    for c in (info.get("courses") or []):
        texts += [c.get("name"), c.get("summary")]
    for m in (info.get("lunch_menu") or []) + (info.get("menu") or []):
        texts.append(m.get("name"))
    if course:
        texts += [course.get("name"), course.get("summary")]
    food = drink = False; evidence = None
    for t in texts:
        if not t: continue
        a = _ayce_info(t)
        if a["food"] or a["drink"]:
            if a["food"] and not food:
                evidence = t  # prefer food evidence over drink-only text
            food = food or a["food"]; drink = drink or a["drink"]
            evidence = evidence or t
    return {"food": food, "drink": drink, "evidence": evidence}


def _ayce_pill(info=None, course=None, name=None):
    """Canonical summary pill for the AYCE offer, or None. Mixed display
    must label AYCE places in the summary pills with the correct term:
    food=All-you-can-eat （吃到飽）, drink=All-you-can-drink （喝到飽）,
    both=All-you-can-eat & drink （吃喝到飽）; never bare 放題."""
    a = _ayce_offer(info, course, name)
    if a["food"] and a["drink"]: return "All-you-can-eat & drink"
    if a["food"]: return "All-you-can-eat"
    if a["drink"]: return "All-you-can-drink"
    return None


def _child_warning(info, course=None):
    """Detect age restrictions / not-suitable-for-children in detail fields and
    course name/summary/rules text. Returns the matched original snippet or None."""
    info = info or {}
    texts = [info.get(k) for k in ("remarks", "reservation_policy", "hours", "budget", "seats", "access")]
    for c in (info.get("courses") or []):
        texts += [c.get("name"), c.get("summary"), c.get("rule")]
    if course:
        texts += [course.get("name"), course.get("summary"), course.get("rule")]
    for t in texts:
        if not t: continue
        for w in _CHILD_WORDS:
            if w in t:
                i = t.find(w)
                return t[max(0, i-20):i+len(w)+20].strip()
    return None


# Allergy warnings: if the user is allergic to shrimp, a seafood restaurant
# must be flagged. Passed via --allergy shrimp,peanut (aliases in several
# languages accepted); the card warns on a direct hit in cuisine/menu/courses
# or a category risk (e.g. seafood restaurant). Labels localize via FOOD_I18N.
# key: (English label, Japanese label, detection words, category-risk words or None)
_ALLERGENS = {
 "shrimp": ("shrimp", "えび", ("海老", "えび", "エビ", "蝦", "shrimp", "prawn", "車海老", "甘えび", "桜えび", "伊勢海老"), ("海鮮", "魚介", "寿司", "鮨", "壽司", "seafood", "sushi")),
 "crab": ("crab", "かに", ("蟹", "かに", "カニ", "crab", "ズワイ", "タラバ"), ("海鮮", "魚介", "寿司", "鮨", "壽司", "seafood", "sushi")),
 "shellfish": ("shellfish", "貝類", ("貝", "貝類", "牡蠣", "かき", "カキ", "あさり", "しじみ", "はまぐり", "ホタテ", "帆立", "shellfish", "oyster", "scallop", "clam"), ("海鮮", "魚介", "寿司", "鮨", "壽司", "seafood", "sushi")),
 "fish": ("fish", "魚", ("魚", "さかな", "刺身", "生魚片", "fish", "sashimi", "鮪", "まぐろ", "サーモン", "鮭"), ("海鮮", "魚介", "寿司", "鮨", "壽司", "seafood", "sushi")),
 "peanut": ("peanut", "落花生", ("落花生", "ピーナッツ", "花生", "peanut"), None),
 "egg": ("egg", "卵", ("卵", "玉子", "たまご", "雞蛋", "蛋", "egg"), None),
 "milk": ("milk", "乳", ("牛乳", "ミルク", "乳製品", "チーズ", "牛奶", "起司", "milk", "cheese", "dairy"), None),
 "wheat": ("wheat", "小麦", ("小麦", "小麥", "うどん", "麺", "麵", "パン", "wheat", "gluten", "麩質"), None),
 "soy": ("soy", "大豆", ("大豆", "豆腐", "醤油", "醬油", "soy", "tofu"), None),
 "sesame": ("sesame", "ごま", ("ごま", "ゴマ", "胡麻", "芝麻", "sesame"), None),
 "nuts": ("nuts", "ナッツ", ("ナッツ", "くるみ", "アーモンド", "堅果", "核桃", "杏仁", "almond", "walnut", "cashew"), None),
 "beef": ("beef", "牛肉", ("牛肉", "和牛", "牛タン", "beef", "wagyu"), ("焼肉", "燒肉", "焼き肉", "yakiniku", "ステーキ", "牛排")),
 "pork": ("pork", "豚肉", ("豚肉", "豚", "豬肉", "猪肉", "pork", "とんかつ", "豚骨"), None),
 "chicken": ("chicken", "鶏肉", ("鶏肉", "鶏", "雞肉", "鸡肉", "chicken", "焼鳥", "燒鳥"), None),
}


_ALLERGY_ALIASES = {"蝦": "shrimp", "虾": "shrimp", "海老": "shrimp", "shrimp": "shrimp", "prawn": "shrimp",
 "蟹": "crab", "螃蟹": "crab", "crab": "crab", "貝": "shellfish", "貝類": "shellfish", "贝类": "shellfish", "shellfish": "shellfish",
 "魚": "fish", "鱼": "fish", "fish": "fish", "花生": "peanut", "peanut": "peanut",
 "蛋": "egg", "雞蛋": "egg", "egg": "egg", "牛奶": "milk", "乳": "milk", "milk": "milk", "dairy": "milk",
 "小麥": "wheat", "小麦": "wheat", "麩質": "wheat", "wheat": "wheat", "gluten": "wheat",
 "大豆": "soy", "soy": "soy", "芝麻": "sesame", "sesame": "sesame",
 "堅果": "nuts", "nuts": "nuts", "nut": "nuts", "牛肉": "beef", "beef": "beef",
 "豬肉": "pork", "猪肉": "pork", "pork": "pork", "雞肉": "chicken", "鸡肉": "chicken", "chicken": "chicken"}


def _allergy_list(args):
    """User allergen list from --allergy. Not mentioned = not detected, never assumed."""
    out = []
    for tok in re.split(r"[,，、/ ]+", (getattr(args, "allergy", None) or "").strip()):
        key = _ALLERGY_ALIASES.get(tok.lower()) or _ALLERGY_ALIASES.get(tok)
        if key and key not in out: out.append(key)
        elif tok and tok not in out: out.append(tok)  # unknown ingredient: detect it as-is
    return out


def _allergy_warnings(info, course, allergies):
    """Returns [{allergen,label,label_ja,level:direct|category,evidence}].
    direct = menu/courses/cuisine contain the ingredient; category = category
    risk such as a seafood/sushi restaurant for a shrimp allergy."""
    if not allergies: return []
    texts = _info_blob(info, course)
    out = []
    for key in allergies:
        if key in _ALLERGENS:
            label, label_ja, words, cat_words = _ALLERGENS[key]
        else:
            label, label_ja, words, cat_words = key, key, (key,), None
        ev = _word_hit(texts, words)
        if ev:
            out.append({"allergen": key, "label": label, "label_ja": label_ja,
                        "level": "direct", "evidence": ev})
        elif cat_words:
            ev = _word_hit(texts, cat_words)
            if ev:
                out.append({"allergen": key, "label": label, "label_ja": label_ja,
                            "level": "category", "evidence": ev})
    return out


def _allergy_booking_note_ja(allergies):
    """Japanese booking note for allergies; shown verbatim at final confirmation."""
    if not allergies: return None
    labels = [_ALLERGENS[k][1] if k in _ALLERGENS else k for k in allergies]
    return ("アレルギーのため、" + "・".join(labels) +
            "を含む料理は提供しないでください。交差汚染にもご配慮いただけますと幸いです。")


# No raw food: when the user does not eat raw food, raw-focused places
# (sushi/sashimi) must not be recommended first even if they rank high.
# Passed via --no-raw or --prefer no-raw; not mentioned = no penalty, never assumed.
_RAW_PRIMARY_WORDS = ("寿司", "鮨", "壽司", "sushi", "刺身", "さしみ", "生魚片", "海鮮丼", "海鮮飯", "回転寿司", "迴轉壽司", "立ち食い寿司")


_RAW_WORDS = ("刺身", "さしみ", "生魚片", "sashimi", "生牡蠣", "生かき", "生海老", "生えび", "生うに", "生雲丹", "ユッケ", "生肉", "タルタル", "カルパッチョ", "carpaccio", "生もの", "生食")


_COOKED_WORDS = ("焼", "燒", "烤", "揚", "炸", "天ぷら", "天婦羅", "煮", "蒸", "炊", "鍋", "しゃぶ", "すき焼", "うなぎ", "鰻", "とんかつ", "唐揚", "炒", "grill", "fried", "tempura")


def _no_raw(args):
    if getattr(args, "no_raw", False): return True
    raw = (getattr(args, "prefer", None) or "").lower()
    return any(w in raw for w in ("不吃生食", "不吃生的", "no_raw", "no-raw", "no raw", "cooked_only", "熟食"))


def _raw_info(r, info=None, course=None):
    """Raw-food level: primary = sushi/sashimi-focused, present = menu/courses
    contain raw items, none = not detected."""
    r = r or {}; info = info or {}
    head = " ".join(x for x in (r.get("name"), r.get("area_genre"), info.get("name"), info.get("cuisine")) if x)
    ev = _word_hit([head], _RAW_PRIMARY_WORDS) if head else None
    if ev: return {"level": "primary", "evidence": ev}
    ev = _word_hit(_info_blob(info, course), _RAW_WORDS)
    if ev: return {"level": "present", "evidence": ev}
    return {"level": "none", "evidence": None}


def _raw_penalty(r, info, course, args):
    """No-raw penalty: raw-focused -25 (not recommended first), contains-raw -8;
    a cooked recommended course softens it (primary -15, present -3).
    Not mentioned = 0."""
    if not _no_raw(args): return 0, _raw_info(r, info, course)
    ri = _raw_info(r, info, course)
    if ri["level"] == "none": return 0, ri
    course_text = " ".join(x for x in ((course or {}).get("name"), (course or {}).get("summary")) if x)
    cooked_course = bool(course_text) and any(w in course_text for w in _COOKED_WORDS) \
        and not any(w in course_text for w in _RAW_WORDS + _RAW_PRIMARY_WORDS)
    pen = (15 if cooked_course else 25) if ri["level"] == "primary" else (3 if cooked_course else 8)
    return pen, ri


def _no_raw_booking_note_ja(args):
    return "生ものは食べられません。加熱した料理でお願いいたします。" if _no_raw(args) else None


# Avoided ingredients (dislike, not allergy, not raw-food): when the user does
# not eat beef/lamb/pork/fish etc., restaurants built around that ingredient
# are penalized and flagged, and courses avoiding it are preferred.
# Passed via --avoid beef,lamb; not mentioned = no penalty, never assumed.
# Distinct from allergy (warning only, no ranking penalty) and from no-raw
# (cooked-vs-raw); all three can combine.
# key: (English label, Japanese label, focus words (name/cuisine), contains words (menu/courses))
_AVOID_FOODS = {
 "beef": ("beef", "牛肉", ("焼肉", "燒肉", "焼き肉", "yakiniku", "ステーキ", "牛排", "牛タン", "牛舌", "和牛", "すき焼", "壽喜燒", "しゃぶしゃぶ"),
          ("牛肉", "和牛", "牛タン", "牛舌", "牛排", "ステーキ", "beef", "wagyu", "牛丼", "ローストビーフ", "牛すじ", "牛雜")),
 "lamb": ("lamb", "羊肉", ("ジンギスカン", "成吉思汗", "羊肉", "ラム", "羊排", "lamb", "mutton"),
          ("羊肉", "ラム", "羊排", "ジンギスカン", "成吉思汗", "lamb", "mutton", "マトン")),
 "pork": ("pork", "豚肉", ("豚骨", "とんかつ", "豬排", "豚しゃぶ", "豚肉", "チャーシュー", "叉燒", "pork"),
          ("豚肉", "豚", "豬肉", "猪肉", "とんかつ", "豚骨", "チャーシュー", "叉燒", "pork", "ベーコン", "培根", "ハム", "火腿", "ソーセージ", "香腸")),
 "fish": ("fish", "魚", ("寿司", "鮨", "壽司", "海鮮", "魚介", "刺身", "魚料理", "seafood", "sushi", "うなぎ", "鰻"),
          ("魚", "刺身", "生魚片", "海鮮", "魚介", "鮪", "まぐろ", "サーモン", "鮭", "うなぎ", "鰻", "fish", "sashimi", "焼き魚", "烤魚")),
 "chicken": ("chicken", "鶏肉", ("焼鳥", "燒鳥", "鶏肉", "唐揚", "yakitori", "chicken"),
             ("鶏肉", "鶏", "雞肉", "鸡肉", "焼鳥", "燒鳥", "唐揚", "炸雞", "chicken")),
 "shrimp": ("shrimp", "えび", ("海老", "えび", "エビ", "蝦", "shrimp"),
            ("海老", "えび", "エビ", "蝦", "shrimp", "prawn", "車海老", "甘えび", "桜えび", "伊勢海老")),
}


_AVOID_ALIASES = {"牛": "beef", "牛肉": "beef", "beef": "beef", "wagyu": "beef",
 "羊": "lamb", "羊肉": "lamb", "lamb": "lamb", "mutton": "lamb",
 "豬": "pork", "猪": "pork", "豬肉": "pork", "猪肉": "pork", "pork": "pork",
 "魚": "fish", "鱼": "fish", "魚肉": "fish", "fish": "fish", "海鮮": "fish",
 "雞": "chicken", "鸡": "chicken", "雞肉": "chicken", "鸡肉": "chicken", "chicken": "chicken",
 "蝦": "shrimp", "虾": "shrimp", "shrimp": "shrimp"}


def _avoid_list(args):
    """User avoided-ingredient list from --avoid. Not mentioned = no penalty, never assumed."""
    out = []
    for tok in re.split(r"[,，、/ ]+", (getattr(args, "avoid", None) or "").strip()):
        t = tok[3:] if tok.startswith("不吃") else tok
        key = _AVOID_ALIASES.get(t.lower()) or _AVOID_ALIASES.get(t)
        if key and key not in out: out.append(key)
        elif t and t not in out: out.append(t)  # unknown ingredient: detect it as-is
    return out


def _avoid_words(key):
    if key in _AVOID_FOODS: return _AVOID_FOODS[key][2], _AVOID_FOODS[key][3]
    return (key,), (key,)


def _avoid_course_hit(text, avoid):
    """Whether course/menu text contains an avoided ingredient (course picking)."""
    t = (text or "").lower()
    return any(w.lower() in t for key in (avoid or ()) for w in _avoid_words(key)[1])


def _avoid_info(r, info, course, avoid):
    """Per-ingredient level: primary = built around it, present = menu/courses
    contain it, none = not detected. Returns [{food,label,label_ja,level,
    evidence,penalty}]; penalty includes the course-avoids softening and the
    total is capped at 30."""
    if not avoid: return []
    r = r or {}; info = info or {}
    head = " ".join(x for x in (r.get("name"), r.get("area_genre"), info.get("name"), info.get("cuisine")) if x)
    course_text = " ".join(x for x in ((course or {}).get("name"), (course or {}).get("summary")) if x)
    out, total = [], 0
    for key in avoid:
        if key in _AVOID_FOODS:
            label, label_ja, primary_words, present_words = _AVOID_FOODS[key]
        else:
            label, label_ja, primary_words, present_words = key, key, (key,), (key,)
        ev = _word_hit([head], primary_words) if head else None
        level = "primary" if ev else None
        if not ev:
            ev = _word_hit(_info_blob(info, course), present_words)
            level = "present" if ev else "none"
        # a recommended course that avoids the ingredient softens it (primary -12, present -2)
        course_avoids = bool(course_text) and not _avoid_course_hit(course_text, [key])
        pen = (12 if course_avoids else 20) if level == "primary" else (2 if course_avoids else 6) if level == "present" else 0
        pen = min(pen, max(0, 30 - total)); total += pen
        out.append({"food": key, "label": label, "label_ja": label_ja,
                    "level": level, "evidence": ev, "penalty": pen})
    return out


def _avoid_penalty(r, info, course, args):
    return sum(x["penalty"] for x in _avoid_info(r, info, course, _avoid_list(args)))


def _avoid_booking_note_ja(args):
    avoid = _avoid_list(args)
    if not avoid: return None
    labels = [_AVOID_FOODS[k][1] if k in _AVOID_FOODS else k for k in avoid]
    return "・".join(labels) + "は食べられません。ほかの食材の料理でお願いいたします。"


# Service-charge note: shown whenever it can be obtained. Detects service
# charge (percent), cover charge (amount), and otoshi (amount); when it cannot
# be obtained the card says confirm at booking; never invent a figure.
_SVC_DEFS = (
 ("service", "service_charge", ("サービス料", "サービス料金", "服務費", "服务费", "service charge")),
 ("seat", "seat_charge", ("席料", "チャージ料", "チャージ", "cover charge", "座位費")),
 ("otoshi", "otoshi", ("お通し", "突き出し", "小菜費", "お通し代")),
)


def _service_charge(info, course=None):
    """Returns {has_service_charge:True/False/None, percent, amount_jpy,
    per_person, items:[{type,label_key,percent,amount_jpy,per_person,evidence}],
    evidence}. None = not obtainable over plain HTTP, confirm at booking;
    False = the page explicitly says none/free."""
    info = info or {}
    texts = [info.get(k) for k in ("remarks", "budget", "reservation_policy", "seats", "hours")]
    for c in (info.get("courses") or []):
        texts += [c.get("name"), c.get("summary"), c.get("rule")]
    if course:
        texts += [course.get("name"), course.get("summary"), course.get("rule")]
    texts = [t for t in texts if t]
    items, explicit_none = [], False
    for typ, label_key, words in _SVC_DEFS:
        for t in texts:
            low = t.lower()
            hit = next((w for w in words if w.lower() in low), None)
            if not hit: continue
            i = low.find(hit.lower())
            seg = t[max(0, i-25):i+len(hit)+45]
            if re.search(r"(なし|無し|無料|不收|免收|no service charge|no cover)", seg, re.I):
                explicit_none = True; continue
            after = t[i+len(hit):i+len(hit)+45]
            pct = re.search(r"(\d+(?:\.\d+)?)\s*[%％]", after) or re.search(r"(\d+(?:\.\d+)?)\s*[%％](?:の|として)?\s*$", t[max(0,i-12):i])
            amt = re.search(r"(?:¥|￥|JPY\s*)([\d,]+)|([\d,]+)\s*円", after)
            amount = int((amt.group(1) or amt.group(2)).replace(",", "")) if amt else None
            items.append({"type": typ, "label_key": label_key,
                          "percent": float(pct.group(1)) if pct else None,
                          "amount_jpy": amount,
                          "per_person": bool(re.search(r"(1名|一人|お一人|per person|/人)", after)),
                          "evidence": seg.strip()})
            break
    if items:
        first = items[0]
        return {"has_service_charge": True, "percent": first["percent"],
                "amount_jpy": first["amount_jpy"], "per_person": first["per_person"],
                "items": items, "evidence": first["evidence"]}
    return {"has_service_charge": False if explicit_none else None,
            "percent": None, "amount_jpy": None, "per_person": False,
            "items": [], "evidence": None}


# House rules: restrictions that must be flagged clearly when obtainable
# (perfume, pets, children/age, dress code, outside food, photography).
# Detected only in remarks/policy/course-rule text, never reviews, and a
# restriction word must sit near the topic word so a mere mention (e.g. a
# dish name) is not flagged. Not detected does not mean allowed; confirm
# on the Japanese site, especially with children/pets in the party.
_RULE_DEFS = (
 ("perfume", "no_perfume", ("香水", "フレグランス", "perfume", "fragrance", "향수")),
 ("pets", "no_pets", ("ペット", "宠物", "寵物", "pet", "pets", "반려동물")),
 ("dress_code", "dress_code", ("ドレスコード", "dress code", "服裝規定", "服装規定", "드레스코드", "サンダル不可", "短パン不可", "タンクトップ不可")),
 ("outside_food", "no_outside_food", ("持ち込み", "外食", "outside food", "외부 음식")),
 ("photos", "no_photos", ("撮影", "写真撮影", "拍照", "photography", "촬영")),
)


_RULE_RESTRICT = ("ご遠慮", "お控え", "禁止", "不可", "ないで", "NG", "請勿", "请勿", "不可", "禁止", "不得", "no ", "not allowed", "prohibited", "자제", "불가", "금지")


_RULE_ALLOW_PETS = ("ペット可", "ペット同伴可", "ペットOK", "可帶寵物", "可带宠物", "pets allowed", "pet-friendly", "반려동물 가능")


def _house_rules(info, course=None):
    """Returns [{type,label_key,level:restriction|allowed,evidence}]."""
    info = info or {}
    texts = [info.get(k) for k in ("remarks", "reservation_policy", "seats", "hours", "budget")]
    for c in (info.get("courses") or []):
        texts += [c.get("summary"), c.get("rule")]
    if course:
        texts += [course.get("summary"), course.get("rule")]
    texts = [t for t in texts if t]
    out = []
    child = _child_warning(info, course)
    if child:
        out.append({"type": "children", "label_key": "child_warn",
                    "level": "restriction", "evidence": child})
    for typ, label_key, words in _RULE_DEFS:
        hit = None
        for t in texts:
            low = t.lower()
            for w in words:
                i = low.find(w.lower())
                if i < 0: continue
                seg = t[max(0, i-30):i+len(w)+30]
                if typ == "pets" and any(a.lower() in seg.lower() for a in _RULE_ALLOW_PETS):
                    hit = {"type": typ, "label_key": "pets_allowed",
                           "level": "allowed", "evidence": seg.strip()}; break
                # dress-code wording is itself the rule; others need a
                # restriction word near the topic word
                if typ == "dress_code" or any(x.lower() in seg.lower() for x in _RULE_RESTRICT):
                    hit = {"type": typ, "label_key": label_key,
                           "level": "restriction", "evidence": seg.strip()}; break
            if hit: break
        if hit: out.append(hit)
    return out


# Payment: ramen shops in Japan are often cash-only (ticket machines).
# Explicit cash-only wording wins; explicit card acceptance clears the
# warning; unknown payment at a ramen shop still warns "may be cash only"
# so the user brings cash instead of finding out at the door.
_CASH_ONLY = ("現金のみ", "現金だけ", "現金払いのみ", "カード不可", "クレジットカード不可",
              "カードは使え", "只收現金", "僅收現金", "只接受現金", "cash only", "현금만",
              # Tabelog /tw wording: 不接受信用卡付款 contains 接受信用卡 as a
              # substring, so negations must be checked before _CARD_OK.
              "不接受信用卡", "不可刷卡", "無法使用信用卡", "不能刷卡")
_CARD_OK = ("カード可", "クレジットカード可", "カード利用可", "可刷卡", "接受信用卡",
            "可信用卡付款", "可使用信用卡", "可以使用信用卡", "信用卡付款",
            "cards accepted", "credit cards accepted", "카드 가능")
_RAMEN_WORDS = ("ramen", "ラーメン", "拉麵", "拉面", "中華そば", "中華蕎麦", "つけ麺", "沾麵")


def _payment_info(info=None, genre=None, name=None):
    """Returns {cash_only:True/False/None, card_accepted, ramen, cash_warning, evidence}.
    cash_warning: "cash_only" | "maybe_cash_only" | None."""
    info = info or {}
    texts = [info.get(k) for k in ("payment_methods", "remarks", "budget", "reservation_policy")]
    texts = [t for t in texts if t]
    joined = " ".join(texts)
    low = joined.lower()
    cash_only = True if any(w.lower() in low for w in _CASH_ONLY) else None
    # Strip negated phrases first so 不接受信用卡付款 does not match 接受信用卡.
    low_pos = low
    for w in _CASH_ONLY:
        low_pos = low_pos.replace(w.lower(), "")
    card_ok = any(w.lower() in low_pos for w in _CARD_OK)
    if card_ok and cash_only is None:
        cash_only = False
    hay = " ".join(str(x) for x in (genre, name, info.get("cuisine"), info.get("name")) if x).lower()
    ramen = any(w.lower() in hay for w in _RAMEN_WORDS)
    warning = ("cash_only" if cash_only else
               "maybe_cash_only" if (ramen and cash_only is None) else None)
    return {"cash_only": cash_only, "card_accepted": card_ok, "ramen": ramen,
            "cash_warning": warning, "evidence": joined[:200] or None}


def pick_for_me(restaurants):
    """Pick-for-me must be bookable: highest-ranked online-bookable first,
    then unknown (confirm on Japanese site); never a no-online-booking
    place while a bookable alternative exists."""
    rests = restaurants or []
    if not rests:
        return None
    return (next((r for r in rests if r.get("online_booking") is True), None)
            or next((r for r in rests if r.get("online_booking") is not False), None)
            or rests[0])
