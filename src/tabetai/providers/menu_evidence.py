"""Dated public menu observations. Never fetch a URL supplied by a listing."""
from datetime import date, datetime, timezone

# Exact branch, market, canonical food, name guard, scope, title and public source.
_OBSERVED = date(2026, 12, 29)
_MENUS = {
    "ChIJa8iqhL2rQjQRwazuvMUg4zE": ("TW", "beef_noodle_soup", "總裁牛肉麵", "item", "五寶牛肉麵套餐",
        "https://aws.feds.com.tw/teams/55/Food/Detail/469"),
    "ChIJYZneYACrQjQRR2Ht0FEC6eI": ("TW", "popcorn_chicken", "台灣香鹽酥雞", "delivery_item", "無骨鹹酥雞",
        "https://www.ubereats.com/tw/store/%E5%8F%B0%E7%81%A3%E9%A6%99%E9%B9%B9%E9%85%A5%E9%9B%9E/RUmC7GgLVVy-XjSeUfirUQ"),
    "ChIJOWcNlHWrQjQR96ajR_PP3c0": ("TW", "bubble_tea", "一手私藏世界紅茶", "delivery_item", "錫蘭珍珠茶拿鐵",
        "https://www.foodpanda.com.tw/restaurant/p7c3/shou-si-cang-shi-jie-hong-cha-xin-yi-shi-mao-dian-p7c3"),
    "ChIJEx7kTCNawokRCpJ7Z5FMIHA": ("US", "steak", "MarkJoseph Steakhouse", "item", "BONE-IN SIRLOIN STEAK",
        "https://www.markjosephsteakhouse.com/dinner-menu"),
    "ChIJFQ55zVdYwokRUyAEIvUGfHw": ("US", "steak", "Gallagher", "item", "Rib Steak",
        "https://www.gallaghersnysteakhouse.com/menus-new-york/"),
    "ChIJkdmV0hdbwokRBkjUsD5xL5Y": ("US", "buffalo_wings", "Blue Haven South", "option", "Wings",
        "https://south.bluehavennyc.com/new-york-city-financial-district-blue-haven-south-food-menu"),
    "ChIJASNUNhhawokRxjhQOn8XYPc": ("US", "milkshake", "Shake Shack", "delivery_item", "Vanilla Shake",
        "https://www.ubereats.com/store/shake-shack-fulton-transit-center/qurxQ_IzTQaWOKnRf5Hp9w"),
    "ChIJ2XpA67CrQjQRFu-iyWcw0z0": ("TW", "beef_noodle_soup", "段純貞", "delivery_item", "紅燒招牌牛肉麵",
        "https://www.ubereats.com/tw/store/%E6%AE%B5%E7%B4%94%E8%B2%9E-%E4%BF%A1%E7%BE%A9%E5%A8%81%E7%A7%80%E5%BA%97/WG4kX-KITZS9AoNrEbGwkw"),
    "ChIJE8cCzx6rQjQR4tqM11-I4-c": ("TW", "popcorn_chicken", "鍾記蒜味鹹酥雞", "delivery_item", "蒜香鹹酥雞",
        "https://www.foodpanda.com.tw/restaurant/l231/zhong-ji-suan-xiang-xian-su-ji-tai-bei-wu-xing-dian"),
    "ChIJfzUD4QJbwokRAZ0n7-0CxuM": ("US", "steak", "Brooklyn Chop House", "item", "12 oz. Hanger Steak",
        "https://www.brooklynchophouse.com/brooklyn-chop-house/"),
    "ChIJm8CZ2Kcb2jERY4J8kpDUclQ": ("SG", "chicken_rice", "Hao ji Hainanese Chicken Rice", "delivery_item", "Steamed Chicken Rice",
        "https://www.foodpanda.sg/restaurant/cogx/hao-ji-hainanese-chicken-rice-empress-market"),
    "ChIJxU5YeBaZ4jARvm8EVZYGjGk": ("TH", "pad_thai", "Thipsamai", "item", "Superb Padthai",
        "https://thipsamai.com/"),
    "ChIJYXuA_iXL1IkR9DKwbId2cW8": ("CA", "poutine", "Poutine Delight", "delivery_item", "Original Poutine",
        "https://www.skipthedishes.com/poutine-delight-415-parliament-street"),
    "ChIJiYa6_8U0K4gRfxad2bK7mLs": ("CA", "poutine", "Sin & Redemption", "delivery_item", "Belgian Poutine",
        "https://www.skipthedishes.com/sin-and-redemption"),
    "ChIJme4A6d5bwokR7QwUdTNRp5E": ("US", "buffalo_wings", "Brickyard", "option", "Chicken Wings",
        "https://brickyardbarnyc.com/new-york-city-brickyard-craft-kitchen-and-bar-food-menu"),
    "ChIJV1VdJB9awokRsucxnGK_eTE": ("US", "buffalo_wings", "Mudville", "option", "Wings",
        "https://www.mudvilleny.com/menu"),
    "ChIJsYx1l8erQjQRRoxmTNfGFoU": ("TW", "bubble_tea", "COMEBUYTEA", "delivery_item", "頂級錫蘭鮮奶茶波霸Q珍珠",
        "https://www.ubereats.com/tw/store/comebuytea-%E4%BF%A1%E7%BE%A9%E5%A8%81%E7%A7%80/rW4vgB7cRlSBhcX12JukxQ"),
    "ChIJRbp8aGhbwokRdld3no39YYo": ("US", "milkshake", "Burger Village", "delivery_item", "Vanilla Shake",
        "https://perkchops.com/product/burger-village-120-church-st-new-york-ny-10007/takeout-menu/shakes/vanilla-shake"),
    "ChIJ4e0U0T8xK4gReFdgHenre6E": ("CA", "poutine", "Poutine Hub", "delivery_item", "Classic Poutine",
        "https://www.ubereats.com/ca/store/poutine-hub-%C2%B7-dundas/IHf4zjWrU1StJAZNMyuWlA"),
    "ChIJrUzgX001K4gRtD6p0Kv9sZQ": ("CA", "poutine", "Smoke Shack Poutine", "delivery_item", "Smokes Classic Poutine",
        "https://www.skipthedishes.com/smoke-shack-poutine"),
    "ChIJ_xPnbug0K4gRqWC-uIhUmuw": ("CA", "poutine", "NomNomNom Poutine", "section", "Poutine",
        "https://nomnomnom.ca/"),
    "ChIJiSJtYc81K4gRnCjPibdgXmk": ("CA", "poutine", "BIGBELLY", "section", "Poutine",
        "https://www.bigbellygreek.com/"),
    "ChIJY8OzHe01K4gR93p-bCI-Vs0": ("CA", "poutine", "Jaffna Street Food", "item", "Classic poutine",
        "https://jaffnastreetfood.com/"),
    "ChIJX6jLpdU1K4gRE-_wl8DkVhg": ("CA", "poutine", "RUDY", "brand_menu", "Poutine",
        "https://www.rudyresto.com/"),
    "ChIJLbNPx9E0K4gRIpDVnhmgUb8": ("CA", "poutine", "Smoke's Poutinerie", "brand_menu", "Poutine",
        "https://smokespoutinerie.com/menu/"),
    "ChIJNZTfv0ejpBIRkWHbSz0WEjU": ("ES", "tapas", "Petit Tapas", "section", "Tapas Clásicas",
        "https://petittapas.com/pt-menus/es/menu-es.pdf#page=1"),
    "ChIJveMGM45hLxMR-t-V78EUb5s": ("IT", "pizza", "Grano Trattoria", "section", "Pizza",
        "https://www.granotrattoria.com/en"),
    "ChIJXU_ZNhxu5kcRc1O5i3X7i_U": ("FR", "crepe", "Crêperie Beaubourg", "section", "Crêpes",
        "https://creperiebeaubourg.com/menu-creperie"),
    "ChIJH4dEsM8EdkgRandd6RPxN5o": ("GB", "fish_chips", "Old Shades", "item", "Cyder Battered Fish & Chips",
        "https://www.oldshades.co.uk/food-drink/"),
    "ChIJj4fN7HBbwokRCB5xca3KF1E": ("US", "steak", "Le Gratin", "item", "Steak-frites, salade de cresson",
        "https://legratinnyc.com/our-menu/dinner"),
}


