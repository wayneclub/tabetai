"""Read public Eatigo restaurant listings over the pure v2 JSON API.

Eatigo (FunNow v2) serves signed-out JSON at ``https://eatigo.com/v2/eatigo``:
- ``GET /restaurant``: search, pagination (``start``/``size``), server-side
  sorting (``sortby``), and filters (``min_branch_rating``,
  ``min_discount_ratio``, ``min_price``, ``max_price``).
- ``GET /restaurant/{bid}``: branch detail.
- ``GET /restaurant/{bid}/menu-items``: menu items keyed by discount percent.
- ``GET /product/{pid}/comments``: paginated reviews (``start``/``size``).

Covers Singapore (SG), Hong Kong (HK), and Thailand (TH: Bangkok, Pattaya,
Chiang Mai, Phuket).
"""

from __future__ import annotations

from functools import lru_cache
import json
import re
import urllib.request
from typing import Any, Callable
from urllib.parse import quote, urlencode

from tabetai.domain.market_food import bundled_query_aliases
from tabetai.domain.market_places import PLACES, aliases
from tabetai.providers.clients import listing
from tabetai.providers.transport.errors import status_error
from tabetai.providers.transport.reading import reader, reject_html, send

WEB_BASE = "https://eatigo.com"
API_BASE = f"{WEB_BASE}/v2/eatigo"
CDN_BASE = "https://cdn.myfunnow.com"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_HOSTS = frozenset({"eatigo.com", "www.eatigo.com"})
_PHOTO_HOSTS = frozenset({"cdn.myfunnow.com"})
_ID_RE = re.compile(r"^\d{6,18}$")
_PATH_ID_RE = re.compile(r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?branches/(\d{6,18})(?:/|$)", re.I)

SUPPORTED_MARKETS = ("SG", "HK", "TH", "MY", "PH")

# Measured from GET https://eatigo.com/v2/eatigo/region on 2026-12-30.
REGION_BY_MARKET: dict[str, int] = {
    "SG": 27,  # Singapore
    "HK": 22,  # Hong Kong
    "TH": 28,  # Bangkok (default for TH)
}

_MARKET_BY_REGION: dict[int, str] = {
    27: "SG",
    22: "HK",
    28: "TH",
    29: "TH",
    30: "TH",
    31: "TH",
    23: "MY",
    140: "MY",
    24: "PH",
    25: "PH",
    26: "PH",
}

# Exact city names only: these countries have cities that Eatigo does not list.
_CITY_REGIONS = {
    "MY": {**dict.fromkeys(PLACES["MY"]["kuala_lumpur"], 23), **dict.fromkeys(("Johor Bahru", "JB", "新山"), 140)},
    "PH": {**dict.fromkeys((*PLACES["PH"]["manila"], "Makati", "BGC", "Bonifacio Global City", "Taguig", "Quezon City", "Pasay"), 24), **dict.fromkeys(("Cebu", "Cebu City", "宿霧", "宿务"), 25),
           **dict.fromkeys(("Davao", "Davao City", "達沃", "达沃"), 26)},
}

_TH_CITY_REGIONS: dict[str, int] = {
    "bangkok": 28,
    "pattaya": 29,
    "chonburi": 29,
    "chiang_mai": 30,
    "phuket": 31,
}

_TH_CITY_ALIASES = aliases("TH", tuple(_TH_CITY_REGIONS))

# City-level place keys that map directly to a region_id (not a sub-district).
_CITY_KEYS: dict[str, frozenset[str]] = {
    "SG": frozenset({"singapore"}),
    "HK": frozenset({"hong_kong", "kowloon"}),
    "TH": frozenset({"bangkok", "pattaya", "chonburi", "chiang_mai", "phuket", "thailand"}),
    "MY": frozenset({"kuala_lumpur"}),
    "PH": frozenset({"manila"}),
}

_DISTRICT_ALIASES: dict[str, dict[str, str]] = {
    market: {
        token: PLACES[market][key][0]
        for key in PLACES[market]
        if key not in _CITY_KEYS[market]
        for token in aliases(market, [key])
    }
    for market in SUPPORTED_MARKETS
}

_LOCALE = {
    "tw": "zh-tw",
    "zh-tw": "zh-tw",
    "hk": "zh-hk",
    "zh-hk": "zh-hk",
    "cn": "zh-cn",
    "zh-cn": "zh-cn",
    "th": "th",
    "ms": "ms",
    "en": "en",
    "kr": "en",
    "ja": "en",
    "jp": "en",
}

_ACCEPT_LANG = {
    # Measured 2026-12-30 on /v2/eatigo:
    # - `zh-HK` returns localized Chinese names, addresses, categories and menus
    #   (whereas `zh-TW` returns English menus and malformed "Hong Kong3/F..." addresses).
    # - `th-TH` (exact casing) returns Thai names and categories (plain `th` falls back to English).
    "zh-tw": "zh-HK",
    "zh-hk": "zh-HK",
    "zh-cn": "zh-CN",
    "th": "th-TH",
    "ms": "ms-MY",
    "en": "en",
}

# Verified against kS2_wxrr.js and live GET /v2/eatigo/restaurant on 2026-12-30.
_SORTS = {
    "rating": "score",
    "highest_rated": "score",
    "score": "score",
    "popular": "popular",
    "reviews": "popular",
    "review_count": "popular",
    "price_low": "price_low",
    "price_asc": "price_low",
    "cheapest": "price_low",
    "price_high": "price_high",
    "price_desc": "price_high",
    "distance": "distance",
    "new": "new_release",
    "new_release": "new_release",
}

@lru_cache(maxsize=1)
def _cuisine_aliases():
    return {
        **bundled_query_aliases("SG"),
        **bundled_query_aliases("HK"),
        **bundled_query_aliases("TH"),
        "sushi": "sushi",
        "壽司": "sushi",
        "寿司": "sushi",
        "초밥": "sushi",
        "ซูชิ": "sushi",
        "ramen": "ramen",
        "拉麵": "ramen",
        "拉面": "ramen",
        "ラーメン": "ramen",
        "라면": "ramen",
        "ราเมน": "ramen",
        "buffet": "buffet",
        "自助餐": "buffet",
        "吃到飽": "buffet",
        "自助": "buffet",
        "ビュッフェ": "buffet",
        "뷔페": "buffet",
        "บุฟเฟต์": "buffet",
        "dim sum": "dim sum",
        "點心": "dim sum",
        "点心": "dim sum",
        "딤섬": "dim sum",
        "飲茶": "dim sum",
        "hot pot": "hot pot",
        "hotpot": "hot pot",
        "火鍋": "hot pot",
        "火锅": "hot pot",
        "훠궈": "hot pot",
        "steak": "steak",
        "牛排": "steak",
        "ステーキ": "steak",
        "스테이크": "steak",
        "seafood": "seafood",
        "海鮮": "seafood",
        "海鲜": "seafood",
        "해산물": "seafood",
        "japanese": "japanese",
        "日式": "japanese",
        "日本料理": "japanese",
        "일식": "japanese",
        "italian": "italian",
        "義式": "italian",
        "意式": "italian",
        "thai": "thai",
        "泰式": "thai",
        "タイ料理": "thai",
        "태국": "thai",
        "korean": "korean",
        "韓式": "korean",
        "韓国料理": "korean",
        "한식": "korean",
        "chinese": "chinese",
        "中菜": "chinese",
        "中華": "chinese",
        "中餐": "chinese",
        "cafe": "cafe",
        "咖啡": "cafe",
        "カフェ": "cafe",
        "카페": "cafe",
        "bbq": "bbq",
        "燒烤": "bbq",
        "烧烤": "bbq",
        "燒肉": "bbq",
        "焼肉": "bbq",
    }


def locale_code(locale: str | None) -> str:
    return _LOCALE.get((locale or "en").strip().lower(), "en")


def accept_language(locale: str | None) -> str:
    return _ACCEPT_LANG.get(locale_code(locale), "en")


def sort_key(sort: str | None) -> str | None:
    return _SORTS.get((sort or "").strip().lower())


def is_eatigo_host(host: str | None) -> bool:
    return bool(host) and host.lower() in _HOSTS


def restaurant_id(value: str | None) -> str | None:
    """Return the Eatigo branch id (bid) from a URL, path, or bare id."""
    return listing.place_id(value, bare=_ID_RE.fullmatch, path=_PATH_ID_RE.search, owns=is_eatigo_host)


def restaurant_url(branch_id: str | None, locale: str = "en") -> str | None:
    """Return the canonical HTTPS Eatigo branch URL."""
    ident = branch_id if isinstance(branch_id, str) and _ID_RE.fullmatch(branch_id) else restaurant_id(branch_id)
    if not ident:
        return None
    return f"{WEB_BASE}/{locale_code(locale)}/branches/{ident}"


def market_of_region(region_id: Any) -> str | None:
    try:
        return _MARKET_BY_REGION.get(int(region_id))
    except (TypeError, ValueError):
        return None


def resolve_region(market: str | None, area: str | None = None) -> int | None:
    """Return the Eatigo region id of a city, or None where Eatigo lists none."""
    code = (market or "").strip().upper()
    if code == "SG":
        return REGION_BY_MARKET["SG"]
    if code == "HK":
        return REGION_BY_MARKET["HK"]
    if code == "TH":
        text = (area or "").strip()
        if text:
            matched = [
                (len(token), _TH_CITY_REGIONS[key])
                for token, key in _TH_CITY_ALIASES.items()
                if listing.contains(text, token)
            ]
            if matched:
                return max(matched)[1]
        return REGION_BY_MARKET["TH"] if listing.in_city("TH", "bangkok", text) else None
    if code in _CITY_REGIONS:
        matched = [(len(name), region) for name, region in _CITY_REGIONS[code].items() if listing.contains(area or "", name)]
        return max(matched)[1] if matched else None
    return None


def district_query(market: str | None, area: str | None) -> str | None:
    """Return the English sub-district name for ``area`` when it is narrower than the region."""
    code = (market or "").strip().upper()
    text = (area or "").strip()
    table = _DISTRICT_ALIASES.get(code)
    if not text or not table:
        return None
    matched = [
        (len(token), name)
        for token, name in table.items()
        if listing.contains(text, token)
    ]
    return max(matched)[1] if matched else None


def photo_url(value: Any) -> str | None:
    """Resolve an Eatigo CDN photo path or URL to HTTPS on ``cdn.myfunnow.com``."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw or raw.startswith("/image-proxy/"):
        return None
    if raw.startswith("/"):
        raw = f"{CDN_BASE}{quote(raw, safe='/._-()~')}"
    return listing.photo(raw, lambda host: host in _PHOTO_HOSTS)


def parse_rating(value: Any) -> float | None:
    """Parse an Eatigo rating. Strings like ``'NEW'`` or ``'0'`` mean unrated."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2) if value > 0 else None
    if isinstance(value, str):
        text = value.strip()
        if not text or text.upper() == "NEW":
            return None
        try:
            score = float(text)
        except ValueError:
            return None
        return round(score, 2) if score > 0 else None
    return None


def cuisine_query(name: str | None) -> str:
    return listing.alias(name, _cuisine_aliases())


def search_queries(text: str | None) -> list[str]:
    return listing.with_alias(text, _cuisine_aliases())


_default_open = reader("eatigo", _MAX_BODY, compressed=True)


def api_get(
    path: str,
    params: dict[str, Any] | None = None,
    *,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Send one signed-out GET to ``/v2/eatigo`` and return its decoded JSON envelope."""
    clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    url = f"{API_BASE}{path}"
    if clean:
        url = f"{url}?{urlencode(clean)}"
    lang = locale_code(locale)
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "Accept-Language": accept_language(locale),
            "Referer": f"{WEB_BASE}/{lang}",
            "User-Agent": _USER_AGENT,
        },
        method="GET",
    )
    raw = send(request, timeout, opener or _default_open, "Eatigo", _MAX_BODY)
    reject_html(raw, url, "Eatigo", provider="eatigo", record_refusal=opener is None)
    parsed = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(parsed, dict):
        raise ValueError(f"Eatigo API returned invalid payload for {path}")
    code = parsed.get("code")
    if isinstance(code, int) and code != 0:
        msg = parsed.get("message") or f"code {code}"
        raise ValueError(f"Eatigo API error on {path}: {msg}")
    return parsed


def search_restaurants(
    region_id: int,
    *,
    keyword: str | None = None,
    start: int = 0,
    size: int = 21,
    sort: str | None = None,
    min_rating: float | None = None,
    min_discount: int | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Query ``GET /v2/eatigo/restaurant`` with server-side sort and filters."""
    params: dict[str, Any] = {
        "filter_regionid": int(region_id),
        "start": max(0, int(start)),
        "size": max(1, int(size)),
    }
    if keyword and keyword.strip():
        params["filter_keyword"] = keyword.strip()
    mapped_sort = sort_key(sort)
    if mapped_sort:
        params["sortby"] = mapped_sort
    if min_rating is not None and min_rating > 0:
        params["min_branch_rating"] = min_rating
    if min_discount is not None and min_discount > 0:
        params["min_discount_ratio"] = int(min_discount)
    if min_price is not None and min_price >= 0:
        params["min_price"] = min_price
    if max_price is not None and max_price > 0:
        params["max_price"] = max_price
    payload = api_get("/restaurant", params, locale=locale, timeout=timeout, opener=opener)
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    items = data.get("list") if isinstance(data.get("list"), list) else []
    total = data.get("total_count")
    return {
        "products": [item for item in items if isinstance(item, dict)],
        "total_count": int(total) if isinstance(total, (int, float)) else len(items),
    }


def branch_detail(
    branch_id: str,
    *,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Fetch ``GET /v2/eatigo/restaurant/{bid}``."""
    ident = restaurant_id(branch_id)
    if not ident:
        raise ValueError("Eatigo branch_detail needs a valid branch id or URL")
    payload = api_get(f"/restaurant/{ident}", locale=locale, timeout=timeout, opener=opener)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError(f"Eatigo branch detail missing for {ident}")
    return data


def menu_items(
    branch_id: str,
    *,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Fetch ``GET /v2/eatigo/restaurant/{bid}/menu-items``."""
    ident = restaurant_id(branch_id)
    if not ident:
        raise ValueError("Eatigo menu_items needs a valid branch id or URL")
    payload = api_get(f"/restaurant/{ident}/menu-items", locale=locale, timeout=timeout, opener=opener)
    data = payload.get("data")
    return data if isinstance(data, dict) else {}


def arrival_times(branch_id: str, product_id: str | int, people: int, *, opener: Callable | None = None) -> dict[str, Any] | None:
    """What ``GET /v2/eatigo/restaurant/{bid}/arrivaltimes`` sells to a party of this size, or None for a size it does not take."""
    payload = api_get(f"/restaurant/{branch_id}/arrivaltimes", {"pid": product_id, "headcount": int(people)}, opener=opener)
    if "data" not in payload:
        raise ValueError(f"Eatigo gave no times for {branch_id}")
    return payload["data"] if isinstance(payload["data"], dict) else None


def comments(
    product_id: str | int,
    *,
    start: int = 0,
    size: int = 15,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Fetch paginated reviews via ``GET /v2/eatigo/product/{pid}/comments?start=&size=``."""
    payload = api_get(
        f"/product/{product_id}/comments",
        {"start": max(0, int(start)), "size": max(1, int(size))},
        locale=locale,
        timeout=timeout,
        opener=opener,
    )
    data = payload.get("data")
    if not isinstance(data, dict):
        return {"total_count": 0, "avg_rating": 0, "comments": []}
    return data
