"""Read public OpenRice restaurant facts over plain HTTP JSON.

Signed-out pages are enough: ``/api/v2/search`` lists restaurants and
``/api/v2/review`` returns reviews plus the restaurant payload. HTML pages
answered a bot check when measured, so Tabetai does not scrape them.
"""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlencode, urlsplit

from tabetai.providers.transport import paced
from tabetai.providers.transport.errors import status_error

WEB_BASE = "https://www.openrice.com"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_HOSTS = frozenset({"www.openrice.com", "openrice.com"})
_PHOTO_HOSTS = frozenset({f"static{n}.orstatic.com" for n in range(1, 9)} | {"orstatic.com"})
_ID_RE = re.compile(r"^\d{3,10}$")
_PATH_ID_RE = re.compile(r"-r(\d{3,10})(?:/|$)", re.I)
_MARKUP_RE = re.compile(r"\[/?url[^\]]*\]|\[/?IMG:[^\]]*\]|\[/?[A-Za-z]+[^\]]*\]")
_TAG_RE = re.compile(r"<[^>]+>")

_LOCALE = {
    "tw": "zh",
    "cn": "zh-cn",
    "en": "en",
    "kr": "en",
    "th": "en",
    "ja": "ja",
    "jp": "ja",
}

_CITY_PLACES = frozenset({
    "hong kong", "香港", "hongkong", "hong kong", "kowloon", "九龍", "九龙", "홍콩",
})
_PLACE_ALIASES = {
    "hong kong": "Hong Kong", "香港": "香港", "hongkong": "Hong Kong", "홍콩": "Hong Kong",
    "kowloon": "Kowloon", "九龍": "九龍", "九龙": "九龍",
    "central": "Central", "中環": "中環", "中环": "中環",
    "causeway bay": "Causeway Bay", "銅鑼灣": "銅鑼灣", "铜锣湾": "銅鑼灣",
    "tsim sha tsui": "Tsim Sha Tsui", "尖沙咀": "尖沙咀", "尖沙嘴": "尖沙咀",
    "tst": "Tsim Sha Tsui",
    "wan chai": "Wan Chai", "wanchai": "Wan Chai", "灣仔": "灣仔", "湾仔": "灣仔",
    "mong kok": "Mong Kok", "mongkok": "Mong Kok", "旺角": "旺角",
    "sheung wan": "Sheung Wan", "上環": "上環", "上环": "上環",
    "admiralty": "Admiralty", "金鐘": "金鐘", "金钟": "金鐘",
    "north point": "North Point", "北角": "北角",
    "quarry bay": "Quarry Bay", "鰂魚涌": "鰂魚涌",
    "tai koo": "Tai Koo", "太古": "太古",
    "sha tin": "Sha Tin", "沙田": "沙田",
    "tsuen wan": "Tsuen Wan", "荃灣": "荃灣", "荃湾": "荃灣",
    "tuen mun": "Tuen Mun", "屯門": "屯門",
    "yuen long": "Yuen Long", "元朗": "元朗",
    "kwun tong": "Kwun Tong", "觀塘": "觀塘",
    "hung hom": "Hung Hom", "紅磡": "紅磡",
    "jordan": "Jordan", "佐敦": "佐敦",
    "yau ma tei": "Yau Ma Tei", "油麻地": "油麻地",
    "prince edward": "Prince Edward", "太子": "太子",
    "sham shui po": "Sham Shui Po", "深水埗": "深水埗",
    "sai kung": "Sai Kung", "西貢": "西貢",
    "stanley": "Stanley", "赤柱": "赤柱",
    "aberdeen": "Aberdeen", "香港仔": "香港仔",
    "kennedy town": "Kennedy Town", "堅尼地城": "堅尼地城",
    "sai ying pun": "Sai Ying Pun", "西營盤": "西營盤",
    "tin hau": "Tin Hau", "天后": "天后",
    "fortress hill": "Fortress Hill", "炮台山": "炮台山",
    "tai hang": "Tai Hang", "大坑": "大坑",
    "happy valley": "Happy Valley", "跑馬地": "跑馬地",
    "lan kwai fong": "Central", "蘭桂坊": "中環",
}

