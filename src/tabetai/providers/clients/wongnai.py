"""Read public Wongnai restaurant facts over plain HTTP.

Signed-out list, restaurant, review and photo pages embed ``window._wn``.
The JSON ``/_api`` paths asked for a bot check when measured, so Tabetai
reads the same server-rendered payload the website already ships. Locale
only changes the page language and the search aliases.
"""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any, Callable
from urllib.parse import quote, urlencode

from tabetai.domain.market_food import BUNDLED
from tabetai.domain.market_places import aliases
from tabetai.providers.clients import listing
from tabetai.providers.transport.cooldown import Cooldown
from tabetai.providers.transport.errors import status_error
from tabetai.providers.transport.reading import reader, send

WEB_BASE = "https://www.wongnai.com"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_HOSTS = frozenset({"www.wongnai.com", "wongnai.com"})
_PHOTO_HOSTS = frozenset({"img.wongnai.com", "img1.wongnai.com"})
_PUBLIC_ID_RE = re.compile(r"^[0-9]+[A-Za-z][A-Za-z0-9]*$")
_PATH_RE = re.compile(r"^/restaurants/([^/?#]+)", re.I)
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
_TAG_RE = re.compile(r"<[^>]+>")
_VERIFICATION_RE = re.compile(
    r"(?:verify you are human|captcha|cf-challenge|challenge-platform|"
    r"access denied|bot check|just a moment|datadome|incapsula|px-captcha)",
    re.I,
)

_LOCALE = {
    "tw": "th",
    "cn": "th",
    "en": "en",
    "kr": "en",
    "th": "th",
    "ja": "en",
    "jp": "en",
}

# Wongnai region ids measured from public list pages.
_REGION_IDS = {
    "bangkok": 1, "chiang_mai": 373, "phuket": 843, "pattaya": 269, "chonburi": 269,
    "hua_hin": 351, "chiang_rai": 567, "krabi": 842, "samui": 844, "hat_yai": 860,
    "ayutthaya": 360, "khon_kaen": 568, "nakhon_ratchasima": 566, "udon_thani": 569,
}
_DISTRICT_IDS = dict.fromkeys(("sukhumvit", "thonglor", "silom", "siam", "ari", "ekkamai", "asok"), 1)
_IDS = _REGION_IDS | _DISTRICT_IDS
_REGIONS = [(token, _IDS[key]) for token, key in aliases("TH", _IDS).items()]
_CITY_TOKENS = frozenset(aliases("TH", (*_REGION_IDS, "thailand")))

_CUISINE_ALIASES = BUNDLED.query_aliases("TH") | {
    "sushi": "sushi",
    "ramen": "ramen",
    # The Thai term brings a much wider list dominated by low-review delivery shops.
    "pad_thai": "pad_thai",
}

_SORTS = {
    "rating": "1",
    "highest_rated": "1",
    "score": "1",
    "reviews": "2",
    "review_count": "2",
    "popular": "2",
    "recent": "4",
}


def locale_code(locale: str | None) -> str:
    return _LOCALE.get((locale or "tw").strip().lower(), "th")


def is_wongnai_host(host: str | None) -> bool:
    return bool(host) and host.lower() in _HOSTS


def restaurant_id(value: str | None) -> str | None:
    """Return the Wongnai public id or slug from a URL, path, or bare id."""
    return listing.place_id(value, bare=_PUBLIC_ID_RE.fullmatch, path=_PATH_RE.match, owns=is_wongnai_host)


def restaurant_url(restaurant: str | None) -> str | None:
    """Return the canonical HTTPS Wongnai restaurant URL."""
    ident = restaurant_id(restaurant) if restaurant else None
    if not ident:
        return None
    return f"{WEB_BASE}/restaurants/{quote(ident, safe='-._')}"


def photo_url(value: Any) -> str | None:
    if isinstance(value, dict):
        value = value.get("contentUrl") or value.get("url") or value.get("photoUrl")
    url = listing.photo(value, lambda host: host in _PHOTO_HOSTS or host.endswith(".wongnai.com"))
    return url and url.replace("/p/_-x_/", "/p/800x0/")  # the page leaves the size open; without one it is a 404


def cuisine_query(name: str | None) -> str:
    return listing.alias(name, _CUISINE_ALIASES)


def search_queries(text: str | None) -> list[str]:
    return listing.with_alias(text, _CUISINE_ALIASES)


def resolve_region(area: str | None) -> int | None:
    """Return the Wongnai region id for a Thai city or neighbourhood."""
    text = (area or "").strip()
    if not text:
        return None
    matched = [(len(token), region) for token, region in _REGIONS if listing.contains(text, token)]
    return max(matched)[1] if matched else None


