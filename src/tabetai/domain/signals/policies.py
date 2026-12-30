"""Restaurant evidence for policies."""
import re

from .offers import _CHILD_WORDS


from tabetai.domain.platforms import MAP_SOURCE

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


# Service-charge note: shown whenever it can be obtained. Detects service
# charge (percent), cover charge (amount), and otoshi (amount); when it cannot
# be obtained the card says confirm at booking; never invent a figure.
_SVC_DEFS = (
 ("service", "service_charge", ("サービス料", "サービス料金", "服務費", "服务费", "service charge", "servicecharge")),
 ("seat", "seat_charge", ("席料", "チャージ料", "チャージ", "cover charge", "座位費",
                          "音樂收費", "音乐收费", "music charge", "ミュージックチャージ")),
 ("otoshi", "otoshi", ("お通し", "突き出し", "小菜費", "お通し代")),
)


_SVC_INCLUDED = re.compile(r"含[稅税]?[及和與、]?服[務务][費费]|サービス料(?:・[^\s]{0,4})?込")
_SVC_PARTS = re.compile(r"\s+(?=(?:サービス料|チャージ)[：:\d])")
_SVC_CONDITION = re.compile(
    r"場合|のみ|個室|ランチ|ディナー|(?<!深)夜|昼|土日|平日|単品|アラカルト|含まれ|"
    r"僅限|仅限|酒吧時間|酒吧时间|BAR\s*TIME|バータイム|\d\s*[月/]\s*\d|不要|利用時|かかりません",
    re.I)
_SVC_MINIMUM = re.compile(r"ミニマム|最低料金|最低消費|最低消费|minimum", re.I)
_SVC_SEAT = re.compile(
    r"チャージ|席料|席代|座位費|座位费|音樂收費|音乐收费|ミュージック|music\s*charge|table\s*charge",
    re.I)
_SVC_SERVICE = re.compile(r"サービス料|服務費|服务费|service\s*charge", re.I)
_MENU_CHARGE = re.compile(
    r"^(?:※\s*)?(?:テーブルチャージ|チャージ料|席料|座位費|座位费|お通し|突き出し|小菜費|小菜费|チャージ)$")


_SVC_NONE = re.compile(
    r"なし|無し|無料|ノーチャージ|ございません|かかりません|(?:頂戴|いただ|頂)[^、。]{0,8}(?:ません|おりません)")
_SVC_NAME = re.compile(r"サービス料|チャージ|席料|席代|お通し|service\s*charge|music\s*charge|table\s*charge", re.I)
_SVC_FIGURE = re.compile(r"(\d+(?:\.\d+)?)\s*[%％]|[¥￥]\s*([\d,]+)|([\d,]+)\s*円")


def _own_figure(part):
    """The figure of a charge follows its name: in "tax 10%, starter 500 yen" it is the 500."""
    name = _SVC_NAME.search(part)
    return name and _SVC_FIGURE.search(part, name.start()) or _SVC_FIGURE.search(part)


def _charge_kind(part):
    """Charge type named by one page fragment, or None when it names no fee."""
    if _SVC_MINIMUM.search(part) and not re.search(r"テーブルチャージ|席料|お通し", part):
        return None, None
    if "お通し" in part or "小菜費" in part or "小菜费" in part:
        return "otoshi", "otoshi"
    if _SVC_SEAT.search(part) or (
            re.search(r"music|音樂|音乐|ミュージック", part, re.I)
            and re.search(r"charge|收費|收费|チャージ", part, re.I)):
        return "seat", "seat_charge"
    if _SVC_SERVICE.search(part):
        return "service", "service_charge"
    return None, None


def _noted_charges(note):
    """Read the charge field of a page: (items, whether it says there is no service charge)."""
    note = (note or "").strip()
    if re.fullmatch(r"(?:特に)?(?:なし|無し|無)[。.]?|(?:一切)?(?:頂|いただ|頂戴)[^、。]{0,8}ません[。.]?", note):
        return [], True
    items, no_service = [], False
    parts = [clause for part in _SVC_PARTS.split(note) for clause in (
        # "No service charge, starter 500 yen" states two things.
        re.split(r"[、。]", part) if _SVC_NONE.search(part) and _SVC_FIGURE.search(part) and "：" not in part else [part])]
    for part in parts:
        figure = _own_figure(part)
        # What comes with the charge, such as "(two starters included)", does not name it.
        head = part[:figure.start()] if figure else ""
        typ, label_key = _charge_kind(head if _SVC_NAME.search(head) else part)
        if not typ:
            continue
        if re.search(r"[：:]\s*(?:なし|無し|無料)|ございません", part) or (
                _SVC_NONE.search(part) and not _SVC_FIGURE.search(part)):
            no_service = no_service or typ == "service" or "サービス料" in part
            continue
        percent, *yen = figure.groups() if figure else (None,)
        yen = next(filter(None, yen), None)
        items.append({"type": typ, "label_key": label_key, "percent": float(percent) if percent else None,
                      "amount_jpy": int(yen.replace(",", "")) if yen else None,
                      "per_person": bool(re.search(r"[1１一]名|[1１一]人|おひとり様|/人", part)),
                      "conditional": bool(_SVC_CONDITION.search(part)) and "共に" not in part,
                      "evidence": part.strip()})
    return items, no_service


