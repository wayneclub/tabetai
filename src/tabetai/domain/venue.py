"""Whether two providers mean the same restaurant.

A wrong match can send someone to the wrong door, and a missed one only shows a
place twice, so anything short of proof is "possible". Distances are starting values.
"""

import math
import re
import unicodedata
from functools import lru_cache
from os.path import commonprefix
from statistics import median

from tabetai.domain.cuisines import CUISINES
from tabetai.domain.street_address import street_evidence
from tabetai.domain.venue_aliases import BRANCHES, BRANDS

SAME_PIN_M = 5
SAME_SPOT_M = 50
SAME_BLOCK_M = 300
_BRANCH = re.compile(r"(?:^|[\s(\[【])([^\s(\[【]+店|本店)[)\]】]?$|(本店|\d+号店)$")
_JAPANESE = re.compile(r"[぀-ヿ㐀-鿿]")


def without_accents(text):
    """Lower-case Latin letters without accents and apostrophes. Other scripts stay as they are: Café, Roberto's, Phở."""
    text = re.sub(r"(?<=\w)['’](?=\w)", "", text)
    plain = re.sub(r"(?<=[a-z])[\u0300-\u036f]+", "", unicodedata.normalize("NFD", text.casefold())).replace("đ", "d")
    return unicodedata.normalize("NFC", plain)


def _label(text):
    """Fold punctuation, width and known orthographic variants before comparing branches."""
    return re.sub(r"[\W_・]+", "", text).replace("髙", "高").replace("ジェイアール", "jr")


# One character as Japan, Taiwan and China write it: 夏慕尼鉄板燒 and 夏慕尼鐵板燒 are one shop.
_ONE_SPELLING = str.maketrans({other: first for first, *others in (
    "鉄鐵铁 焼燒烧 黒黑 竜龍龙 寿壽 亜亞亚 沢澤泽 浜濱滨 辺邊边 斎齋斋 斉齊齐 広廣广 国國 豊豐丰 桜櫻樱 恵惠 鶏雞鷄鸡 麺麵"
    " 台臺 鴨鸭 興兴 宮宫 浅淺 総總总 塩鹽盐 巻卷 気氣气 楽樂乐 栄榮荣 円圓圆 鍋锅 飯饭 館馆 園园 東东 門门 蔵藏 滝瀧 湯汤").split() for other in others})


@lru_cache(maxsize=2048)
def _parts(name):
    """(name without spaces, marks or branch; the branch, if it names one)."""
    text = without_accents(unicodedata.normalize("NFKC", name or ""))
    text = re.sub(r"\(([^() ]+店)\)$", r" \1", text)
    text = re.sub(r"^restaurant\s+(?=\w+\s+\w+)", "", text)
    # Listings add slogans and readings in brackets: 【個室完備】, 一蘭 (いちらん).
    text = (re.sub(r"【[^】]*】|\([^)]*\)", " ", text).strip() or text).strip()
    # A separator may mark the start of a branch even when there is no space.
    text = re.sub(r"[|｜]+", " ", text).strip()
    if re.search(r"[\u4e00-\u9fff]", text):
        # The Korean name beside the Chinese one is the same name again: 兩餐 두끼.
        text = re.sub(r"[\uac00-\ud7a3]+", " ", text).strip()
    found = _BRANCH.search(text)
    branch = (found.group(1) or found.group(2)) if found and found.start() > 0 else ""
    core = text[: found.start()] if branch else text
    core, branch = _label(core), _label(branch)
    return tuple(known.get(part, part).translate(_ONE_SPELLING) for known, part in ((BRANDS, core), (BRANCHES, branch)))


def brand(name):
    """The name without its branch and without the kind of food before it: 燒肉乃 富士吉 and 富士吉 別館 are both 富士吉.

    Only good enough to spread a list. Two shops may share it."""
    name = re.split(r"\s+@|@\s+", (name or "").strip())[0] or name  # "OK Chicken Rice @ Yishun"
    words = unicodedata.normalize("NFKC", name or "").casefold().split()
    while len(words) > 1 and _ANNEX.fullmatch(words[-1]):
        words.pop()
    while len(words) > 1 and any(_label(word).translate(_ONE_SPELLING).startswith(_kinds()) for word in words[:1]):
        # A short rest such as A5 is no name.
        if len(_parts(" ".join(words[1:]))[0]) < 3:
            break
        words.pop(0)
    return _parts(" ".join(words))[0]


_ANNEX = re.compile(r"別館|本館|新館|別邸|はなれ|離れ|annex")