_CUISINE_ALIASES = {
    "sushi": "sushi", "壽司": "壽司", "寿司": "壽司", "초밥": "sushi",
    "ramen": "ramen", "拉麵": "拉麵", "拉面": "拉麵", "ラーメン": "ramen", "라면": "ramen",
    "dim sum": "dim sum", "點心": "點心", "点心": "點心",
    "hot pot": "hot pot", "hotpot": "hot pot", "火鍋": "火鍋", "火锅": "火鍋",
    "yum cha": "yum cha", "飲茶": "飲茶", "饮茶": "飲茶",
    "cha chaan teng": "cha chaan teng", "茶餐廳": "茶餐廳", "茶餐厅": "茶餐廳",
    "wonton": "wonton", "雲吞": "雲吞", "云吞": "雲吞",
    "roast goose": "roast goose", "燒鵝": "燒鵝", "烧鹅": "燒鵝",
    "claypot": "claypot rice", "煲仔飯": "煲仔飯",
    "dessert": "dessert", "甜品": "甜品", "甜點": "甜品",
    "vegetarian": "vegetarian", "素食": "素食",
    "japanese": "Japanese", "日本料理": "日本菜", "日本菜": "日本菜",
    "cantonese": "Cantonese", "粵菜": "粵菜", "粤菜": "粵菜",
    "sichuan": "Sichuan", "川菜": "川菜",
    "korean": "Korean", "韓式": "韓國菜",
    "italian": "Italian", "義式": "意大利菜",
    "thai": "Thai", "泰式": "泰國菜",
    "steak": "steak", "牛排": "扒房",
    "cafe": "cafe", "咖啡": "咖啡店",
}

_SORTS = {
    "rating": "ORScoreDesc",
    "highest_rated": "ORScoreDesc",
    "score": "ORScoreDesc",
    "reviews": "MostReviewed",
    "review_count": "MostReviewed",
    "popular": "MostBookmarked",
}


def locale_code(locale: str | None) -> str:
    return _LOCALE.get((locale or "tw").strip().lower(), "zh")


def is_openrice_host(host: str | None) -> bool:
    return bool(host) and host.lower() in _HOSTS


def restaurant_id(value: str | None) -> str | None:
    """Return the OpenRice poi id from a URL, path, or bare id."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if _ID_RE.fullmatch(text):
        return text
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme in ("https", "http"):
        if parts.username or parts.password or not is_openrice_host(parts.hostname):
            return None
        match = _PATH_ID_RE.search(parts.path)
        return match.group(1) if match else None
    match = _PATH_ID_RE.search(text if text.startswith("/") else f"/{text}")
    return match.group(1) if match else None


def restaurant_url(restaurant: str | None, name: str | None = None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS OpenRice restaurant URL."""
    ident = restaurant if isinstance(restaurant, str) and _ID_RE.fullmatch(restaurant) else restaurant_id(restaurant)
    if not ident:
        return None
    slug = re.sub(r"[^\w]+", "-", (name or "restaurant").casefold(), flags=re.UNICODE).strip("-") or "restaurant"
    return f"{WEB_BASE}/{locale_code(locale)}/hongkong/r-{quote(slug, safe='-')}-r{ident}"


def photo_url(value: Any) -> str | None:
    if isinstance(value, dict):
        urls = value.get("urls") if isinstance(value.get("urls"), dict) else {}
        value = urls.get("standard") or urls.get("full") or value.get("url")
    if not isinstance(value, str) or not value:
        return None
    if value.startswith("//"):
        value = "https:" + value
    if value.startswith("http://"):
        value = "https://" + value[len("http://"):]
    if not value.startswith("https://"):
        return None
    host = urlsplit(value).hostname or ""
    return value if host in _PHOTO_HOSTS or host.endswith(".orstatic.com") else None


def cuisine_query(name: str | None) -> str:
    text = (name or "").strip()
    if not text:
        return text
    return _CUISINE_ALIASES.get(text.casefold(), _CUISINE_ALIASES.get(text, text))


def search_queries(text: str | None) -> list[str]:
    raw = (text or "").strip()
    if not raw:
        return []
    queries = [raw]
    translated = cuisine_query(raw)
    if translated and translated.casefold() != raw.casefold():
        queries.append(translated)
    return queries


def _contains(text: str, token: str) -> bool:
    if token.isascii():
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(token.casefold())}(?![a-z0-9])", text.casefold()))
    return token in text


def place_query(area: str | None) -> str | None:
    """Return the OpenRice where-text for a Hong Kong area."""
    text = (area or "").strip()
    if not text:
        return None
    matched = [(len(token), token.casefold() in _CITY_PLACES or token in _CITY_PLACES, name)
               for token, name in _PLACE_ALIASES.items() if _contains(text, token)]
    if not matched:
        return text
    districts = [item for item in matched if not item[1]]
    return max(districts or matched)[2]


