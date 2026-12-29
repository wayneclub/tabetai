"""Read public Catchtable restaurant facts over plain HTTP.

Signed-out pages are enough. Keyword search, shop detail, menus, photos and
recommended reviews answer GET JSON. Availability POSTs use the same public
payload encoding the Catchtable site uses. Tabetai never submits, changes or
cancels a booking.
"""

from __future__ import annotations

import base64
import json
import re
import time
import urllib.request
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request

from tabetai.providers.clients.korean_query import cuisine_query, place_query, search_text
from tabetai.providers.transport import paced
from tabetai.providers.transport.errors import status_error

WEB_BASE = "https://www.catchtable.net"
API_BASE = "https://api.catchtable.net"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_HOSTS = frozenset({
    "www.catchtable.net",
    "catchtable.net",
    "www.catchtable.co.kr",
    "catchtable.co.kr",
})
_PHOTO_HOSTS = frozenset({
    "ugc-images.catchtable.co.kr",
    "images.catchtable.co.kr",
})
_ALIAS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,80}$")
_SHOP_REF_RE = re.compile(r"^[A-Za-z0-9_-]{16,}$")
_PATH_RE = re.compile(r"/shop/([^/?#]+)", re.I)
_SALT = "hrLz5i4cZj8Emrh24GYKIhZ5IZLuwNqu"
_LOCALE = {
    "tw": "zh-TW",
    "cn": "zh-CN",
    "en": "en-US",
    "kr": "ko-KR",
    "th": "en-US",
    "ja": "ja-JP",
    "jp": "ja-JP",
}


def locale_code(locale: str | None) -> str:
    return _LOCALE.get((locale or "tw").strip().lower(), "zh-TW")