@lru_cache(maxsize=1)
def _kinds():
    """Names of cuisines, as a shop puts them before its own name."""
    return tuple({_label(word.casefold()).translate(_ONE_SPELLING) for words in CUISINES.values() for word in words
                  if len(word) > 1 and not word.isascii()} | {"味噌ラーメン", "炭火焼肉"})


# 台中北屯店 is 北屯店 with its city. 西新宿店 is not 新宿店, so only these cities may be left out.
_CITY_FIRST = re.compile(r"^(台北|新北|桃園|台中|台南|高雄|基隆|新竹|嘉義)(?=..+店)")


def _two_branches(a, b):
    """Both name a branch, and not the same one."""
    return bool(a and b and a != b and _CITY_FIRST.sub("", a) != b and a != _CITY_FIRST.sub("", b))


def _names(a, b):
    """equal, similar, unknown (cannot be compared) or different."""
    (left, left_branch), (right, right_branch) = _parts(a), _parts(b)
    if not left or not right or bool(_JAPANESE.search(left)) != bool(_JAPANESE.search(right)):
        return "unknown"
    if left + left_branch == right + right_branch:
        return "equal"  # the whole name is the same, wherever each page puts its spaces
    if _two_branches(left_branch, right_branch):
        return "different"
    if left == right:
        return "equal"
    short, long = sorted((left, right), key=len)
    return "similar" if len(short) >= 2 and short in long else "different"


_KANA = re.compile(r"[぀-ヿ]+")
_KANJI = re.compile(r"[㐀-鿿]+")
_SHARED_DESK = re.compile(r"ホテル|hotel|旅館|飯店|酒店", re.I)


def _one_reading(a, b):
    """One name with its middle in kana on one page and in kanji on the other: かんべえ, 官兵衛."""
    x, y = (_label(unicodedata.normalize("NFKC", name).casefold()) for name in (a, b))
    head = len(commonprefix([x, y]))
    tail = len(commonprefix([x[head:][::-1], y[head:][::-1]]))
    if head < 2 or tail < 2:
        return False
    x, y = x[head : len(x) - tail], y[head : len(y) - tail]
    if _KANJI.fullmatch(x):
        x, y = y, x
    return bool(_KANA.fullmatch(x) and _KANJI.fullmatch(y)) and len(y) <= len(x) <= 4 * len(y)


def similar_name(a, b):
    """The names could be one restaurant. Position or phone has to prove it."""
    return _names(a, b) in ("equal", "similar")


def near_the_rest(rows):
    """`rows` without the few that lie far outside the area where the others are. A site's text search adds such places.

    The spread of the list itself sets the limit, so a search over a whole region keeps everything."""
    placed = [r for r in rows if (r.get("geo") or {}).get("lat") is not None and r["geo"].get("lng") is not None]
    if len(placed) < 8:
        return rows
    center = {key: median(r["geo"][key] for r in placed) for key in ("lat", "lng")}
    away = {id(r): distance_m(r["geo"], center) for r in placed}
    limit = max(6000, 4 * median(away.values()))
    return [r for r in rows if away.get(id(r), 0) <= limit]


def distance_m(a, b):
    """Metres between two {"lat", "lng"} positions, or None."""
    try:
        lat1, lng1, lat2, lng2 = (math.radians(float(v)) for v in (a["lat"], a["lng"], b["lat"], b["lng"]))
    except (TypeError, KeyError, ValueError):
        return None
    x = (lng2 - lng1) * math.cos((lat1 + lat2) / 2)
    return 6371000 * math.hypot(x, lat2 - lat1)


def _digits(phone):
    return _known_number(str(phone or ""))


@lru_cache(maxsize=2048)
def _known_number(phone):
    number = given = re.sub(r"\D", "", unicodedata.normalize("NFKC", phone))
    if number.startswith("81"):
        number = "0" + number[2:].lstrip("0")
    if re.fullmatch(r"0[1-9]\d{8,9}|050\d{9}", number):  # Korean platforms give a shop a number of 12 digits
        return number
    american = re.fullmatch(r"1?([2-9]\d{2}[2-9]\d{6})", given)
    return "1" + american[1] if american else ""


def phone_number(phone):
    """Digits of a Japanese number in its domestic form, of a North American one with its 1, or empty."""
    return _digits(phone)


