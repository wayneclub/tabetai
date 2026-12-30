"""Restaurant evidence for offers."""
import re

# 放題 alone is ambiguous (food? drink?) and must never count as food AYCE:
# 食べ放題 = all-you-can-eat (food), 飲み放題 = all-you-can-drink,
# 食べ飲み放題 = both. A drink-only plan is not an eat-all-you-can plan.
_AYCE_FOOD_WORDS = ("食べ放題", "吃到飽", "吃到饱", "無限暢吃", "无限畅吃", "無限供應", "无限供应", "任食", "all you can eat", "all-you-can-eat",
                    "무한리필", "무한 리필", "บุฟเฟ")
# What a platform is asked for. Its own language finds more than English.
AYCE_SEARCH = {"JP": "食べ放題", "TW": "吃到飽", "HK": "放題", "KR": "무한리필", "TH": "บุฟเฟ่ต์"}
_AYCE_DRINK_WORDS = ("飲み放題", "喝到飽", "飲到飽", "無限暢飲", "飲料暢飲", "all you can drink", "all-you-can-drink")
_AYCE_BOTH_WORDS = ("食べ飲み放題", "飲み食べ放題", "吃喝到飽", "吃喝無限暢享", "all you can eat and drink")
# side-only AYCE (rice/salad) is not a food-AYCE course
_AYCE_LIMITED = ("白飯吃到飽", "米飯吃到飽", "沙拉吃到飽", "ご飯食べ放題", "ライス食べ放題", "サラダ食べ放題", "野菜食べ放題")
_AYCE_SIDE = re.compile(r"(?:밥|반찬|음료|커피|샐러드|야채|쌈|사리|육수|국물|라면|소주|맥주)\s*무한\s*리필"
                        r"|(?:白飯|白饭|米飯|米饭|小菜|青菜|蔬菜|菜菜|沙拉|飲料|饮料|咖啡|冰淇淋|甜點|湯|汤)[^，。,.!！\s]{0,4}?(?:無限供應|无限供应|吃到飽|吃到饱|任食)"
                        r"|吃到飽的(?:青菜|蔬菜|小菜|沙拉|飲料|甜點)")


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
    t = _AYCE_SIDE.sub("", t)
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


_WALK_IN = re.compile(r"(?:無法|不可|不能|不接受|无法|不可以)(?:預約|預訂|预约|预订)|予約(?:受付)?不可|"
                      r"予約(?:を|は)受け付けて(?:いません|おりません)|(?:no reservations?|reservations? (?:is |are )?not )|예약 ?(?:불가|할 수 없)", re.I)
_BOOKABLE = re.compile(r"(?:可以|僅限|仅限)(?:預約|預訂|预约|预订)|予約可(?!否)|完全予約制|예약 가능", re.I)


def walk_in_only(info):
    """True when the place takes no booking at all, by phone or online, so people queue (many ramen shops).

    The policy must open with that. Refusing online bookings, or bookings for lunch only, says less."""
    info = info or {}
    policy = str(info.get("reservation_policy") or "").strip()
    refused = _WALK_IN.match(policy)
    return info.get("walk_in_only") is True or bool(refused and not _BOOKABLE.search(policy[refused.end():]))


def _online_booking(info, r=None):
    """Whether online booking is possible: True/False/None (unknown).
    Decided only from explicit reservation-policy text or a booking entry
    point; a missing entry on a localized page does not mean the Japanese
    site cannot book, so unknown returns None rather than a false negative."""
    info = info or {}
    policy = str(info.get("reservation_policy") or "").strip()
    low = policy.lower()
    if info.get("online_booking") is True and _BOOKABLE.match(policy):
        return True  # a later "this course by phone only" limits one course
    if any(w.lower() in low for w in _NO_BOOKING_WORDS):
        return False
    if "online_booking" in info and info["online_booking"] is None and not (r or {}).get("available_times"):
        return None  # the page was read and has no booking entry: "reservations accepted" may mean by phone
    if any(w.lower() in low for w in _YES_BOOKING_WORDS):
        return True
    if info.get("online_booking") is True or (r or {}).get("available_times"):
        return True
    if info.get("courses"):
        return True
    return None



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


def guests_say_ayce(info):
    """What guests wrote about eating all you can. Most pages abroad never say it themselves."""
    texts = [str(r.get("excerpt") or "") for r in (info or {}).get("reviews_recent") or () if isinstance(r, dict)]
    return [text for text in texts if _ayce_info(text)["food"]]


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


def pick_for_me(restaurants):
    """Pick-for-me follows the ranking: the top place wins unless it
    cannot be booked online at all. Unknown booking status does not
    demote it below a lower-ranked confirmed-bookable place — a tiny
    price gap or confirmed booking never outweighs rank, view and
    honours the ranking already weighed. Hours can arrive after the ranking, so a place that turned out
    to be closed at the asked time is passed over too."""
    rests = restaurants or []
    rests = [r for r in rests if (r.get("open_then") or {}).get("status") != "closed"] or rests
    if not rests:
        return None
    return (next((r for r in rests if r.get("online_booking") is not False), None)
            or rests[0])