def area_query(area: str | None) -> tuple[int | None, str | None]:
    """Region id plus leftover neighbourhood text that still belongs in ``q``."""
    text = (area or "").strip()
    region = resolve_region(text)
    leftover = text
    for token in sorted(_CITY_TOKENS, key=len, reverse=True):
        if token.isascii():
            leftover = re.sub(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", " ", leftover, flags=re.I)
        else:
            leftover = leftover.replace(token, " ")
    leftover = re.sub(r"[\s,、/]+", " ", leftover).strip()
    return region, leftover or None


def sort_key(sort: str | None) -> str | None:
    return _SORTS.get((sort or "").strip().lower())


def extract_wn(html: str) -> dict[str, Any]:
    """Parse ``window._wn`` from a signed-out Wongnai HTML page."""
    marker = re.search(r"window\._wn\s*=\s*", html or "")
    if not marker:
        raise ValueError("Wongnai page is missing window._wn")
    start = html.find("{", marker.end())
    if start < 0:
        raise ValueError("Wongnai page is missing window._wn")
    depth = 0
    in_str = False
    escape = False
    for index, char in enumerate(html[start:], start):
        if in_str:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_str = False
            continue
        if char == '"':
            in_str = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                parsed = json.loads(html[start:index + 1])
                if not isinstance(parsed, dict):
                    raise ValueError("Wongnai payload is not an object")
                return parsed
    raise ValueError("Wongnai payload is truncated")


_default_open = reader("wongnai", _MAX_BODY, compressed=True)


def fetch_html(
    path: str,
    params: dict[str, Any] | None = None,
    *,
    locale: str = "tw",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> str:
    query = urlencode({key: value for key, value in (params or {}).items() if value not in (None, "")})
    url = f"{WEB_BASE}{path}"
    if query:
        url = f"{url}?{query}"
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9,th;q=0.8" if locale_code(locale) == "en" else "th-TH,th;q=0.9,en;q=0.8",
            "Referer": f"{WEB_BASE}/",
            "User-Agent": _USER_AGENT,
        },
        method="GET",
    )
    raw = send(request, timeout, opener or _default_open, "Wongnai", _MAX_BODY)
    html = raw.decode("utf-8", "replace")
    if "window._wn" not in html and _VERIFICATION_RE.search(html):
        if opener is None:
            Cooldown("wongnai").refuse()
        raise status_error(url, 403, "Wongnai answered with a verification page")
    return html


def _store(html: str) -> dict[str, Any]:
    payload = extract_wn(html)
    store = payload.get("store")
    if not isinstance(store, dict):
        raise ValueError("Wongnai payload is missing the store")
    return store


def _page_data(node: Any) -> list[dict[str, Any]]:
    value = node.get("value") if isinstance(node, dict) else None
    if isinstance(value, dict):
        rows = value.get("data")
        if isinstance(rows, list):
            return [row for row in rows if isinstance(row, dict)]
        page = value.get("page") if isinstance(value.get("page"), dict) else {}
        entities = page.get("entities")
        if isinstance(entities, list):
            return [row for row in entities if isinstance(row, dict)]
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    return []


def list_restaurants(
    *,
    area: str | None = None,
    query: str | None = None,
    page: int = 1,
    page_size: int = 20,
    sort: str | None = None,
    locale: str = "tw",
    opener: Callable | None = None,
) -> dict[str, Any]:
    region, leftover = area_query(area)
    words = (query or "").strip()
    if leftover:
        words = " ".join(part for part in (leftover, words) if part)
    elif region is None and area:
        words = " ".join(part for part in (area.strip(), words) if part)
    html = fetch_html(
        "/restaurants",
        {
            "regions": region,
            "q": words or None,
            "page.number": max(1, int(page)),
            "page.size": max(1, int(page_size)),
            "sort.type": sort_key(sort),
            "locale": locale_code(locale),
        },
        locale=locale,
        opener=opener,
    )
    store = _store(html)
    rows = []
    for item in _page_data(store.get("searchResult")):
        business = item.get("business") if isinstance(item.get("business"), dict) else item
        if isinstance(business, dict) and (business.get("publicId") or business.get("name")):
            rows.append(business)
    value = ((store.get("searchResult") or {}).get("value")
             if isinstance(store.get("searchResult"), dict) else {}) or {}
    return {"restaurants": rows, "next": value.get("next"), "size": value.get("size")}


def restaurant(ident: str, *, locale: str = "tw", opener: Callable | None = None) -> dict[str, Any]:
    html = fetch_html(
        f"/restaurants/{quote(ident, safe='-._')}",
        {"locale": locale_code(locale)},
        locale=locale,
        opener=opener,
    )
    store = _store(html)
    business = ((store.get("business") or {}).get("value")
                if isinstance(store.get("business"), dict) else None)
    if not isinstance(business, dict):
        raise ValueError("Wongnai restaurant payload is missing")
    favourites = ((store.get("businessFavouritesMenuGroups") or {}).get("value")
                  if isinstance(store.get("businessFavouritesMenuGroups"), dict) else {}) or {}
    reviews = _page_data(store.get("reviewsPage"))
    return {"business": business, "favourites": favourites if isinstance(favourites, dict) else {},
            "reviews": reviews, "store": store}


def reviews(
    ident: str,
    *,
    page: int = 1,
    locale: str = "tw",
    opener: Callable | None = None,
) -> dict[str, Any]:
    html = fetch_html(
        f"/restaurants/{quote(ident, safe='-._')}/reviews",
        {"locale": locale_code(locale), "page.number": max(1, int(page))},
        locale=locale,
        opener=opener,
    )
    store = _store(html)
    value = ((store.get("reviewsPage") or {}).get("value")
             if isinstance(store.get("reviewsPage"), dict) else {}) or {}
    return {"items": _page_data(store.get("reviewsPage")), "next": value.get("next")}


def photos(
    ident: str,
    *,
    page: int = 1,
    locale: str = "tw",
    opener: Callable | None = None,
) -> dict[str, Any]:
    html = fetch_html(
        f"/restaurants/{quote(ident, safe='-._')}/photos",
        {"locale": locale_code(locale), "page.number": max(1, int(page))},
        locale=locale,
        opener=opener,
    )
    store = _store(html)
    value = ((store.get("businessPhotos") or {}).get("value")
             if isinstance(store.get("businessPhotos"), dict) else {}) or {}
    return {"items": _page_data(store.get("businessPhotos")), "next": value.get("next")}


def plain(text: Any) -> str | None:
    if not isinstance(text, str):
        return None
    cleaned = _TAG_RE.sub("", text).strip()
    return cleaned or None
