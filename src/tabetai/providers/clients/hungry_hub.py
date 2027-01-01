"""Read public Hungry Hub restaurant listings over pure HTTP JSON APIs.

Hungry Hub exposes signed-out JSON endpoints documented at
``https://web.hungryhub.com/agents/api.md``:
- ``GET https://hungryhub.com/api/v5/cities.json``: operating cities across
  Thailand (TH), Singapore (SG), Malaysia (MY), and Vietnam (VN).
- ``GET https://hungryhub.com/api/v5/restaurants/search.json``: search,
  pagination (``page[number]``/``page[size]``), server-side sorting
  (``sort_by``: ``highest_rating``, ``most_reviewed``, ``most_popular``,
  ``new``), and filters (``name_like``, ``cuisine_ids``, ``location_ids``,
  ``dining_style_ids``).
- ``GET https://hungryhub.com/api/v5/restaurants/{slug}/slug.json`` and
  ``GET https://hungryhub.com/api/v5/restaurants/{id}.json``: full detail.
- ``GET https://hungryhub.com/api/v5/restaurant_packages.json?restaurant_id={id}``:
  dining packages, menus, and menu images.
- ``GET https://hungryhub.com/api/v5/reviews.json?restaurant_id={id}``:
  paginated customer reviews.
- ``GET https://web.hungryhub.com/agents/v1/search_restaurants``: official
  free-text search supporting ``min_price`` / ``max_price`` and optional
  date/time/party_size availability filtering.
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
from tabetai.providers.transport.reading import reader, reject_html, send

API_HOST = "https://hungryhub.com"
WEB_BASE = "https://web.hungryhub.com"
API_BASE = f"{API_HOST}/api/v5"
AGENT_API_BASE = f"{WEB_BASE}/agents/v1"
IMAGE_BASE = "https://images.hungryhub.com"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_HOSTS = frozenset({"hungryhub.com", "www.hungryhub.com", "web.hungryhub.com"})
_PHOTO_HOSTS = frozenset({"images.hungryhub.com", "img-service-v3.hungryhub.com", "hungryhub.com"})
_ID_RE = re.compile(r"^\d{1,12}$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,180}$", re.I)
_PATH_SLUG_RE = re.compile(
    r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?restaurants/([a-z0-9][a-z0-9-]{1,180})(?:/|$)",
    re.I,
)

SUPPORTED_MARKETS = ("TH", "SG", "MY", "VN")

# Measured from GET https://hungryhub.com/api/v5/cities.json on 2026-12-30.
CITY_BY_MARKET: dict[str, tuple[int, str]] = {
    "TH": (1, "Bangkok"),
    "SG": (34, "Singapore"),
    "MY": (61, "Kuala Lumpur"),
    "VN": (89, "Ho Chi Minh City"),
}

_TH_CITIES: dict[str, tuple[int, str]] = {
    "bangkok": (1, "Bangkok"),
    "chiang_mai": (2, "Chiang Mai"),
    "phuket": (3, "Phuket"),
    "pattaya": (4, "Pattaya"),
    "khao_yai": (5, "Khao Yai"),
    "hua_hin": (6, "Hua Hin"),
    "chonburi": (8, "Chonburi"),
    "rayong": (9, "Rayong"),
}

_TH_CITY_ALIASES = aliases("TH", tuple(k for k in _TH_CITIES if k in PLACES["TH"]))
_EXTRA_TH_CITY_ALIASES: dict[str, tuple[int, str]] = {
    "khao yai": (5, "Khao Yai"),
    "考艾": (5, "Khao Yai"),
    "hua hin": (6, "Hua Hin"),
    "華欣": (6, "Hua Hin"),
    "华欣": (6, "Hua Hin"),
    "rayong": (9, "Rayong"),
    "羅勇": (9, "Rayong"),
}

_CITY_KEYS: dict[str, frozenset[str]] = {
    "TH": frozenset(_TH_CITIES) | {"thailand"},
    "SG": frozenset({"singapore"}),
    "MY": frozenset({"kuala_lumpur", "malaysia"}),
    "VN": frozenset({"ho_chi_minh_city", "vietnam"}),
}

_DISTRICT_ALIASES: dict[str, dict[str, str]] = {
    market: {
        token: PLACES[market][key][0]
        for key in PLACES[market]
        if key not in _CITY_KEYS.get(market, frozenset())
        for token in aliases(market, [key])
    }
    for market in ("TH", "SG")
    if market in PLACES
}

# Per https://web.hungryhub.com/agents/api.md: cn = Traditional Chinese, zh = Simplified Chinese.
_LOCALE = {
    "tw": "cn",
    "zh-tw": "cn",
    "zh-hk": "cn",
    "zh-hant": "cn",
    "zh-hant-tw": "cn",
    "zh-hant-hk": "cn",
    "hk": "cn",
    "cn": "zh",
    "zh-cn": "zh",
    "zh-sg": "zh",
    "zh-hans": "zh",
    "zh-hans-cn": "zh",
    "zh": "zh",
    "th": "th",
    "ja": "ja",
    "jp": "ja",
    "ko": "ko",
    "kr": "ko",
    "ms": "ms",
    "vi": "vi",
    "id": "id",
    "fr": "fr",
    "de": "de",
    "es": "es",
    "ru": "ru",
    "en": "en",
}

_ACCEPT_LANG = {
    "cn": "zh-TW",
    "zh": "zh-CN",
    "th": "th",
    "ja": "ja",
    "ko": "ko",
    "ms": "ms",
    "vi": "vi",
    "id": "id",
    "fr": "fr",
    "de": "de",
    "es": "es",
    "ru": "ru",
    "en": "en",
}

# Verified against live GET /api/v5/restaurants/search.json on 2026-12-30.
_SORTS = {
    "rating": "highest_rating",
    "highest_rated": "highest_rating",
    "highest_rating": "highest_rating",
    "score": "highest_rating",
    "reviews": "most_reviewed",
    "review_count": "most_reviewed",
    "most_reviewed": "most_reviewed",
    "popular": "most_popular",
    "most_popular": "most_popular",
    "new": "new",
    "newest": "new",
    "new_release": "new",
}

# Measured cuisine IDs from GET https://hungryhub.com/api/v5/cuisines.json on 2026-12-30.
CUISINE_IDS: dict[str, int] = {
    "chinese": 7,
    "italian": 8,
    "international": 10,
    "japanese": 11,
    "fusion": 16,
    "american": 32,
    "thai": 108,
    "thai isaan": 208,
    "isaan": 208,
    "european": 226,
    "steakhouse": 1411,
    "steak": 1411,
}

# Measured dining style IDs from Hungry Hub API v5 responses on 2026-12-30.
DINING_STYLE_IDS: dict[str, int] = {
    "casual": 1643,
    "casual dining": 1643,
    "休閒餐飲": 1643,
    "休闲餐饮": 1643,
    "family": 1645,
    "family friendly": 1645,
    "kid friendly": 1645,
    "親子": 1645,
    "亲子": 1645,
    "家庭": 1645,
    "家庭友好": 1645,
    "buffet": 1647,
    "all you can eat": 1647,
    "ayce": 1647,
    "吃到飽": 1647,
    "吃到饱": 1647,
    "自助餐": 1647,
    "บุฟเฟ่ต์": 1647,
    "บุฟเฟต์": 1647,
    "ビュッフェ": 1647,
    "食べ放題": 1647,
    "뷔페": 1647,
    "bufet": 1647,
}

_PRICE_NUM_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)")

@lru_cache(maxsize=1)
def _cuisine_aliases():
    return {
        **bundled_query_aliases("TH"),
        **bundled_query_aliases("SG"),
        "sushi": "sushi",
        "壽司": "sushi",
        "寿司": "sushi",
        "ซูชิ": "sushi",
        "초밥": "sushi",
        "스시": "sushi",
        "ramen": "ramen",
        "拉麵": "ramen",
        "拉面": "ramen",
        "ラーメン": "ramen",
        "라면": "ramen",
        "ราเม็ง": "ramen",
        "omakase": "omakase",
        "おまかせ": "omakase",
        "오마카세": "omakase",
        "โอมากาเสะ": "omakase",
        "buffet": "buffet",
        "自助餐": "buffet",
        "吃到飽": "buffet",
        "吃到饱": "buffet",
        "บุฟเฟ่ต์": "buffet",
        "ビュッフェ": "buffet",
        "뷔페": "buffet",
        "seafood": "seafood",
        "海鮮": "seafood",
        "海鲜": "seafood",
        "シーフード": "seafood",
        "해산물": "seafood",
        "อาหารทะเล": "seafood",
        "steak": "steak",
        "steakhouse": "steakhouse",
        "牛排": "steak",
        "ステーキ": "steak",
        "스테이크": "steak",
        "สเต๊ก": "steak",
        "สเต็ก": "steak",
        "japanese": "japanese",
        "日式": "japanese",
        "日本料理": "japanese",
        "日本菜": "japanese",
        "日料": "japanese",
        "和食": "japanese",
        "일식": "japanese",
        "อาหารญี่ปุ่น": "japanese",
        "thai": "thai",
        "泰式": "thai",
        "泰國菜": "thai",
        "泰国菜": "thai",
        "タイ料理": "thai",
        "태국음식": "thai",
        "อาหารไทย": "thai",
        "isaan": "thai isaan",
        "thai isaan": "thai isaan",
        "อีสาน": "thai isaan",
        "italian": "italian",
        "義大利": "italian",
        "意大利": "italian",
        "イタリアン": "italian",
        "이탈리안": "italian",
        "อิตาเลียน": "italian",
        "chinese": "chinese",
        "中菜": "chinese",
        "中餐": "chinese",
        "中華": "chinese",
        "中華料理": "chinese",
        "중식": "chinese",
        "อาหารจีน": "chinese",
        "dim sum": "dim sum",
        "點心": "dim sum",
        "点心": "dim sum",
        "飲茶": "dim sum",
        "dimsum": "dim sum",
        "ติ่มซำ": "dim sum",
        "korean": "korean",
        "韓式": "korean",
        "韩式": "korean",
        "韓国料理": "korean",
        "한식": "korean",
        "อาหารเกาหลี": "korean",
        "international": "international",
        "異國料理": "international",
        "國際菜": "international",
        "国际料理": "international",
        "นานาชาติ": "international",
        "european": "european",
        "歐洲菜": "european",
        "欧洲菜": "european",
        "fusion": "fusion",
        "融合菜": "fusion",
        "american": "american",
        "美式": "american",
        "rooftop": "rooftop",
        "屋頂": "rooftop",
        "高空": "rooftop",
        "cafe": "cafe",
        "咖啡": "cafe",
        "bbq": "bbq",
        "燒烤": "bbq",
        "烧烤": "bbq",
        "焼肉": "bbq",
        "바비큐": "bbq",
        "ปิ้งย่าง": "bbq",
    }


def locale_code(locale: str | None) -> str:
    tag = (locale or "en").strip().lower().replace("_", "-")
    if tag in _LOCALE:
        return _LOCALE[tag]
    base = tag.split("-", 1)[0]
    return _LOCALE.get(base, "en")


def accept_language(locale: str | None) -> str:
    return _ACCEPT_LANG.get(locale_code(locale), "en")


def sort_key(sort: str | None) -> str | None:
    return _SORTS.get((sort or "").strip().lower())


def is_hungry_hub_host(host: str | None) -> bool:
    return bool(host) and host.lower() in _HOSTS


def restaurant_id(value: str | None) -> str | None:
    """Return the Hungry Hub slug or numeric id extracted from ``value``."""
    ident = listing.place_id(
        value,
        bare=lambda text: bool(_ID_RE.fullmatch(text) or (_SLUG_RE.fullmatch(text) and "-" in text)),
        path=_PATH_SLUG_RE.search,
        owns=is_hungry_hub_host,
    )
    return ident


def restaurant_url(slug_or_id: str | None, locale: str = "en") -> str | None:
    """Return the canonical HTTPS Hungry Hub restaurant URL."""
    ident = restaurant_id(str(slug_or_id)) if slug_or_id is not None else None
    if not ident:
        return None
    return f"{WEB_BASE}/{locale_code(locale)}/restaurants/{ident}"


def resolve_city(market: str | None, area: str | None = None) -> tuple[int, str] | None:
    """Return ``(city_id, city_name)`` for TH, SG, MY, or VN."""
    code = (market or "").strip().upper()
    text = (area or "").strip()
    if code == "TH" or (not code and text):
        if text:
            for token, pair in _EXTRA_TH_CITY_ALIASES.items():
                if listing.contains(text, token):
                    return pair
            matched = [
                (len(token), _TH_CITIES[key])
                for token, key in _TH_CITY_ALIASES.items()
                if listing.contains(text, token)
            ]
            if matched:
                return max(matched)[1]
        if code == "TH":
            return CITY_BY_MARKET["TH"] if listing.in_city("TH", "bangkok", text) else None
    if code in ("MY", "VN") and text and not any(
        listing.contains(text, token) for token in (*aliases(code, ("kuala_lumpur" if code == "MY" else "ho_chi_minh_city",)), "kl" if code == "MY" else "hcmc")
    ):
        return None
    if code in CITY_BY_MARKET:
        return CITY_BY_MARKET[code]
    if text:
        lowered = text.casefold()
        if "singapore" in lowered or "新加坡" in text:
            return CITY_BY_MARKET["SG"]
        if "kuala lumpur" in lowered or "吉隆坡" in text:
            return CITY_BY_MARKET["MY"]
        if "ho chi minh" in lowered or "saigon" in lowered or "胡志明" in text:
            return CITY_BY_MARKET["VN"]
    return None


def district_query(market: str | None, area: str | None) -> str | None:
    """Return the English sub-district name when ``area`` is narrower than the city."""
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
    """Resolve a Hungry Hub image dict/path/URL to HTTPS on an allowed image host."""
    if isinstance(value, dict):
        for key in ("large", "original", "medium", "square", "thumb", "url"):
            resolved = photo_url(value.get(key))
            if resolved:
                return resolved
        return None
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if raw.startswith("/"):
        raw = f"{IMAGE_BASE}{quote(raw, safe='/._-()~%')}"
    return listing.photo(raw, lambda host: host in _PHOTO_HOSTS)


def parse_rating(value: Any) -> float | None:
    """Parse a Hungry Hub rating. Zero means unrated."""
    return listing.rating(value)


def parse_price_amount(value: Any) -> float | None:
    """Parse a numeric amount from a formatted Hungry Hub price such as ``฿1,399.5`` or ``S$64``."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    if isinstance(value, str):
        match = _PRICE_NUM_RE.search(value.strip())
        if match:
            try:
                amount = float(match.group(1).replace(",", ""))
            except ValueError:
                return None
            return amount if amount > 0 else None
    return None