# First-party pages whose dish titles `official_menu.parse_items` can read, by page layout.
# `tools/check_official_menus.py` re-reads them before an observation date is renewed.
OFFICIAL_LAYOUTS = {
    "https://www.markjosephsteakhouse.com/dinner-menu": "titles",
    "https://www.brooklynchophouse.com/brooklyn-chop-house/": "priced_list",
    "https://legratinnyc.com/our-menu/dinner": "priced_heading",
    "https://www.gallaghersnysteakhouse.com/menus-new-york/": "structured",
    "https://brickyardbarnyc.com/new-york-city-brickyard-craft-kitchen-and-bar-food-menu": "titles",
    "https://south.bluehavennyc.com/new-york-city-financial-district-blue-haven-south-food-menu": "titles",
    "https://www.mudvilleny.com/menu": "titles",
}


def official_layout(row, market):
    """Return a registered menu only for the exact Maps identity and restaurant name."""
    entry = _MENUS.get(row.get("id"))
    if entry and entry[0] == market and entry[-1] in OFFICIAL_LAYOUTS:
        if (row.get("name") or "").casefold().startswith(entry[2].casefold()):
            return entry[-1], OFFICIAL_LAYOUTS[entry[-1]]


# Reviewed catalog identities corroborated against the same known first-party address.
# Each tuple: market, exact listing name, numbered street, source-page name, Maps ID.
CATALOG_OFFICIAL = {
    ("opentable", "1017331"): ("US", "Brooklyn Chop House - Downtown",
        "150 Nassau Street, New York", "Brooklyn Chop House FIDI", "ChIJfzUD4QJbwokRAZ0n7-0CxuM"),
}


