"""Which dishes guests name in their reviews, on every platform and in every language the catalogue knows.

A dish is the shop's own menu item or a name in the food catalogue, and a review has to contain it.
Nothing is guessed from a menu or a cuisine. The rating belongs to the visit, not to the dish.
"""
from functools import lru_cache
from itertools import zip_longest
import re
import unicodedata

from tabetai.storage.food_catalog import dish_entities

GOOD_VISIT = 3.5  # of 5, as for the dishes that praise wording names
_HANGUL, _HAN, _KANA, _THAI = "가-힣", "一-鿿", "ぁ-ヶー", "\u0e00-\u0e7f"
_BRACKETS = re.compile(r"[(（\[【〔<＜][^)）\]】〕>＞]*[)）\]】〕>＞]?")
_SIZE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:g|kg|ml|cl|l|oz|pcs?|p|人份|人前|克|個|个|件|隻|只|入|粒|貫|本|枚|인분|개|마리)?(?![a-z])", re.I)
# A set, a buffet or a drink of the house is an offer. Rice, water and side plates come with every meal.
_OFFER = re.compile(r"套餐|套票|自助|放題|放题|人餐|逍遙|コース|セット|プラン|飲み放題|食べ放題|코스|세트|뷔페|"
                    r"\b(?:set|menu|course|courses|buffet|package|lunch|dinner|brunch|voucher)\b|"
                    r"^(?:白飯|米飯|ライス|ご飯|공기밥|콜라|사이다|음료수?|소주|맥주|생맥주)$", re.I)
# Food words that name no dish: the review would only say that the guest ate.
_LOOSE = {"料理", "定食", "點心", "点心", "甜點", "甜点", "甜品", "小菜", "主菜", "火鍋料", "food", "dessert", "salad", "soup",
          "noodles", "rice", "chicken", "beef", "pork", "fish", "bread", "wine", "beer", "coffee", "tea", "cocktail",
          "고기", "음식", "안주", "요리", "반찬", "디저트", "술", "맥주", "소주", "커피", "酒", "お酒", "ビール", "ワイン", "コーヒー",
          "白飯", "米飯", "밥", "啤酒", "咖啡", "紅酒", "白酒", "葡萄酒", "water", "未知", "unknown", "不明",
          # A part of a course, whatever is served in it.
          "前菜", "先付", "先附", "向付", "向附", "留椀", "止椀", "強肴", "椀物", "碗物", "水物", "酒肴", "珍味", "甘味", "전채",
          # Dish names that are everyday words: 구워 주시고 (does for us), 누가 (who), 차이 (difference), 선데이 (Sunday),
          # 最中 (in the middle of), 八寸 (eight inches), クルマ (car), かしら (I wonder), savory (an adjective), two places.
          "주시", "누가", "차이", "사와", "자궁", "미장", "타진", "모모", "도사", "선데이", "면추가", "最中", "八寸", "提灯", "柳川", "八橋", "八桥",
          "クルマ", "かしら", "おばけ", "つなぎ", "なます", "れんと", "savory", "savoury", "hoppy", "arai"}
# A family such as 廣東料理 or 飲茶 is a kind of restaurant. 海老料理 is a kind of dish, but names none.
_KINDS = re.compile(r"(?:料理|飲茶|定食|甜點|湯品|麵類|糕點|洋食|中華|小餐館|潔食|飲食|美食|藥膳|小菜)$")
_PLAIN = {"dish_variant:rice", "beverage:mineral_water"}  # they come with any meal
# The catalogue has no Thai spellings yet. These are the dishes that menus and reviews in Thailand name most.
_THAI_NAMES = {
    "pad_thai": "ผัดไทย", "pad_see_ew": "ผัดซีอิ๊ว", "som_tam": "ส้มตำ", "tom_yum": "ต้มยำกุ้ง", "tom_kha_gai": "ต้มข่าไก่",
    "green_curry": "แกงเขียวหวาน", "massaman": "มัสมั่น", "mango_sticky": "ข้าวเหนียวมะม่วง", "satay": "สะเต๊ะ",
    "khao_soi": "ข้าวซอย", "w_khao_kha_moo": "ข้าวขาหมู", "khao_man_gai": "ข้าวมันไก่", "larb": "ลาบหมู",
    "w_thai_stir_fried_morning_glory": "ผัดผักบุ้ง", "w_panang_curry": "พะแนง", "red_curry": "แกงเผ็ด",
    "gapao": "ข้าวกะเพรา", "thai_basil": "ผัดกะเพรา", "oyster_omelet": "หอยทอด", "crab_fried_rice": "ข้าวผัดปู",
}
# Abroad these mean the Hainanese dish. The catalogue gives them to Japanese rice with chicken.
_USUAL = {word: "dish_variant:khao_man_gai" for word in ("chicken rice", "雞飯", "鸡饭")}
# The catalogue calls the dish by its Thai name in Japanese and Korean. Only a review in Thai means that one.
_HAINANESE = {"ja": "海南チキンライス", "ko": "하이난 치킨라이스"}
# Not eaten or not there: 못 먹다, 품절, sold out.
_MISSED = re.compile(r"^[^.!?\n。！？]{0,6}(?:못\s?먹|못\s?시|품절|없어서|沒吃到|没吃到|賣完|卖完|售罄|売り切れ|食べられなかった|หมด)|^[^.!?\n]{0,12}sold out", re.I)


