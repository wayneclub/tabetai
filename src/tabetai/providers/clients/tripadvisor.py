"""Read public Tripadvisor restaurant facts over plain HTTP.

Signed-out pages are enough: POST ``/data/graphql/ids`` accepts persisted
queries when the request carries a self-issued ``TAUnique`` visitor cookie
and the matching ``X-Requested-By`` header. GET
``/data/1.0/restaurant/{id}/overview`` returns coordinates, phone and
address for one restaurant. GET ``/data/1.0/restaurant/{id}/menus``
returns the structured menu and the restaurant's own menu URL. No login
and no DataDome cookie are required.
Query hashes come from the public web bundles and can rotate; keep them in
``QUERIES``.
"""

from __future__ import annotations

import gzip
import json
import re
import secrets
import string
import threading
import urllib.request
import zlib
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import urlsplit

from tabetai.providers.transport import paced
from tabetai.providers.transport.errors import status_error

WEB_BASE = "https://www.tripadvisor.com"
GQL_PATH = "/data/graphql/ids"
_OVERVIEW_HOSTS = {
    "tw": "https://www.tripadvisor.com.tw",
    "ja": "https://www.tripadvisor.jp",
    "jp": "https://www.tripadvisor.jp",
    "kr": "https://www.tripadvisor.co.kr",
    "th": "https://th.tripadvisor.com",
}
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_TOKEN_ALPHABET = string.ascii_letters + string.digits
_HOSTS = frozenset({
    "www.tripadvisor.com", "tripadvisor.com",
    "www.tripadvisor.jp", "tripadvisor.jp",
    "www.tripadvisor.com.tw", "tripadvisor.com.tw",
    "www.tripadvisor.com.hk", "tripadvisor.com.hk",
    "www.tripadvisor.co.uk", "tripadvisor.co.uk",
    "www.tripadvisor.fr", "tripadvisor.fr",
    "www.tripadvisor.kr", "tripadvisor.kr",
    "www.tripadvisor.cn", "tripadvisor.cn",
    "www.tripadvisor.co.kr", "tripadvisor.co.kr",
    "www.tripadvisor.com.au", "tripadvisor.com.au",
    "www.tripadvisor.com.sg", "tripadvisor.com.sg",
    "www.tripadvisor.de", "tripadvisor.de",
    "www.tripadvisor.es", "tripadvisor.es",
    "www.tripadvisor.it", "tripadvisor.it",
})
_LOCATION_RE = re.compile(r"-d(\d+)-", re.I)
_GEO_RE = re.compile(r"-g(\d+)-", re.I)
_GEO_IN_PATH = re.compile(r"[?&]geo=(\d+)", re.I)
_CUISINE_IN_PATH = re.compile(r"-c(\d+)-", re.I)

# Verified against Tripadvisor's web bundles on 2026-12-28.
QUERIES = {
    "list": "831419a1e0753467",
    "detail": "2c62a0cf3d417d75",
    "ratings": "e532f86a02a3c98c",
    "reviews": "e7c3399d9751f449",
    "content": "a14f18d64a7334d8",
    "refer": "d7461cd5611b3929",
    "search": "e04b9250204468c8",
    "proximity": "057165231b5edd30",
    "media": "da600a978c121a46",
}

_LOCALES = {
    "tw": "zh-TW",
    "cn": "zh-CN",
    "en": "en-US",
    "kr": "ko-KR",
    "th": "th-TH",
    "ja": "ja-JP",
    "jp": "ja-JP",
}
_ACCEPT_LANGUAGE = {
    "tw": "zh-TW,zh;q=0.9",
    "cn": "zh-CN,zh;q=0.9",
    "en": "en-US,en;q=0.9",
    "kr": "ko-KR,ko;q=0.9",
    "th": "th-TH,th;q=0.9",
    "ja": "ja-JP,ja;q=0.9",
    "jp": "ja-JP,ja;q=0.9",
}