def restaurant_id(value: str | None) -> str | None:
    """Return a Catchtable alias or shopRef from a URL, path, or bare id."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if _ALIAS_RE.fullmatch(text) or _SHOP_REF_RE.fullmatch(text):
        return text
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme in ("https", "http"):
        if parts.username or parts.password or host not in _HOSTS:
            return None
        match = _PATH_RE.search(parts.path)
        return match.group(1) if match else None
    match = _PATH_RE.search(text if text.startswith("/") else f"/{text}")
    return match.group(1) if match else None


def restaurant_url(restaurant: str | None) -> str | None:
    ident = restaurant_id(restaurant)
    if not ident:
        return None
    return f"{WEB_BASE}/shop/{quote(ident, safe='-_.~')}"


def parse_rating(value: Any) -> float | None:
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            rating = float(value.replace(",", ""))
        except ValueError:
            return None
        return rating if rating > 0 else None
    return None


def parse_count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None


def photo_url(url: Any) -> str | None:
    if not isinstance(url, str) or not url.strip():
        return None
    text = url.strip()
    if text.startswith("http://"):
        text = "https://" + text[len("http://"):]
    if not text.startswith("https://"):
        return None
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.username or parts.password or host not in _PHOTO_HOSTS:
        return None
    return text


def encode_payload(payload: dict[str, Any], *, now_ms: int | None = None) -> dict[str, str]:
    """Encode a Catchtable POST body the way the public site does."""
    now = int(time.time() * 1000) if now_ms is None else int(now_ms)
    bucket = (now // 300000) * 300000
    hashed = 2166136261
    for char in f"{bucket}{_SALT}":
        hashed ^= ord(char)
        hashed = (hashed * 16777619) & 0xFFFFFFFF
    key = bytes((hashed & 255, (hashed >> 8) & 255, (hashed >> 16) & 255, (hashed >> 24) & 255))
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    encoded = bytes(byte ^ key[index % 4] for index, byte in enumerate(raw))
    return {"data": base64.urlsafe_b64encode(encoded).decode("ascii").rstrip("=")}


def _default_open(request: urllib.request.Request, timeout: float) -> bytes:
    with paced.urlopen(request, timeout, "catchtable") as response:
        return response.read(_MAX_BODY + 1)


def _request(
    url: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> Any:
    request = Request(
        url,
        data=data,
        headers={
            "Accept": "application/json",
            "Origin": WEB_BASE,
            "Referer": f"{WEB_BASE}/",
            "User-Agent": _USER_AGENT,
            **({"Content-Type": "application/json"} if data is not None else {}),
            **(headers or {}),
        },
        method="POST" if data is not None else "GET",
    )
    open_request = opener or _default_open
    try:
        raw = open_request(request, timeout)
    except HTTPError as error:
        retry_after = error.headers.get("Retry-After") if error.headers else None
        raise status_error(url, error.code, f"Catchtable HTTP {error.code}", retry_after) from error
    if len(raw) > _MAX_BODY:
        raise ValueError(f"Catchtable response exceeded {_MAX_BODY} bytes")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Catchtable returned an unreadable payload") from error


def keyword_search(query: str, *, page: int = 0, locale: str = "tw", opener: Callable | None = None) -> dict[str, Any]:
    url = (
        f"{API_BASE}/api/v6/search/keyword?q={quote(query)}"
        f"&page={max(0, int(page))}&localeCode={locale_code(locale)}"
    )
    data = _request(url, opener=opener)
    block = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
    shops = block.get("shopList") if isinstance(block, dict) and isinstance(block.get("shopList"), list) else []
    return {
        "items": [row for row in shops if isinstance(row, dict)],
        "has_next": bool(block.get("hasNext")) if isinstance(block, dict) else False,
    }


def shop_detail(ident: str, *, locale: str = "tw", opener: Callable | None = None) -> dict[str, Any]:
    url = f"{API_BASE}/api/v5/shop/detail?shopRefOrAlias={quote(ident)}&localeCode={locale_code(locale)}"
    data = _request(url, opener=opener)
    if not isinstance(data, dict) or not data.get("shopRef"):
        raise ValueError("Catchtable detail payload is missing")
    return data


def shop_menu(ident: str, *, locale: str = "tw", opener: Callable | None = None) -> dict[str, Any]:
    url = f"{API_BASE}/api/v5/shop/detail/menu?shopRefOrAlias={quote(ident)}&localeCode={locale_code(locale)}"
    data = _request(url, opener=opener)
    return data if isinstance(data, dict) else {}


def shop_photos(
    shop_ref: str,
    *,
    scroll_key: str | None = None,
    size: int = 50,
    opener: Callable | None = None,
) -> dict[str, Any]:
    url = f"{API_BASE}/api/v5/shop/photo?shopRef={quote(shop_ref)}&size={max(1, int(size))}"
    if isinstance(scroll_key, str) and scroll_key.strip():
        url += f"&scrollKey={quote(scroll_key.strip())}"
    data = _request(url, opener=opener)
    block = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
    items = block.get("list") if isinstance(block, dict) and isinstance(block.get("list"), list) else []
    return {
        "items": [row for row in items if isinstance(row, dict)],
        "has_next": bool(block.get("hasNext")) if isinstance(block, dict) else False,
        "scroll_key": block.get("scrollKey") if isinstance(block, dict) else None,
    }


def reviews(shop_ref: str, *, page: int = 0, size: int = 10, locale: str = "tw", opener: Callable | None = None) -> dict[str, Any]:
    url = (
        f"{API_BASE}/api/v5/review/recommend?shopRef={quote(shop_ref)}"
        f"&page={max(0, int(page))}&size={max(1, int(size))}&localeCode={locale_code(locale)}"
    )
    data = _request(url, opener=opener)
    items = data.get("reviewList") if isinstance(data, dict) and isinstance(data.get("reviewList"), list) else []
    return {
        "items": [row for row in items if isinstance(row, dict)],
        "has_next": bool(data.get("hasNext")) if isinstance(data, dict) else False,
    }


def time_slots(
    shop_ref: str,
    *,
    day: str,
    people: int = 2,
    clock: str = "19:00",
    locale: str = "tw",
    opener: Callable | None = None,
) -> dict[str, Any]:
    visit = clock.replace(":", "")[:4] if clock else "1900"
    payload = {"shopRef": shop_ref, "searchDate": day, "visitTime": visit, "personCount": int(people)}
    url = f"{API_BASE}/api/v5/shop/timeslot-enc?localeCode={locale_code(locale)}"
    data = _request(
        url,
        data=json.dumps(encode_payload(payload)).encode("utf-8"),
        headers={"shopRef": shop_ref, "x-transaction-id": "0"},
        opener=opener,
    )
    return data if isinstance(data, dict) else {}


def day_slots(shop_ref: str, *, locale: str = "tw", opener: Callable | None = None) -> dict[str, Any]:
    url = f"{API_BASE}/api/v5/shop/dayslot-enc?localeCode={locale_code(locale)}"
    data = _request(
        url,
        data=json.dumps(encode_payload({"shopRef": shop_ref})).encode("utf-8"),
        headers={"shopRef": shop_ref, "x-transaction-id": "0"},
        opener=opener,
    )
    return data if isinstance(data, dict) else {}


def search_queries(area: str | None, words: str | None = None) -> list[str]:
    """Catchtable keyword search is strongest with one place or cuisine phrase."""
    primary = search_text(area, words)
    queries = [primary] if primary else []
    cuisine = cuisine_query(words) if words else ""
    place = place_query(area) if area else ""
    extras = [cuisine, (words or "").strip()]
    # A cuisine search must not fall back to the area alone: that lists every shop there.
    if not words:
        extras.extend((place, (area or "").strip()))
    for item in extras:
        if item and item not in queries:
            queries.append(item)
    return queries


__all__ = [
    "cuisine_query",
    "day_slots",
    "encode_payload",
    "keyword_search",
    "locale_code",
    "photo_url",
    "place_query",
    "restaurant_id",
    "restaurant_url",
    "reviews",
    "search_queries",
    "search_text",
    "shop_detail",
    "shop_menu",
    "shop_photos",
    "time_slots",
]