def _plain(text):
    return unicodedata.normalize("NFKC", str(text or "")).casefold()


def _core(name):
    """A menu line without its size, brackets, numbers and pictures."""
    text = _SIZE.sub(" ", _BRACKETS.sub(" ", _plain(name)))
    return " ".join(re.sub(rf"[^\w\s&'{_THAI}・ー-]", " ", text).strip(" -_").split())


def _spelled(word):
    """The pattern that finds a name in a review, or None when it is too short to mean one dish."""
    letters = re.sub(r"\s", "", word)
    if word in _LOOSE or len(letters) < 2 or letters.isdigit():
        return None
    body = r"\s*".join(map(re.escape, word.split()))
    if re.search(rf"[{_HANGUL}]", word):  # particles follow a Korean word, so only its start is a boundary
        return body if len(letters) > 2 else rf"(?<![{_HANGUL}]){body}"
    if re.search(rf"[{_THAI}]", word):
        return body if len(letters) >= 5 else None
    if re.search(rf"[{_HAN}{_KANA}]", word):
        if not re.search(rf"[{_HAN}]", word):
            return rf"(?<![ァ-ヶー]){body}(?![ァ-ヶー])" if len(letters) > 2 else None
        return body
    if len(letters) < 4:
        return None
    return rf"(?<![a-z]){r'[\s-]+'.join(map(re.escape, word.split()))}(?:e?s)?(?![a-z])"


@lru_cache(maxsize=1)
def _catalogue():
    """{name without spaces: (pattern, food, labels)}, longest name first."""
    found = {}
    for key, labels, names in dish_entities():
        if key.startswith("dish_family:") and _KINDS.search(labels.get("zh-TW") or "") or "cuisine" in (labels.get("en") or "").lower():
            continue
        if key in _PLAIN:
            continue
        for name in (*names, *filter(None, [_THAI_NAMES.get(key.split(":")[1])]), *(word for word in _USUAL if _USUAL[word] == key)):
            word = " ".join(_plain(name).split())
            if pattern := _spelled(word):
                if _USUAL.get(word, key) == key:
                    found.setdefault(_squeeze(word), (pattern, key, labels))
    return dict(sorted(found.items(), key=lambda item: -len(item[0])))


def _menu_words(menu):
    """{word: menu line} with the last word of a Korean line too: guests write 삼겹살 for 설레임 삼겹살."""
    found = {}
    for item in menu:
        name = item.get("name") if isinstance(item, dict) else item
        core = _core(name)
        if not core or _OFFER.search(core):
            continue
        words = [core]
        last = core.split()[-1]
        if re.fullmatch(rf"[{_HANGUL}]{{3,}}", last):
            words.append(last)
        for word in words:
            if not re.search(rf"[{_HANGUL}{_HAN}{_KANA}{_THAI}]", word) and len(word.split()) < 2:
                continue  # one Latin word of a menu ("Sides", "Bread") is a heading as often as a dish
            found.setdefault(word, str(name).strip())
    return found


def dish_line(name):
    """A menu line as a guest would say it, in its own spelling."""
    text = _SIZE.sub(" ", _BRACKETS.sub(" ", str(name or "")))
    return " ".join(re.sub(rf"[^\w\s&'{_THAI}・ー-]", " ", text).strip(" -_").split()) or str(name or "").strip()