# SERP referral answers English place names. These aliases cover the locales
# Tabetai already accepts when the guest types a local name.
_AREA_ALIASES = {
    "東京": "Tokyo", "东京": "Tokyo", "とうきょう": "Tokyo", "도쿄": "Tokyo",
    "銀座": "Ginza", "银座": "Ginza", "ぎんざ": "Ginza", "긴자": "Ginza",
    "紐約": "New York", "纽约": "New York", "ニューヨーク": "New York", "뉴욕": "New York",
    "巴黎": "Paris", "パリ": "Paris", "파리": "Paris",
    "倫敦": "London", "伦敦": "London", "ロンドン": "London", "런던": "London",
    "台北": "Taipei", "臺北": "Taipei", "타이베이": "Taipei",
    "大阪": "Osaka", "おおさか": "Osaka", "오사카": "Osaka",
    "京都": "Kyoto", "きょうと": "Kyoto", "교토": "Kyoto",
    "首爾": "Seoul", "首尔": "Seoul", "ソウル": "Seoul", "서울": "Seoul",
    "香港": "Hong Kong", "ホンコン": "Hong Kong", "홍콩": "Hong Kong",
    "新加坡": "Singapore", "シンガポール": "Singapore", "싱가포르": "Singapore",
    "曼谷": "Bangkok", "バンコク": "Bangkok", "방콕": "Bangkok", "กรุงเทพ": "Bangkok",
    "渋谷": "Shibuya", "涉谷": "Shibuya", "涩谷": "Shibuya", "시부야": "Shibuya",
    "新宿": "Shinjuku", "신주쿠": "Shinjuku",
    "西門町": "Wanhua", "西门町": "Wanhua", "Ximending": "Wanhua", "萬華": "Wanhua", "万华": "Wanhua",
    "강남": "Gangnam", "江南": "Gangnam",
}

# Neighbourhoods Tripadvisor does not always resolve by name. Proximity still
# returns the parent city, which keeps keyword search inside the right metro.
_AREA_POINTS = {
    "강남": (37.4979, 127.0276),
    "江南": (37.4979, 127.0276),
    "Gangnam": (37.4979, 127.0276),
    "西門町": (25.0422, 121.5080),
    "西门町": (25.0422, 121.5080),
    "Ximending": (25.0422, 121.5080),
}

# Tripadvisor cuisine facets stay in English. Map Tabetai cuisine ids onto those labels.
_FACET_NAMES = {
    "washoku": "japanese",
    "conveyor_sushi": "sushi",
    "cafe": "cafe",
    "italian": "italian",
    "chinese": "chinese",
    "french": "french",
    "yakiniku": "yakiniku",
    "izakaya": "izakaya",
    "ramen": "ramen",
    "sushi": "sushi",
}

_LOCK = threading.Lock()
_VISITOR: str | None = None


class TripadvisorQueryError(RuntimeError):
    """Raised when Tripadvisor rejects a persisted query or returns GraphQL errors."""


def locale_code(locale: str | None) -> str:
    return _LOCALES.get((locale or "").strip().lower(), "en-US")


def is_tripadvisor_host(host: str | None) -> bool:
    return bool(host) and host.lower() in _HOSTS


