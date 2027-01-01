"""Read public OpenRice restaurant facts over plain HTTP JSON.

Signed-out pages are enough: ``/api/v2/search`` lists restaurants and
``/api/v2/review`` returns reviews plus the restaurant payload.
"""

from __future__ import annotations

from functools import lru_cache
import json
import re
import urllib.request
from typing import Any, Callable
from urllib.parse import quote, unquote, urlencode, urlsplit

from tabetai.domain.market_food import bundled_query_aliases
from tabetai.domain.market_places import PLACES, aliases
from tabetai.providers.clients import listing
from tabetai.providers.transport.reading import LIST_S, REVIEWS_S, reader, reject_html, send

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

_CITY_PLACES = frozenset(aliases("HK", ("hong_kong", "kowloon")))
# OpenRice accepts both scripts. Keep a Chinese district in Traditional Chinese.
_PLACE_ALIASES = {
    token: names[1] if "\u4e00" <= token[0] <= "\u9fff" else names[0]
    for key, names in PLACES["HK"].items() for token in aliases("HK", [key])
}

@lru_cache(maxsize=1)
def _cuisine_aliases():
    return bundled_query_aliases("HK") | {
        "sushi": "sushi",
        "초밥": "sushi",
        "ramen": "ramen",
        "ラーメン": "ramen",
        "라면": "ramen",
        "dim sum": "dim sum",
        "hot pot": "hot pot",
        "hotpot": "hot pot",
        "yum cha": "yum cha",
        "cha chaan teng": "cha chaan teng",
        "wonton": "wonton",
        "roast goose": "roast goose",
        "claypot": "claypot rice",
        "dessert": "dessert",
        "vegetarian": "vegetarian",
        "japanese": "Japanese",
        "cantonese": "Cantonese",
        "sichuan": "Sichuan",
        "korean": "Korean",
        "italian": "Italian",
        "thai": "Thai",
        "steak": "steak",
        "cafe": "cafe"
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
    return listing.place_id(value, bare=_ID_RE.fullmatch, path=_PATH_ID_RE.search, owns=is_openrice_host)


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
    return listing.photo(value, lambda host: host in _PHOTO_HOSTS or host.endswith(".orstatic.com"))


def cuisine_query(name: str | None) -> str:
    return listing.alias(name, _cuisine_aliases())


def search_queries(text: str | None) -> list[str]:
    return listing.with_alias(text, _cuisine_aliases())


def place_query(area: str | None) -> str | None:
    """Return the OpenRice where-text for a Hong Kong area."""
    text = (area or "").strip()
    if not text:
        return None
    matched = [(len(token), token.casefold() in _CITY_PLACES or token in _CITY_PLACES, name)
               for token, name in _PLACE_ALIASES.items() if listing.contains(text, token)]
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


_default_open = reader("openrice", _MAX_BODY, compressed=True, keep={
    "/api/v2/search?": LIST_S, "/api/v2/review?": REVIEWS_S})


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
    raw = send(request, timeout, opener or _default_open, "OpenRice", _MAX_BODY)
    reject_html(raw, url, "OpenRice", provider="openrice", record_refusal=opener is None)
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
    day: str | None = None,
    people: int | None = None,
    locale: str = "tw",
    opener: Callable | None = None,
) -> dict[str, Any]:
    """`day` and `people` fill `tmBookingWidget.timeSlots` of each place that takes bookings."""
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
            **({"bookingDate": day, "seat": people} if day else {}),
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