def _service_charge(info, course=None):
    """Returns {has_service_charge:True/False/None, percent, amount_jpy,
    per_person, items:[{type,label_key,percent,amount_jpy,per_person,conditional,evidence}],
    evidence}. None = not obtainable over plain HTTP, confirm at booking;
    False = the page explicitly says none/free."""
    info = info or {}
    texts = [info.get(k) for k in ("remarks", "budget", "reservation_policy", "seats", "hours")]
    for c in (info.get("courses") or []):
        texts += [c.get("name"), c.get("summary"), c.get("rule")]
    if course:
        texts += [course.get("name"), course.get("summary"), course.get("rule")]
    # A bar food page can list the table charge as its own priced line.
    for item in info.get("menu") or []:
        name = (item.get("name") or "").strip()
        if _MENU_CHARGE.match(name) and item.get("price_jpy"):
            texts.append(f"{name} {item['price_jpy']}円")
    texts = [t for t in texts if t]
    items, explicit_none = _noted_charges(info.get("service_charge_note"))
    for typ, label_key, words in () if items else _SVC_DEFS:
        for t in texts:
            low = t.lower()
            hit = next((w for w in words if w.lower() in low), None)
            if not hit: continue
            i = low.find(hit.lower())
            seg = t[max(0, i-25):i+len(hit)+45]
            if typ == "seat" and _SVC_MINIMUM.search(seg) and not re.search(r"テーブルチャージ|席料", seg):
                continue
            if re.search(r"(なし|無し|無料|不收|免收|no service charge|no cover)", seg, re.I):
                explicit_none = explicit_none or typ == "service"; continue
            if _SVC_INCLUDED.search(seg): continue
            after = t[i+len(hit):i+len(hit)+45]
            pct = re.search(r"(\d+(?:\.\d+)?)\s*[%％]", after) or re.search(r"(\d+(?:\.\d+)?)\s*[%％](?:の|として)?\s*$", t[max(0,i-12):i])
            amt = re.search(r"(?:¥|￥|JPY\s*)([\d,]+)|([\d,]+)\s*円", after)
            amount = int((amt.group(1) or amt.group(2)).replace(",", "")) if amt else None
            items.append({"type": typ, "label_key": label_key,
                          "percent": float(pct.group(1)) if pct else None,
                          "amount_jpy": amount,
                          "per_person": bool(re.search(r"(1名|一人|お一人|per person|/人)", after)),
                          "conditional": False,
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
# so the user brings cash instead of finding out at the door. A place that
# refuses cards but takes e-money or QR payment is not cash only.
_CASH_ONLY = ("現金のみ", "現金だけ", "現金払いのみ", "只收現金", "僅收現金", "只接受現金", "cash only", "현금만")
_NO_CARDS = ("カード不可", "カードは使えません", "カードはご利用頂けません", "カードはご利用いただけません",
              "カード: 利用不可",
              # Tabelog /tw wording: 不接受信用卡付款 contains 接受信用卡 as a
              # substring, so negations must be checked before _CARD_OK.
              "不接受信用卡", "不可刷卡", "無法使用信用卡", "不能刷卡")
_CARD_OK = ("カード可", "クレジットカード可", "カード利用可", "カード: 利用可", "可刷卡", "接受信用卡",
            "可信用卡付款", "可使用信用卡", "可以使用信用卡", "信用卡付款",
            "cards accepted", "credit cards accepted", "카드 가능")
# In the payment field a brand is named only when it is taken.
_CARD_BRANDS = re.compile(r"visa|master|jcb|amex|diners|マスター", re.I)
_OTHER_CASHLESS = re.compile(r"(?<!不)接受(?:電子貨幣|二維碼支付)|(?:電子マネー|QRコード決済): 利用可"
                             r"|suica|pasmo|icoca|quicpay|paypay|楽天ペイ|d払い|au pay", re.I)
_RAMEN_WORDS = ("ramen", "ラーメン", "拉麵", "拉面", "中華そば", "中華蕎麦", "つけ麺", "沾麵")


def _payment_info(info=None, genre=None, name=None, market=None):
    """Returns {cash_only:True/False/None, card_accepted, ramen, cash_warning, evidence}.
    cash_warning: "cash_only" | "no_cards" | "maybe_cash_only" | None."""
    info = info or {}
    texts = [info.get(k) for k in ("payment_methods", "remarks", "budget", "reservation_policy")]
    texts = [t for t in texts if t]
    joined = " ".join(texts)
    low = joined.lower()
    methods = info.get("payment_methods") or ""
    no_cards = any(w.lower() in low for w in _NO_CARDS)
    # Strip negated phrases first so 不接受信用卡付款 does not match 接受信用卡.
    low_pos = low
    for w in _NO_CARDS:
        low_pos = low_pos.replace(w.lower(), "")
    card_ok = any(w.lower() in low_pos for w in _CARD_OK) or (not no_cards and bool(_CARD_BRANDS.search(methods)))
    if any(w.lower() in low for w in _CASH_ONLY):
        cash_only = True
    elif no_cards:
        cash_only = not _OTHER_CASHLESS.search(methods)
    else:
        cash_only = False if card_ok else None
    hay = " ".join(str(x) for x in (genre, name, info.get("cuisine"), info.get("name")) if x).lower()
    ramen = any(w.lower() in hay for w in _RAMEN_WORDS)
    warning = ("cash_only" if cash_only else "no_cards" if no_cards and not card_ok else
               "maybe_cash_only" if (ramen and cash_only is None and info.get("provider") != MAP_SOURCE and market in (None, "JP")) else None)  # a habit in Japan
    return {"cash_only": cash_only, "card_accepted": card_ok, "ramen": ramen,
            "cash_warning": warning, "evidence": joined[:200] or None}