def location_id(value: str | None) -> str | None:
    """Return the numeric Tripadvisor location id from a URL, path, or bare id."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.isdigit():
        return text
    if "://" in text:
        parts = urlsplit(text)
        if parts.scheme not in ("https", "http") or not is_tripadvisor_host(parts.hostname):
            return None
        text = parts.path
    match = _LOCATION_RE.search(text)
    return match.group(1) if match else None


def geo_id(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    match = _GEO_RE.search(value) or _GEO_IN_PATH.search(value)
    return match.group(1) if match else None


def restaurant_url(path_or_url: str | None, host: str = "www.tripadvisor.com") -> str | None:
    if not isinstance(path_or_url, str) or not path_or_url:
        return None
    if path_or_url.startswith("https://"):
        parts = urlsplit(path_or_url)
        if not is_tripadvisor_host(parts.hostname):
            return None
        return f"https://{parts.hostname}{parts.path}"
    if not path_or_url.startswith("/"):
        return None
    return f"https://{host}{path_or_url}"


def photo_url(template: str | None, width: int = 300, height: int = 300) -> str | None:
    if not isinstance(template, str) or not template:
        return None
    return template.replace("{width}", str(width)).replace("{height}", str(height))


def area_query(area: str | None) -> str:
    text = (area or "").strip()
    return _AREA_ALIASES.get(text, text)


def cuisine_query(name: str | None) -> str:
    text = (name or "").strip()
    if not text:
        return text
    from tabetai.domain.cuisines import cuisine_id
    ident = cuisine_id(text)
    mapped = _FACET_NAMES.get(ident, ident if ident != text else "")
    if mapped:
        return mapped.replace("_", " ")
    return text


def search_queries(text: str | None) -> list[str]:
    """Return the typed words, plus an English cuisine label when they name one."""
    raw = (text or "").strip()
    if not raw:
        return []
    translated = cuisine_query(raw)
    queries = []
    if translated and translated.casefold() != raw.casefold():
        queries.append(translated)
    queries.append(raw)
    return queries


def visitor_token() -> str:
    """Return the process visitor id sent as ``TAUnique``."""
    global _VISITOR
    with _LOCK:
        if _VISITOR is None:
            _VISITOR = "".join(secrets.choice(_TOKEN_ALPHABET) for _ in range(180))
        return _VISITOR


_GEO_CACHE: dict[tuple[str, str], tuple[int, str | None]] = {}


def reset_session() -> None:
    """Drop the process visitor id. Tests use this between cases."""
    global _VISITOR
    with _LOCK:
        _VISITOR = None
        _GEO_CACHE.clear()


def _decode(raw: bytes, encoding: str | None) -> bytes:
    codec = (encoding or "").lower()
    if codec == "gzip":
        return gzip.decompress(raw)
    if codec == "deflate":
        return zlib.decompress(raw)
    return raw


def _default_open(request: urllib.request.Request, timeout: float) -> bytes:
    with paced.urlopen(request, timeout, "tripadvisor") as response:
        raw = response.read(_MAX_BODY + 1)
        return _decode(raw, response.headers.get("Content-Encoding"))


def gql_many(
    operations: list[tuple[str, dict[str, Any]]],
    *,
    timeout: float = 20.0,
    opener: Callable | None = None,
    locale: str | None = None,
) -> list[dict[str, Any]]:
    """Send persisted queries in one POST and return each ``data`` object."""
    if not operations:
        return []
    payload = []
    for operation, variables in operations:
        query_id = QUERIES.get(operation)
        if not query_id:
            raise ValueError(f"Unknown Tripadvisor GraphQL operation: {operation}")
        payload.append({"variables": variables, "extensions": {"preRegisteredQueryId": query_id}})
    token = visitor_token()
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    url = f"{WEB_BASE}{GQL_PATH}"
    headers = {
        "Accept": "*/*",
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": _ACCEPT_LANGUAGE.get((locale or "").strip().lower(), "en-US,en;q=0.9"),
        "Content-Type": "application/json;charset=utf-8",
        "Cookie": f"TAUnique={token}",
        "Origin": WEB_BASE,
        "Referer": f"{WEB_BASE}/",
        "User-Agent": _USER_AGENT,
        "X-Requested-By": token,
    }
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    open_request = opener or _default_open
    try:
        raw = open_request(request, timeout)
    except HTTPError as error:
        retry_after = error.headers.get("Retry-After") if error.headers else None
        raise status_error(url, error.code, f"Tripadvisor GraphQL HTTP {error.code}", retry_after) from error
    if len(raw) > _MAX_BODY:
        raise ValueError(f"Tripadvisor GraphQL response exceeded {_MAX_BODY} bytes")
    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, list) or len(parsed) != len(operations):
        raise TripadvisorQueryError("Tripadvisor GraphQL returned no result")
    results = []
    for (operation, _variables), item in zip(operations, parsed):
        first = item if isinstance(item, dict) else {}
        errors = first.get("errors") or []
        if errors:
            message = errors[0].get("message", "GraphQL error") if isinstance(errors[0], dict) else "GraphQL error"
            raise TripadvisorQueryError(f"Tripadvisor {operation} failed: {message}")
        data = first.get("data")
        if not isinstance(data, dict):
            raise TripadvisorQueryError(f"Tripadvisor {operation} returned no data")
        results.append(data)
    return results


def gql(
    operation: str,
    variables: dict[str, Any],
    *,
    timeout: float = 20.0,
    opener: Callable | None = None,
    locale: str | None = None,
) -> dict[str, Any]:
    """Send one persisted query and return its ``data`` object."""
    return gql_many([(operation, variables)], timeout=timeout, opener=opener, locale=locale)[0]


def _refer(query: str, locale: str, *, opener=None) -> tuple[int | None, str | None]:
    data = gql("refer", {"request": {
        "query": query, "locale": locale, "referringPlatform": "WEB",
        "referringView": {"viewType": "SEARCH"},
        "supportedTargetViewTypes": ["LANDER", "LIST", "SEARCH"],
    }}, opener=opener, locale=locale)
    url = (((data.get("SERP_referBatch") or {}).get("redirect") or {}).get("route") or {}).get("url")
    if not isinstance(url, str):
        return None, None
    found = geo_id(url)
    cuisine = None
    match = _CUISINE_IN_PATH.search(url)
    if match:
        cuisine = match.group(1)
    return (int(found) if found else None), cuisine


def resolve_geo(area: str, locale: str = "tw", *, opener=None) -> tuple[int, str | None]:
    """Return ``(geo_id, cuisine_id)`` for a place name or Tripadvisor URL."""
    if found := geo_id(area):
        cuisine = None
        match = _CUISINE_IN_PATH.search(area)
        if match:
            cuisine = match.group(1)
        return int(found), cuisine
    cache_key = (area.strip(), (locale or "").strip().lower())
    if opener is None and cache_key in _GEO_CACHE:
        return _GEO_CACHE[cache_key]
    spoken = locale_code(locale)
    names = []
    # English aliases resolve on the first refer; the typed local name often does not.
    for query in (area_query(area), area.strip()):
        if query and query not in names:
            names.append(query)
    seen: set[tuple[str, str]] = set()
    for query in names:
        for lang in (spoken, "en-US"):
            key = (query, lang)
            if key in seen:
                continue
            seen.add(key)
            found, cuisine = _refer(query, lang, opener=opener)
            if found:
                return _store_geo(cache_key, opener, (found, cuisine))
    for query in names:
        for lang in (locale, "en"):
            found = geo_from_search(query, lang, opener=opener)
            if found:
                return _store_geo(cache_key, opener, (found, None))
    for query in names:
        found = geo_from_eateries(query, locale, opener=opener)
        if found:
            return _store_geo(cache_key, opener, (found, None))
    point = _AREA_POINTS.get(area.strip())
    if point:
        nearby = geo_from_point(point[0], point[1], opener=opener)
        if nearby:
            return _store_geo(cache_key, opener, (nearby, None))
    from tabetai.providers.geography.places import area_point
    found = area_point(area)
    if found:
        nearby = geo_from_point(found["lat"], found["lng"], opener=opener)
        if nearby:
            return _store_geo(cache_key, opener, (nearby, None))
    raise ValueError(f"Tripadvisor does not know the area {area!r}.")


def _store_geo(
    key: tuple[str, str],
    opener,
    value: tuple[int, str | None],
) -> tuple[int, str | None]:
    if opener is None:
        _GEO_CACHE[key] = value
    return value


def geo_from_search(query: str, locale: str = "tw", *, opener=None) -> int | None:
    """Resolve a place name through Tripadvisor GEO search hits."""
    request = {
        "query": query,
        "locale": locale_code(locale),
        "filters": {"dataTypes": ["LOCATION"], "locationTypes": ["GEO"]},
        "scope": {},
        "offset": 0,
    }
    data = gql("search", {"request": request}, opener=opener, locale=locale)
    clusters = ((data.get("SERP_getSearchResultsList") or {}).get("clusters") or [])
    wanted = {query.strip().casefold(), area_query(query).casefold()}
    for cluster in clusters:
        for section in cluster.get("sections") or []:
            for item in section.get("results") or []:
                if not isinstance(item, dict) or item.get("locationType") != "GEO":
                    continue
                details = item.get("details") or {}
                name = str(details.get("localizedName") or "").strip()
                location = item.get("locationId") or details.get("locationId")
                if not location:
                    continue
                folded = name.casefold()
                if folded in wanted or any(token and (folded == token or folded.startswith(token + " ")) for token in wanted):
                    return int(location)
    return None


def geo_from_eateries(query: str, locale: str = "tw", *, opener=None) -> int | None:
    """Take the geo id that most unscoped restaurant hits for this place share."""
    counts: dict[int, int] = {}
    for hit in search_eateries(query, None, locale=locale, opener=opener):
        url = ((hit.get("details") or {}).get("defaultUrl"))
        found = geo_id(url)
        if found:
            counts[int(found)] = counts.get(int(found), 0) + 1
    if not counts:
        return None
    return max(counts, key=counts.get)


def geo_from_point(lat: float, lng: float, *, opener=None) -> int | None:
    data = gql("proximity", {"latitude": lat, "longitude": lng}, opener=opener, locale="en")
    info = ((data.get("geo") or {}).get("locationInformation") or {})
    location = info.get("locationId")
    return int(location) if location else None


def match_cuisine(facets: dict[str, Any] | None, name: str | None) -> str | None:
    wanted = cuisine_query(name).strip().lower()
    if not wanted or not isinstance(facets, dict):
        return None
    items = ((facets.get("cuisines") or {}).get("items") or [])
    for item in items:
        if not isinstance(item, dict):
            continue
        label = str(((item.get("tag") or {}).get("localizedName") or "")).strip().lower()
        ident = item.get("id")
        if ident and (wanted == label or wanted in label or label in wanted):
            return str(ident)
    return None


def list_restaurants(
    geo: int,
    *,
    locale: str = "tw",
    limit: int = 30,
    offset: int = 0,
    cuisine_id: str | None = None,
    min_rating: float | None = None,
    meal: str | None = None,
    card_accepted: bool = False,
    opener=None,
) -> dict[str, Any]:
    selections = [{"facet": "ESTABLISHMENT_TYPES", "selections": ["10591"]}]
    if cuisine_id:
        selections.append({"facet": "CUISINES", "selections": [str(cuisine_id)]})
    meal_id = {"lunch": "10598", "dinner": "10599", "breakfast": "10597", "brunch": "10606"}.get((meal or "").strip().lower())
    if meal_id:
        selections.append({"facet": "MEAL_TYPES", "selections": [meal_id]})
    if card_accepted:
        selections.append({"facet": "DINING_OPTIONS", "selections": ["11780"]})
    if min_rating and min_rating >= 4.5:
        selections.append({"facet": "MINIMUM_TRAVELER_RATING", "selections": ["TRAVELER_RATING_HIGH"]})
    elif min_rating and min_rating >= 3.5:
        selections.append({"facet": "MINIMUM_TRAVELER_RATING", "selections": ["TRAVELER_RATING_MEDIUM"]})
    params: dict[str, Any] = {"geoId": int(geo)}
    if offset:
        params["offset"] = str(max(0, int(offset)))
    data = gql("list", {
        "limit": max(1, min(int(limit), 30)),
        "route": {"page": "Restaurants", "params": params},
        "avoidLSS": False,
        "locale": locale_code(locale),
        "insertSponsoredListings": False,
        "additionalSelections": selections,
    }, opener=opener, locale=locale)
    response = data.get("response")
    return response if isinstance(response, dict) else {}


def search_eateries(query: str, geo: int | None, *, locale: str = "tw", offset: int = 0, opener=None) -> list[dict]:
    request = {
        "query": query,
        "locale": locale_code(locale),
        "filters": {"dataTypes": ["LOCATION"], "locationTypes": ["EATERY"]},
        "scope": {"locationId": int(geo)} if geo else {},
        "offset": max(0, int(offset)),
    }
    data = gql("search", {"request": request}, opener=opener, locale=locale)
    clusters = ((data.get("SERP_getSearchResultsList") or {}).get("clusters") or [])
    rows = []
    for cluster in clusters:
        for section in cluster.get("sections") or []:
            for item in section.get("results") or []:
                if isinstance(item, dict) and item.get("locationType") == "EATERY":
                    rows.append(item)
    return rows


def restaurant_detail(location: int, geo: int, *, locale: str = "tw", opener=None) -> dict[str, Any]:
    data = gql("detail", {
        "rssId": f"ta-{location}",
        "locationId": int(location),
        "geoId": int(geo),
        "locale": locale_code(locale),
        "currency": "USD",
        "distanceUnitAttractions": "KILOMETERS",
        "numTimeslots": 9,
        "fetchBestNearby": False,
    }, opener=opener, locale=locale)
    restaurants = ((data.get("RestaurantPresentation_searchRestaurantsById") or {}).get("restaurants") or [])
    detail = restaurants[0] if restaurants and isinstance(restaurants[0], dict) else {}
    ratings = data.get("reviewRatingAndCount")
    if isinstance(ratings, dict):
        detail = {**detail, "reviewRatingAndCount": ratings}
    return detail


def restaurant_ratings(location: int, *, opener=None) -> dict[str, Any]:
    data = gql("ratings", {"locationId": int(location)}, opener=opener)
    rows = data.get("locationRatingsData") or []
    return rows[0] if rows and isinstance(rows[0], dict) else {}


def restaurant_content(location: int, *, locale: str = "tw", opener=None) -> dict[str, Any]:
    data = gql("content", {"locationId": int(location), "locale": locale_code(locale)}, opener=opener, locale=locale)
    content = data.get("Content__location")
    return content if isinstance(content, dict) else {}


def restaurant_reviews(location: int, *, locale: str = "tw", limit: int = 10, offset: int = 0, opener=None) -> list[dict]:
    data = gql("reviews", {
        "locationId": int(location),
        "locale": locale_code(locale),
        "limit": max(1, min(int(limit), 20)),
        "offset": max(0, int(offset)),
    }, opener=opener, locale=locale)
    pages = data.get("ReviewsProxy_getPublishedReviewsForLocation") or []
    if not pages or not isinstance(pages[0], dict):
        return []
    reviews = ((pages[0].get("result") or {}).get("reviews") or [])
    return [row for row in reviews if isinstance(row, dict)]


def restaurant_page(
    location: int,
    geo: int,
    *,
    locale: str = "tw",
    review_limit: int = 10,
    opener=None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[dict]]:
    """Read content, detail, ratings and the first review page in one POST."""
    content, detail, ratings, reviews = gql_many([
        ("content", {"locationId": int(location), "locale": locale_code(locale)}),
        ("detail", {
            "rssId": f"ta-{location}",
            "locationId": int(location),
            "geoId": int(geo),
            "locale": locale_code(locale),
            "currency": "USD",
            "distanceUnitAttractions": "KILOMETERS",
            "numTimeslots": 9,
            "fetchBestNearby": False,
        }),
        ("ratings", {"locationId": int(location)}),
        ("reviews", {
            "locationId": int(location),
            "locale": locale_code(locale),
            "limit": max(1, min(int(review_limit), 20)),
            "offset": 0,
        }),
    ], opener=opener, locale=locale)
    restaurants = ((detail.get("RestaurantPresentation_searchRestaurantsById") or {}).get("restaurants") or [])
    facts = restaurants[0] if restaurants and isinstance(restaurants[0], dict) else {}
    ratings_on_detail = detail.get("reviewRatingAndCount")
    if isinstance(ratings_on_detail, dict):
        facts = {**facts, "reviewRatingAndCount": ratings_on_detail}
    rating_rows = ratings.get("locationRatingsData") or []
    pages = reviews.get("ReviewsProxy_getPublishedReviewsForLocation") or []
    review_rows = []
    if pages and isinstance(pages[0], dict):
        review_rows = [row for row in ((pages[0].get("result") or {}).get("reviews") or []) if isinstance(row, dict)]
    return (
        content.get("Content__location") if isinstance(content.get("Content__location"), dict) else {},
        facts,
        rating_rows[0] if rating_rows and isinstance(rating_rows[0], dict) else {},
        review_rows,
    )


def restaurant_cards(pairs: list[tuple[int, int]], *, locale: str = "tw", opener=None) -> dict[int, dict[str, Any]]:
    """Read detail facts for several restaurants in one POST."""
    if not pairs:
        return {}
    operations = [("detail", {
        "rssId": f"ta-{location}",
        "locationId": int(location),
        "geoId": int(geo),
        "locale": locale_code(locale),
        "currency": "USD",
        "distanceUnitAttractions": "KILOMETERS",
        "numTimeslots": 9,
        "fetchBestNearby": False,
    }) for location, geo in pairs[:5]]
    cards = {}
    for (location, _geo), data in zip(pairs, gql_many(operations, opener=opener, locale=locale)):
        restaurants = ((data.get("RestaurantPresentation_searchRestaurantsById") or {}).get("restaurants") or [])
        if restaurants and isinstance(restaurants[0], dict):
            cards[int(location)] = restaurants[0]
    return cards


def overview_base(locale: str | None) -> str:
    """Locale hosts that return translated restaurant names on the overview JSON."""
    return _OVERVIEW_HOSTS.get((locale or "").strip().lower(), WEB_BASE)


def restaurant_menus(location: int, *, locale: str = "tw", opener=None, timeout: float = 20.0) -> dict[str, Any]:
    """Read the signed-out restaurant menu JSON, including nested sections."""
    url = f"{overview_base(locale)}/data/1.0/restaurant/{int(location)}/menus"
    token = visitor_token()
    headers = {
        "Accept": "application/json,text/plain,*/*",
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": _ACCEPT_LANGUAGE.get((locale or "").strip().lower(), "en-US,en;q=0.9"),
        "Cookie": f"TAUnique={token}",
        "Referer": f"{overview_base(locale)}/",
        "User-Agent": _USER_AGENT,
        "X-Requested-By": token,
    }
    request = urllib.request.Request(url, headers=headers, method="GET")
    open_request = opener or _default_open
    try:
        raw = open_request(request, timeout)
    except HTTPError as error:
        if error.code == 404:
            return {}
        retry_after = error.headers.get("Retry-After") if error.headers else None
        raise status_error(url, error.code, f"Tripadvisor menus HTTP {error.code}", retry_after) from error
    except OSError:
        if overview_base(locale) == WEB_BASE:
            raise
        return restaurant_menus(location, locale="en", opener=opener, timeout=timeout)
    if len(raw) > _MAX_BODY:
        raise ValueError(f"Tripadvisor menus exceeded {_MAX_BODY} bytes")
    parsed = json.loads(raw.decode("utf-8"))
    return parsed if isinstance(parsed, dict) else {}


def restaurant_overview(location: int, *, locale: str = "tw", opener=None, timeout: float = 20.0) -> dict[str, Any]:
    """Read the signed-out restaurant overview JSON, including coordinates."""
    url = f"{overview_base(locale)}/data/1.0/restaurant/{int(location)}/overview"
    token = visitor_token()
    headers = {
        "Accept": "application/json,text/plain,*/*",
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": _ACCEPT_LANGUAGE.get((locale or "").strip().lower(), "en-US,en;q=0.9"),
        "Cookie": f"TAUnique={token}",
        "Referer": f"{overview_base(locale)}/",
        "User-Agent": _USER_AGENT,
        "X-Requested-By": token,
    }
    request = urllib.request.Request(url, headers=headers, method="GET")
    open_request = opener or _default_open
    try:
        raw = open_request(request, timeout)
    except HTTPError as error:
        if error.code == 404:
            return {}
        retry_after = error.headers.get("Retry-After") if error.headers else None
        raise status_error(url, error.code, f"Tripadvisor overview HTTP {error.code}", retry_after) from error
    except OSError:
        if overview_base(locale) == WEB_BASE:
            raise
        return restaurant_overview(location, locale="en", opener=opener, timeout=timeout)
    if len(raw) > _MAX_BODY:
        raise ValueError(f"Tripadvisor overview exceeded {_MAX_BODY} bytes")
    parsed = json.loads(raw.decode("utf-8"))
    return parsed if isinstance(parsed, dict) else {}


def media_urls(media_ids: list[int], *, opener=None) -> list[str]:
    if not media_ids:
        return []
    data = gql("media", {"mediaIds": media_ids[:20]}, opener=opener)
    urls = []
    for item in data.get("Media_getMediaByIds") or []:
        template = ((item or {}).get("photoSizeDynamic") or {}).get("urlTemplate")
        if url := photo_url(template):
            urls.append(url)
    return urls