def name_hint(value: str | None) -> str | None:
    """Return a restaurant name from an OpenRice URL slug, if the slug is usable."""
    if not isinstance(value, str) or not value.strip():
        return None
    path = urlsplit(value.strip()).path
    match = re.search(r"/r-(.+)-r\d{3,10}(?:/|$)", path, re.I)
    if not match:
        return None
    slug = unquote(match.group(1)).replace("-", " ").strip()
    return None if not slug or slug.casefold() == "restaurant" else slug


def sort_key(sort: str | None) -> str | None:
    return _SORTS.get((sort or "").strip().lower())


def plain(text: Any) -> str | None:
    if not isinstance(text, str):
        return None
    cleaned = _TAG_RE.sub("", _MARKUP_RE.sub("", text))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or None


def review_rating(value: Any) -> float | None:
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    score = float(value)
    return score / 10.0 if score > 5 else score


def _default_open(request: urllib.request.Request, timeout: float) -> bytes:
    with paced.urlopen(request, timeout, "openrice") as response:
        return response.read(_MAX_BODY + 1)


def api_get(
    path: str,
    params: dict[str, Any] | None = None,
    *,
    locale: str = "tw",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    query = urlencode({key: value for key, value in (params or {}).items() if value not in (None, "")})
    url = f"{WEB_BASE}{path}"
    if query:
        url = f"{url}?{query}"
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "Referer": f"{WEB_BASE}/{locale_code(locale)}/hongkong/restaurants",
            "User-Agent": _USER_AGENT,
        },
        method="GET",
    )
    open_request = opener or _default_open
    try:
        raw = open_request(request, timeout)
    except HTTPError as error:
        retry_after = error.headers.get("Retry-After") if error.headers else None
        raise status_error(url, error.code, f"OpenRice HTTP {error.code}", retry_after) from error
    if len(raw) > _MAX_BODY:
        raise ValueError(f"OpenRice response exceeded {_MAX_BODY} bytes")
    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError(f"OpenRice API rejected {path}")
    return parsed


def search(
    *,
    what: str | None = None,
    where: str | None = None,
    start: int = 0,
    rows: int = 15,
    sort: str | None = None,
    locale: str = "tw",
    opener: Callable | None = None,
) -> dict[str, Any]:
    payload = api_get(
        "/api/v2/search",
        {
            "uiLang": locale_code(locale),
            "uiCity": "hongkong",
            "what": what,
            "whatwhere": where,
            "startAt": max(0, int(start)),
            "rows": max(1, int(rows)),
            "sortBy": sort_key(sort),
        },
        locale=locale,
        opener=opener,
    )
    page = payload.get("paginationResult") if isinstance(payload.get("paginationResult"), dict) else {}
    rows_out = page.get("results") if isinstance(page.get("results"), list) else []
    return {
        "restaurants": [row for row in rows_out if isinstance(row, dict)],
        "count": page.get("count"),
    }


def reviews(
    ident: str,
    *,
    start: int = 0,
    rows: int = 15,
    locale: str = "tw",
    opener: Callable | None = None,
) -> dict[str, Any]:
    payload = api_get(
        "/api/v2/review",
        {
            "poiId": ident,
            "uiLang": locale_code(locale),
            "uiCity": "hongkong",
            "startAt": max(0, int(start)),
            "rows": max(1, int(rows)),
        },
        locale=locale,
        opener=opener,
    )
    items = payload.get("results") if isinstance(payload.get("results"), list) else []
    return {"items": [row for row in items if isinstance(row, dict)], "count": payload.get("count")}


def restaurant(
    ident: str,
    *,
    name: str | None = None,
    locale: str = "tw",
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Read one restaurant from the review payload, then from a name search."""
    batch = reviews(ident, start=0, rows=5, locale=locale, opener=opener)
    for row in batch.get("items") or []:
        poi = row.get("poi") if isinstance(row.get("poi"), dict) else None
        if poi and str(poi.get("poiId")) == str(ident):
            return poi
    hint = (name or "").strip() or name_hint(ident)
    if hint:
        listed = search(what=hint, rows=15, locale=locale, opener=opener)
        for row in listed.get("restaurants") or []:
            if str(row.get("poiId")) == str(ident):
                return row
    raise ValueError("OpenRice restaurant payload is missing")