def cuisine_query(name: str | None) -> str:
    return listing.alias(name, _cuisine_aliases())


def search_queries(text: str | None) -> list[str]:
    return listing.with_alias(text, _cuisine_aliases())


def cuisine_id(text: str | None) -> int | None:
    if not text:
        return None
    raw = text.strip().casefold()
    if raw in CUISINE_IDS:
        return CUISINE_IDS[raw]
    normalized = cuisine_query(text).strip().casefold()
    return CUISINE_IDS.get(normalized)


def dining_style_id(text: str | None) -> int | None:
    if not text:
        return None
    normalized = text.strip().casefold()
    return DINING_STYLE_IDS.get(normalized)


_default_open = reader("hungry_hub", _MAX_BODY, compressed=True)


def _get_json(
    url: str,
    *,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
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
    raw = send(request, timeout, opener or _default_open, "Hungry Hub", _MAX_BODY)
    reject_html(raw, url, "Hungry Hub", provider="hungry_hub", record_refusal=opener is None)
    parsed = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(parsed, dict):
        raise ValueError(f"Hungry Hub API returned invalid payload for {url}")
    return parsed


def api_get(
    path: str,
    params: dict[str, Any] | None = None,
    *,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Send one signed-out GET to ``https://hungryhub.com/api/v5``."""
    clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    url = f"{API_BASE}{path}"
    if clean:
        url = f"{url}?{urlencode(clean)}"
    return _get_json(url, locale=locale, timeout=timeout, opener=opener)


def agent_search_restaurants(
    city: str,
    *,
    query: str | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    date: str | None = None,
    time: str | None = None,
    party_size: int | None = None,
    page: int = 1,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Query ``GET /agents/v1/search_restaurants`` for free-text, price, and availability."""
    params: dict[str, Any] = {
        "city": city,
        "page": max(1, int(page)),
    }
    if query and query.strip():
        params["query"] = query.strip()
    if min_price is not None and min_price >= 0:
        params["min_price"] = min_price
    if max_price is not None and max_price > 0:
        params["max_price"] = max_price
    if date and time and party_size:
        params["date"] = date
        params["time"] = time
        params["party_size"] = int(party_size)
    url = f"{AGENT_API_BASE}/search_restaurants?{urlencode(params)}"
    payload = _get_json(url, locale=locale, timeout=timeout, opener=opener)
    results = payload.get("results") if isinstance(payload.get("results"), list) else []
    total = payload.get("total")
    return {
        "restaurants": [item for item in results if isinstance(item, dict)],
        "total": int(total) if isinstance(total, (int, float)) else len(results),
        "has_more": bool(payload.get("has_more")),
    }


def search_restaurants(
    city_id: int,
    *,
    keyword: str | None = None,
    cuisine_ids: list[int] | None = None,
    location_ids: list[int] | None = None,
    dining_style_ids: list[int] | None = None,
    page: int = 1,
    page_size: int = 20,
    sort: str | None = None,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Query ``GET /api/v5/restaurants/search.json`` with server-side filters and sort."""
    params: dict[str, Any] = {
        "city_id": int(city_id),
        "locale": locale_code(locale),
        "page[number]": max(1, int(page)),
        "page[size]": max(1, int(page_size)),
    }
    if keyword and keyword.strip():
        params["name_like"] = keyword.strip()
    if cuisine_ids:
        params["cuisine_ids"] = ",".join(str(int(c)) for c in cuisine_ids)
    if location_ids:
        params["location_ids"] = ",".join(str(int(loc)) for loc in location_ids)
    if dining_style_ids:
        params["dining_style_ids"] = ",".join(str(int(ds)) for ds in dining_style_ids)
    mapped_sort = sort_key(sort)
    if mapped_sort:
        params["sort_by"] = mapped_sort
    payload = api_get("/restaurants/search.json", params, locale=locale, timeout=timeout, opener=opener)
    items = payload.get("data") if isinstance(payload.get("data"), list) else []
    meta = payload.get("meta_data") if isinstance(payload.get("meta_data"), dict) else {}
    total = meta.get("total_restaurants")
    return {
        "restaurants": [item for item in items if isinstance(item, dict)],
        "total_count": int(total) if isinstance(total, (int, float)) else len(items),
    }


def restaurant_detail(
    slug_or_id: str,
    *,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Fetch restaurant detail via ``/restaurants/{slug}/slug.json`` or ``/restaurants/{id}.json``."""
    ident = restaurant_id(slug_or_id)
    if not ident:
        raise ValueError("Hungry Hub restaurant_detail needs a valid slug, numeric id, or URL")
    path = f"/restaurants/{ident}.json" if _ID_RE.fullmatch(ident) else f"/restaurants/{ident}/slug.json"
    payload = api_get(path, {"locale": locale_code(locale)}, locale=locale, timeout=timeout, opener=opener)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError(f"Hungry Hub restaurant detail missing for {ident}")
    return data


def restaurant_packages(
    numeric_id: str | int,
    *,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> list[dict[str, Any]]:
    """Fetch dining packages, menus, and menu images via ``/restaurant_packages.json``."""
    payload = api_get(
        "/restaurant_packages.json",
        {"restaurant_id": str(numeric_id), "locale": locale_code(locale)},
        locale=locale,
        timeout=timeout,
        opener=opener,
    )
    items = payload.get("data")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def restaurant_reviews(
    numeric_id: str | int,
    *,
    page: int = 1,
    page_size: int = 10,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Fetch paginated customer reviews via ``/reviews.json``."""
    payload = api_get(
        "/reviews.json",
        {
            "restaurant_id": str(numeric_id),
            "locale": locale_code(locale),
            "page[number]": max(1, int(page)),
            "page[size]": max(1, int(page_size)),
        },
        locale=locale,
        timeout=timeout,
        opener=opener,
    )
    items = payload.get("data") if isinstance(payload.get("data"), list) else []
    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
    return {
        "reviews": [item for item in items if isinstance(item, dict)],
        "total": meta.get("total"),
        "average": meta.get("average"),
    }


def get_availability(
    numeric_id: str | int,
    date: str,
    party_size: int = 2,
    *,
    days: int = 1,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Check real-time seat availability via ``GET /agents/v1/get_availability``.

    With ``days=1`` returns ``{"date": ..., "times": [{"time": "HH:MM", "status": "available"|"full"}, ...]}``.
    With ``days`` in ``2..20`` returns ``{"dates": [{"date": "YYYY-MM-DD", "status": "available"|...}, ...]}``.
    """
    params = {
        "restaurant_id": int(numeric_id),
        "date": date,
        "party_size": max(1, min(50, int(party_size or 2))),
        "days": max(1, min(20, int(days or 1))),
    }
    url = f"{AGENT_API_BASE}/get_availability?{urlencode(params)}"
    return _get_json(url, locale=locale, timeout=timeout, opener=opener)


def get_packages(
    numeric_id: str | int,
    date: str,
    time: str,
    party_size: int = 2,
    *,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> list[dict[str, Any]]:
    """List bookable packages and payment rules via ``GET /agents/v1/get_packages``."""
    params = {
        "restaurant_id": int(numeric_id),
        "date": date,
        "time": time,
        "party_size": max(1, min(50, int(party_size or 2))),
    }
    url = f"{AGENT_API_BASE}/get_packages?{urlencode(params)}"
    payload = _get_json(url, locale=locale, timeout=timeout, opener=opener)
    items = payload.get("packages")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]