def catalog_official_layout(row, link):
    """Locate a registered first-party menu only for a corroborated catalog branch."""
    from urllib.parse import urlsplit
    from tabetai.domain.venue import same_listing
    entry = CATALOG_OFFICIAL.get((row.get("provider"), str(row.get("id"))))
    if not entry or not link:
        return None
    market, name, address, source_name, map_id = entry
    if row.get("market") not in (None, market) or (row.get("name") or "").casefold() != name.casefold():
        return None
    if not same_listing(row, {"name": name, "address": address, "market": market}):
        return None
    known = _MENUS[map_id][-1]
    try:
        url = urlsplit(link)
        if (url.scheme not in ("https", "http") or url.username is not None or
                url.hostname != urlsplit(known).hostname or url.port not in (None, 80, 443)):
            return None
    except (ValueError, TypeError):
        return None
    return known, OFFICIAL_LAYOUTS[known], {"name": source_name, "address": address}


def official_titles():
    """Each readable first-party page with its layout and the titles that observations rely on."""
    pages = {}
    for _, _, _, _, title, url in _MENUS.values():
        if url in OFFICIAL_LAYOUTS:
            pages.setdefault(url, (OFFICIAL_LAYOUTS[url], []))[1].append(title)
    return pages


# Kakao IDs are provider-local. A plain latte never establishes the iced variant.
_KAKAO = {
    "10159026": ("고센인코퍼레이티드", "선릉로158길 18", {
        "iced_latte": "아이스카페라떼", "iced_americano": "아이스아메리카노",
        "vanilla_latte": "바닐라카페라떼", "caffe_latte": "카페라떼"}),
    "10117321": ("가무", "명동4길 16", {
        "iced_latte": "아이스 카페라떼", "vanilla_latte": "바닐라 라떼", "caffe_latte": "카페라떼"}),
}