def _intl_parts(phone):
    """(is_international, digits) with IDD ``00`` and European ``(0)`` trunk prefix stripped."""
    raw = unicodedata.normalize("NFKC", str(phone or "")).strip()
    is_intl = raw.startswith("+") or raw.startswith("00")
    cleaned = re.sub(r"\(\s*0\s*\)", "", raw)
    digits = re.sub(r"\D", "", cleaned)
    if raw.startswith("00") and digits.startswith("00"):
        digits = digits[2:]
    if is_intl:  # "+84 0902 745 748" keeps the zero that is only dialled inside Vietnam
        digits = re.sub(r"^840(?=\d{9,10}$)", "84", digits)
    return is_intl, digits


def same_phone(a, b):
    one, other = _digits(a), _digits(b)
    if one and other:
        return one == other
    # Elsewhere one page writes +886 7 241 8888, +33 (0)1 42 68 55 00, 0033142685500, or 01 42 68 55 00.
    intl_a, digits_a = _intl_parts(a)
    intl_b, digits_b = _intl_parts(b)
    if intl_a == intl_b:
        return len(digits_a) >= 8 and digits_a == digits_b
    full, home = (digits_a, digits_b) if intl_a else (digits_b, digits_a)
    home = home.lstrip("0")
    return len(home) >= 8 and full.endswith(home) and 1 <= len(full) - len(home) <= 3


_LABELS = ("name_ja", "venue_alias", "name", "name_ko", "name_zh", "name_en", "name_th", "name_fr")


def names(row):
    """Prefer the original Japanese label while keeping explicit alternate spellings."""
    return _ordered(*[value for key in _LABELS if isinstance(value := row.get(key), str)])


# A long list is compared pair by pair, so what follows from the labels alone is worked out once.
@lru_cache(maxsize=2048)
def _ordered(*labels):
    found = dict.fromkeys(label.strip() for label in labels if label.strip())
    return tuple(sorted(found, key=lambda label: not _JAPANESE.search(label)))


def _own_names(row):
    return _own_labels(names(row))


@lru_cache(maxsize=2048)
def _own_labels(names):
    """Labels without the hotel, area or kind some listings add: 花暦／ホテル, 和食「花暦」, Edge @ Pan Pacific."""
    found = list(names)
    for label in names:
        head = re.split(r"\s*／\s*|\s+/\s+", label)[0]
        quoted = re.findall(r"「([^」]+)」", head)
        found += [head, *quoted] if len(quoted) == 1 else [head]
        found.append(re.split(r"\s+@|@\s+", label.strip())[0])  # "Eat@ease" is one name
    return tuple(dict.fromkeys(name for name in found if len(_label(name)) >= 2))


@lru_cache(maxsize=2048)
def _joined_labels(names):
    labels = list(names)
    # Some detail pages concatenate the two names in either order.
    for left in names:
        for right in names:
            if left != right and bool(_JAPANESE.search(left)) != bool(_JAPANESE.search(right)):
                labels.append(left + " " + right)
            # Others give the joined name and only one of its halves. The rest is the other name.
            for rest in (left.removeprefix(right), left.removesuffix(right)):
                rest = rest.strip()
                if rest != left and len(rest) >= 3 and bool(_JAPANESE.search(rest)) != bool(_JAPANESE.search(right)):
                    labels.append(rest)
    return tuple(labels)


def same_fact(key, a, b):
    """Two spellings of one phone number, or two pins on one door, are not a disagreement."""
    if key == "telephone":
        return a == b or bool(_digits(a)) and _digits(a) == _digits(b)
    if key == "geo":
        apart = distance_m(a, b)
        return a == b or apart is not None and apart <= SAME_SPOT_M
    return a == b


_STREET_WORDS = {"street": "st", "avenue": "ave", "boulevard": "blvd", "road": "rd", "drive": "dr", "place": "pl",
                 "square": "sq", "lane": "ln", "highway": "hwy", "east": "e", "west": "w", "north": "n", "south": "s"}
_SIDES = {"e", "w", "n", "s"}


def _street_line(address):
    """The number and street of a western address: "205 E Houston St, New York" -> ("205", {"e"}, {"houston", "st"})."""
    line = re.split(r"\s*,\s*|\s+(?:#|ste\b|suite\b|unit\b|fl\b)", str(address or "").casefold())[0]
    words = tuple(_STREET_WORDS.get(word, word) for word in re.findall(r"\w+", line))
    if len(words) < 2 or not words[0][0].isdigit():
        return None
    return words[0], {w for w in words[1:] if w in _SIDES}, {w for w in words[1:] if w not in _SIDES}