def _squeeze(word):
    return re.sub(r"[\s-]", "", word)


def named_dishes(texts, ratings=(), menu=(), shop=()):
    """[{name, labels?, mentions, positive?, mixed?, drink?}], most named first.

    `name` is the shop's own menu line, or the catalogue's name with `labels` by language.
    One review counts once for a dish, and the longest name wins: 牛肉麵 is not also 麵.
    A dish that only disappointed guests name is left out."""
    texts = [_plain(text) for text in texts or ()]
    if not any(texts):
        return []
    known = _catalogue()
    # The shop's own lines are looked for first, so 야채곱창 of its menu is not only 곱창.
    wanted = {_squeeze(word): (pattern, *known.get(_squeeze(word), (None, line, None))[1:])
              for word, line in sorted(_menu_words(menu).items(), key=lambda pair: -len(pair[0])) if (pattern := _spelled(word))}
    hidden = [re.escape(_plain(name)) for name in shop if name and len(name) > 1]
    signs = re.compile("|".join(sorted(hidden, key=len, reverse=True))) if hidden else None
    found, seen = {}, set()
    for text, rating in zip_longest(texts, ratings):
        if not text or text in seen:  # one guest's words can arrive from two reads
            continue
        seen.add(text)
        if signs:
            text = signs.sub(" ", text)
        packed, japanese, here = _squeeze(text), re.search(r"[ぁ-ヶ]", text), {}
        for words in (wanted, known):
            for word in [word for word in words if word in packed]:
                pattern, key, labels = words[word]
                hits = list(re.finditer(pattern, text))
                if any(not _MISSED.match(text[hit.end():]) for hit in hits):
                    said = labels and ({**labels, **_HAINANESE} if key == _USUAL["chicken rice"] and not re.search(f"[{_THAI}]|カオマン|카오만", word) else labels)
                    row = {"name": (labels.get("ja") or word) if labels else key, **({"labels": said} if labels else {}),
                           **({"drink": True} if key.startswith("beverage:") else {})}
                    if labels and not japanese and re.fullmatch(rf"[{_HAN}]+", word):
                        row["written"] = word  # 煎餅 of a Chinese review is not the Japanese cracker of that name
                    here.setdefault(key, row)
                for hit in reversed(hits):  # a shorter name inside this one is not a second dish
                    text = text[:hit.start()] + "\n" * len(hit[0]) + text[hit.end():]
        for key, row in here.items():
            kept = found.setdefault(key, {**row, "mentions": 0})
            kept["mentions"] += 1
            if isinstance(rating, (int, float)) and rating > 0:
                kept.setdefault("positive", 0)
                kept.setdefault("mixed", 0)
                kept["positive" if rating >= GOOD_VISIT else "mixed"] += 1
    rows = [row for row in found.values() if row.get("positive") or not row.get("mixed")]
    return sorted(rows, key=lambda row: (-row["mentions"], -row.get("positive", 0)))


def _joined(*lists):
    """The counts of different reviewers added up, by dish."""
    found = {}
    for row in (row for rows in lists for row in rows):
        kept = found.setdefault(row["name"], {**row, "mentions": 0, **{k: 0 for k in ("positive", "mixed") if k in row}})
        for key in ("mentions", "positive", "mixed"):
            if key in row:
                kept[key] = kept.get(key, 0) + row[key]
    return sorted(found.values(), key=lambda row: (-row["mentions"], -row.get("positive", 0)))


def card_dishes(row, info):
    """What guests name at one place, on its own platform and on Google Maps. A review is counted on one side only."""
    menu = [item for key in ("menu", "lunch_menu", "dishes") for item in info.get(key) or () if isinstance(item, (dict, str))]
    shop = (row.get("name"), info.get("venue_alias"))
    google = info.get("google") or {}
    lines = google.get("items") or ()
    # The newest reviews are more than the few lines that Google picks, and hold most of them.
    guests = ((google.get("review_union") or {}).get("aggregates") or {}).get("guest_dishes") or named_dishes(
        [x.get("original_text") or x.get("text") for x in lines], [x.get("rating") for x in lines], menu, shop)
    own = () if guests and (row.get("url") or "").startswith("https://www.google.com/maps") else info.get("reviews_recent") or ()
    return _joined(named_dishes([f"{x.get('title') or ''} {x.get('excerpt') or ''}" for x in own],
                                [x.get("rating") for x in own], menu, shop), guests)