def kakao_drink(row, key, today=None):
    entry = _KAKAO.get(row["id"])
    if not entry or not _current(today):
        return None
    name, street, titles = entry
    if row["name"] != name or street not in (row.get("address") or "") or key not in titles:
        return None
    return {"food": key, "market": "KR", "basis": "item", "item": titles[key],
            "source": "https://place.map.kakao.com/" + row["id"], "observed": _OBSERVED.isoformat()}


_IFOODIE = {
    "55a4a3c8c03a1002ad8ad3cc": ("bubble_tea", "黃巾珍珠奶茶", "忠孝東路四段205巷3之1號", "黃巾招牌珍珠奶茶",
        "https://www.foodpanda.com.tw/restaurant/vt1x/huang-jin-zhen-zhu-nai-cha-dian"),
    "559d2523c03a103ee86c4559": ("popcorn_chicken", "台灣鹽酥雞", "北安路530號", "鹽酥雞",
        "https://www.foodpanda.com.tw/restaurant/us6t/tai-wan-yan-su-ji-da-zhi-zong-dian"),
}


def taiwan_delivery(row, key, today=None):
    entry = _IFOODIE.get(row["id"])
    if not entry or key != entry[0] or not _current(today):
        return None
    _, name, address, title, url = entry
    if not row["name"].startswith(name) or address not in (row.get("address") or ""):
        return None
    return {"food": key, "market": "TW", "basis": "delivery_item", "item": title,
            "source": url, "observed": _OBSERVED.isoformat()}


def _current(today):
    return 0 <= ((today or datetime.now(timezone.utc).date()) - _OBSERVED).days <= 90


def observation(row, market, food, today=None):
    entry = _MENUS.get(row["id"])
    if not entry or entry[:2] != (market, food) or not _current(today):
        return None
    _, _, name, scope, title, url = entry
    if not row["name"].casefold().startswith(name.casefold()):
        return None
    field = "item" if scope in ("item", "delivery_item", "option") else "section"
    option = {"option": "Buffalo"} if scope == "option" else {}
    return {**option, "food": food, "market": market, "basis": scope, field: title, "source": url, "observed": _OBSERVED.isoformat()}


def verify_shortlist(query, rows, provider, read=None, *, read_all=None):
    """Check up to three search hits, or five for coffee. Preserve existing item evidence.

    `read` takes one id. `read_all` takes every id at once and returns the pages by id.

    Recommendations read their own detail panels.
    """
    from tabetai.domain.market_food import base_drink_evidence, listing_matcher, menu_evidence
    from tabetai.providers.transport.cooldown import optional

    if query.vacancy_date or query.dish or (query.keyword and query.genre):
        return
    match = listing_matcher(query.keyword or query.genre, query.market)
    if not match:
        return
    # Coffee shops seldom name individual drinks in the listing.
    from tabetai.domain.market_food import BUNDLED
    key = BUNDLED.route_query(query.keyword or query.genre, query.market)
    coffee = key in BUNDLED.entities and "coffee" in BUNDLED.features(key)
    from tabetai.domain.menu_release import RULES
    exact_query = key in RULES
    asked = [row for row in rows[:5 if coffee else 3] if row.get("id")
             and (row.get("food_match") or {}).get("basis") not in ("item", "menu", "delivery_item", "pickup_item", "option")
             and (exact_query or not match(row))]
    if read_all and asked:
        pages, _ = optional(lambda: read_all([row["id"] for row in asked]), {})
    for row in asked:
        info = pages.get(row["id"]) or {} if read_all else optional(lambda: read(row["id"]), {})[0]
        evidence = menu_evidence(match, info) or base_drink_evidence(query.keyword or query.genre, query.market, info)
        if evidence:
            row["food_match"] = {**evidence, "provider": provider, "source": evidence.get("source") or row["url"]}
    if not query.sort:
        rows.sort(key=lambda r: 1 if (r.get("food_match") or {}).get("basis") == "base_item"
                  else 0 if r.get("food_match") or match(r) else 2)