def _same_street_line(a, b):
    """One site may leave out the side of the street or part of its name. Two different sides are two doors."""
    left, right = _street_line(a), _street_line(b)
    return bool(left and right and left[0] == right[0] and (left[1] & right[1] or not left[1] or not right[1])
                and left[2] and right[2] and (left[2] <= right[2] or right[2] <= left[2]))


def linked_listing(place, page):
    """Whether a page that the place itself links to is about it. The link is strong, so little more is asked."""
    return bool(related_names(place, page) or same_phone(place.get("telephone"), page.get("telephone")))


def international_street(a, b):
    """Leave Japanese blocks to the dedicated floor and chome rules."""
    if a.get("market") == "JP" or b.get("market") == "JP":
        return None
    return street_evidence(a.get("address_ko") or a.get("address"), b.get("address_ko") or b.get("address"))


def identity_conflict(a, b):
    """An ID is local to its market, provider and listing namespace."""
    for key in ("market", "branch", "floor", "ward"):
        if a.get(key) and b.get(key) and str(a[key]).strip() != str(b[key]).strip():
            return True
    if international_street(a, b) is False:
        return True
    if a.get("provider") and a["provider"] == b.get("provider"):
        if a.get("namespace") != b.get("namespace"):
            return True
        if a.get("id") and b.get("id") and str(a["id"]) != str(b["id"]):
            return True
    return False


def same_listing(a, b):
    """The same restaurant on two sites outside Japan: related names, and one phone, street number or spot."""
    apart = distance_m(a.get("geo"), b.get("geo"))
    if identity_conflict(a, b):
        return False
    first = [{label.split()[0].casefold() for label in names(row)} for row in (a, b)]
    if (apart is not None and apart <= SAME_SPOT_M and first[0] & first[1]
            and same_phone(a.get("telephone"), b.get("telephone"))):
        return True  # "STK Steakhouse" and "STK - Chicago"
    proven = same_place(a, b)
    if proven is not None:
        return proven
    return related_names(a, b) and (same_phone(a.get("telephone"), b.get("telephone"))
                                    or _same_street_line(a.get("address"), b.get("address")))


def related_names(a, b):
    return any(similar_name(x, y) or _one_reading(x, y) for x in names(a) for y in names(b))


_LEVEL = r"(B|地下)?([0-9]{1,2})"
_FLOORS = re.compile(rf"(?<![0-9-]){_LEVEL}\s*(?:F|階)?\s*[-~〜・,、&]\s*{_LEVEL}\s*(?:F|階)(?![0-9])")
_FLOOR = re.compile(rf"(?<![0-9]){_LEVEL}\s*(?:F|階)(?![0-9])")


def _floors(text):
    """(match, every floor it names). A shop on 1-2F is also the shop on 1F."""

    def level(basement, number):
        return -int(number) if basement else int(number)

    for m in _FLOORS.finditer(text):
        low, high = level(m[1], m[2]), level(m[3], m[4])
        if low < high:
            return m, frozenset(range(low, high + 1)) - {0}
    m = _FLOOR.search(text)
    return m, frozenset([level(m[1], m[2])]) if m else frozenset()


@lru_cache(maxsize=2048)
def _address_parts(address):
    """(floors, ward, street, block). Empty parts prove nothing."""
    text = unicodedata.normalize("NFKC", address).upper()
    floor, floors = _floors(text)
    if floor:
        text = text[: floor.start()] + "/" + text[floor.end() :]
    # Keep a building number separate from the final street number.
    text = re.sub(r"(?<=\d)\s+(?=\d)", "/", text)
    text = re.sub(r"[−‐‑–—ー](?=\d)", "-", re.sub(r"\s+", "", text))
    text = re.sub(r"〒?\d{3}-\d{4}(?!\d)", "", text)
    ward = re.search(r"([一-龥]{1,6}区)", re.sub(r"(?<=\d)[號号]", "/", text))
    text = re.sub(
        r"(?<![一二三四五六七八九十])[一二三四五六七八九十](?=丁目)",
        lambda m: str("〇一二三四五六七八九十".index(m[0])),
        text,
    )
    text = re.sub("丁目|番地?|号", "-", text)
    block = re.search(r"([一-龥ぁ-んァ-ヶ]+)(\d+-\d+-\d+)", text)
    street = re.split("[市区]", block[1])[-1] if block else ""
    return (
        floors,
        ward[1].split("市")[-1].split("都")[-1] if ward else "",
        street,
        block[2] if block else "",
    )


def same_address(a, b):
    """The same floor, street and number. A page that leaves one out proves nothing."""
    left, right = _address_parts(str(a or "")), _address_parts(str(b or ""))
    return all(left) and left == right


def _same_contact_address(a, b):
    return same_address(a.get("address"), b.get("address")) or international_street(a, b) is True


def _is_virtual_phone(phone):
    text = unicodedata.normalize("NFKC", str(phone or "")).strip()
    digits = _digits(text)
    return digits.startswith("050") or bool(re.match(r"^(?:\+81\s*50|050)", text))


def proven_by_contact(a, b):
    """"phone", "address" or None, for a page without a position.

    A similar name still has to agree, because a shared building or number can hold several restaurants.
    Outside hotels, one number on one floor is one shop, whatever script each page writes its name in."""
    hotel = any(_SHARED_DESK.search(f"{names(row)} {row.get('address')}") for row in (a, b))
    if (not hotel and same_phone(a.get("telephone"), b.get("telephone"))
            and not _is_virtual_phone(a.get("telephone"))
            and _same_contact_address(a, b)):
        return "phone"
    if same_place(a, b) is False or not any(similar_name(x, y) for x in names(a) for y in names(b)):
        return None
    if same_phone(a.get("telephone"), b.get("telephone")):
        return "phone"
    # Two shops of one brand can share a floor or door. Only a platform's own 050 number may differ.
    phone_a, phone_b = str(a.get("telephone") or "").strip(), str(b.get("telephone") or "").strip()
    if phone_a and phone_b and not _is_virtual_phone(phone_a) and not _is_virtual_phone(phone_b):
        return None
    return "address" if _same_contact_address(a, b) else None


def phone_would_prove(a, b):
    """Equal names near each other, where one side has not given its phone yet."""
    if bool(_digits(a.get("telephone"))) == bool(_digits(b.get("telephone"))):
        return False
    return any(_names(x, y) == "equal" for x in _own_names(a) for y in _own_names(b))


def can_prove_same_place(row):
    """A necessary condition for same_place to return True, never a match by itself."""
    return bool(row.get("geo") or row.get("address") or row.get("address_ko"))


def _joint_brand(label):
    # Preserve both brands. Only the separator varies between catalogs.
    parts = re.fullmatch(r"([一-鿿]{2,})\s*[&＆xX×]\s*([一-鿿]{2,})", label)
    return parts.groups() if parts else None


def expanded_label(a, b):
    """A name containing one extra food descriptor, keeping both ends intact."""
    for left in names(a):
        for right in names(b):
            if (joint := _joint_brand(left)) and joint == _joint_brand(right):
                return True
            if not left.isascii() or not right.isascii():
                continue
            short, long = sorted((re.findall(r"[a-z0-9]+", x.casefold()) for x in (left, right)), key=len)
            if len(short) < 3 or len(long) != len(short) + 1:
                continue
            if any(long[i] in {"roasters", "kambing", "restaurant", "cafe"}
                   and long[:i] + long[i+1:] == short for i in range(1, len(long)-1)):
                return True
    return False


def _italian_pizzeria(a, b):
    """Require a shared brand and exact street entrance for differing pizza labels."""
    def evidence(row):
        address = str(row.get("address") or "").casefold()
        door = re.match(r"(via [^,0-9]+?),? +(\d+[a-z]?)(?=,|$)", address)
        if not door or re.search(r"\b(?:interno|piano|scala|hotel|suite)\b", address):
            return None
        label = re.match(r"^([\w'’]+(?: +[\w'’]+)+) +(?:pizza espressa$|pizzeria restaurant(?: - .+)?$)",
                         str(row.get("name") or "").casefold())
        return (door.groups(), label[1]) if label and len(label[1]) >= 8 else None

    left = evidence(a)
    return bool(left and left == evidence(b))


def _expanded_name(a, b, apart):
    if apart is None or apart > 80 or not same_phone(a.get("telephone"), b.get("telephone")):
        return False
    if _italian_pizzeria(a, b):
        return True
    if apart > 20:
        return False
    for row in (a, b):
        address = str(row.get("address") or "")
        if not address or _SHARED_DESK.search(f"{names(row)} {address}") or re.search(r"\b(?:unit|suite|mall)\b", address, re.I):
            return False
    # Both street numbers must corroborate the pin, including where a
    # provider prefixes the number with a road name.
    numbers = [re.search(r"(?<![0-9])[0-9]{1,5}(?![0-9])", str(row["address"])) for row in (a, b)]
    return all(numbers) and numbers[0][0] == numbers[1][0] and expanded_label(a, b)


def _named_by_its_street(a, b):
    """Whether one name is the other plus the street of their one door: "El Social - Hernan Cortes" and "El Social"."""
    def plain(text):
        return _label(without_accents(str(text or "")).casefold())

    def door(row):  # Europe writes the number first or last: "Calle de Hernán Cortés, 19, 28004 Madrid"
        found = re.search(r"\b\d{1,4}[a-z]?\b", str(row.get("address") or "").casefold())
        return found and found[0]

    if not door(a) or door(a) != door(b):
        return False
    for row, other in ((a, b), (b, a)):
        for name in names(row):
            head, dash, street = name.rpartition(" - ")
            if dash and len(plain(street)) >= 5 and all(plain(street) in plain(x.get("address")) for x in (a, b)) and any(
                    plain(head) == plain(known) for known in names(other)):
                return True
    return False


def same_place(a, b):
    """True when proven, False for conflicts, None when only possible."""
    if identity_conflict(a, b):
        return False
    # Cheap checks first: a long list is compared pair by pair.
    apart = distance_m(a.get("geo"), b.get("geo"))
    if apart is not None and apart > SAME_BLOCK_M:
        return False
    left_names, right_names = names(a), names(b)
    pairs = [(_names(x, y), x, y) for x in _joined_labels(left_names) for y in _joined_labels(right_names)]
    # Only a full match counts: part of a name plus a hotel's shared phone proves nothing.
    pairs += [("equal", x, y) for x in _own_labels(left_names) for y in _own_labels(right_names) if _names(x, y) == "equal"]
    reading = bool(pairs) and all(n == "different" for n, _, _ in pairs)
    expanded = reading and _expanded_name(a, b, apart)
    if reading and not expanded and not any(_one_reading(x, y) for _, x, y in pairs):
        return False
    parts = [(_parts(x), _parts(y)) for x in left_names for y in right_names]
    # One name shared down to the branch settles it: another label may be a translation of it.
    if not any(x == y and x[1] for x, y in parts) and any(
        x[0] == y[0] and _two_branches(x[1], y[1]) for x, y in parts
    ):
        return False
    left, right = (_address_parts(str(row.get("address") or "")) for row in (a, b))
    if left[0] and right[0] and not left[0] & right[0] or left[1] and right[1] and left[1] != right[1]:
        return False
    phone, other_phone = _digits(a.get("telephone")), _digits(b.get("telephone"))
    phones_equal = bool(phone and phone == other_phone) or bool(
        a.get("telephone") and b.get("telephone") and same_phone(a["telephone"], b["telephone"]))
    same_street = bool(left[2] and left[2] == right[2])
    if expanded:
        return True
    if reading:
        # Everything else has to agree. Restaurants in one hotel share its phone, door and pin.
        hotel = any(_SHARED_DESK.search(f"{names(row)} {row.get('address')}") for row in (a, b))
        door = same_street and left[3] == right[3] and apart is not None and apart <= SAME_SPOT_M
        return True if phones_equal and door and not hotel else None
    if (apart is not None and apart <= SAME_PIN_M and "JP" not in (a.get("market"), b.get("market"))
            and _named_by_its_street(a, b)):
        return True  # one door and one pin: a booking site often lists a number of its own
    if same_street and left[3] != right[3]:
        # Listings misprint the last number. The same full name on the same spot is one shop.
        misprint = (
            apart is not None
            and apart <= SAME_PIN_M
            and left[3].rsplit("-", 1)[0] == right[3].rsplit("-", 1)[0]
            and any(relation == "equal" and _parts(x) == _parts(y) for relation, x, y in pairs)
        )
        if not misprint:
            return False
        return True if phones_equal or not (phone and other_phone) else None
    if not same_street and international_street(a, b) is True:
        # Full names include the branch. A street match cannot reconcile
        # unrelated shops in a mall or two contradictory contact numbers.
        full = any(_label(x.casefold()) == _label(y.casefold()) and _label(x) for x in left_names for y in right_names)
        if a.get("telephone") and b.get("telephone") and not phones_equal:
            return None
        if full:
            return True
    if apart is None:
        if same_street and phones_equal and any(n == "equal" for n, _, _ in pairs):
            return True
        return None
    for relation, x, y in pairs:
        if relation == "equal" and (apart <= SAME_SPOT_M or _parts(x)[1] and _parts(y)[1]):
            return True
        if relation in ("similar", "equal") and phones_equal:
            return True
    return None
