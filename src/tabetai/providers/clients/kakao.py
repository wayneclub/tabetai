"""Read public Kakao Map restaurant facts over plain HTTP.

Signed-out pages are enough. Daum's place collection lists Kakao Map
restaurants with the star rating and review count the map shows. Place
detail, reviews, menus and photos come from ``place-api.map.kakao.com``. Kakao Map
search JSON asks for a gate token, so Tabetai does not call it. The official
Local REST API needs a key and returns no ratings.
"""

from __future__ import annotations

import html
import json
import re
from typing import Any, Callable
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request

from tabetai.providers.clients import listing
from tabetai.providers.clients.korean_query import cuisine_query, place_query, search_text
from tabetai.providers.transport.reading import PAGE_S, REVIEWS_S, reader, reject_html, send

WEB_BASE = "https://place.map.kakao.com"
SEARCH_URL = "https://search.daum.net/search"
PANEL_URL = "https://place-api.map.kakao.com/places/panel3"
REVIEWS_URL = "https://place-api.map.kakao.com/places/tab/reviews/kakaomap"
PHOTOS_URL = "https://place-api.map.kakao.com/places/tab/photos"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_HOSTS = frozenset({
    "place.map.kakao.com",
    "m.place.map.kakao.com",
})
_MAP_HOSTS = frozenset({"map.kakao.com", "m.map.kakao.com"})
_PHOTO_HOSTS = frozenset({
    "t1.kakaocdn.net",
    "t1.daumcdn.net",
    "img1.kakaocdn.net",
    "postfiles.pstatic.net",
    "blogfiles.pstatic.net",
})
_ID_RE = re.compile(r"^\d{5,}$")
_PATH_ID_RE = re.compile(r"/(\d{5,})(?:/|$|#|\?)")
_ITEM_RE = re.compile(r'<li>\s*<div class="cont_info">(.*?)</li>', re.S)
# The words of the search are in bold inside a name: 영진<b>돼지국밥</b> 본점.
_NAME_RE = re.compile(r'class="fn_tit"[^>]*>\s*(.*?)\s*</a>', re.S)
_CATEGORY_RE = re.compile(r'class="f_nb">\s*([^<]+?)\s*</span>')
_RATING_RE = re.compile(r'(?:class="f_red">|star_on"></span>)\s*([0-9.]+)\s*(?:</span>)?\s*\((\d[\d,]*)\+?\)')
_ADDR_RE = re.compile(r'class="txt_addr"[^>]*>\s*([^<]+?)\s*</', re.S)
_PHOTO_RE = re.compile(r'data-original-src="([^"]+)"')
_FNAME_RE = re.compile(r"[?&]fname=([^&]+)")
_TAG_RE = re.compile(r"<[^>]+>")


def restaurant_id(value: str | None) -> str | None:
    """Return the numeric Kakao Map place id from a URL, path, or bare id."""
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
    host = (parts.hostname or "").lower()
    if parts.scheme in ("https", "http"):
        if parts.username or parts.password:
            return None
        if host in _HOSTS:
            match = _PATH_ID_RE.search(parts.path)
            return match.group(1) if match else None
        if host in _MAP_HOSTS:
            query = parts.query or ""
            for key in ("itemId", "itemid", "id"):
                found = re.search(rf"(?:^|&){key}=(\d{{5,}})", query)
                if found:
                    return found.group(1)
            match = _PATH_ID_RE.search(parts.path)
            return match.group(1) if match else None
        return None
    match = _PATH_ID_RE.search(text if text.startswith("/") else f"/{text}")
    return match.group(1) if match else None


def restaurant_url(restaurant: str | None) -> str | None:
    """Return the canonical HTTPS Kakao Map place URL."""
    ident = restaurant if isinstance(restaurant, str) and _ID_RE.fullmatch(restaurant) else restaurant_id(restaurant)
    if not ident:
        return None
    return f"{WEB_BASE}/{ident}"


parse_count = listing.count
parse_rating = listing.rating


def card_photo(url: str) -> str:
    """Kakao's own smaller copy. An original is often over 1 MB, too large for a card."""
    if urlsplit(url).hostname != "t1.kakaocdn.net":
        return url
    size = "R400x0.q50" if "/kakaomapPhoto/" in url else "R736x0.q50"  # a guest's photo comes as PNG, 1 MB at 736 px
    return f"https://img1.kakaocdn.net/cthumb/local/{size}/?fname=" + quote(url, safe="")


def photo_url(url: Any) -> str | None:
    if not isinstance(url, str) or not url.strip():
        return None
    text = html.unescape(url.strip())
    if "fname=" in text:
        found = _FNAME_RE.search(text)
        if found:
            text = unquote(found.group(1))
    if text.startswith("http://"):
        text = "https://" + text[len("http://"):]
    if text.startswith("//"):
        text = "https:" + text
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


def _plain(text: Any) -> str | None:
    if not isinstance(text, str):
        return None
    cleaned = html.unescape(_TAG_RE.sub("", text)).strip()
    return cleaned or None


def parse_list(page: str) -> list[dict[str, Any]]:
    """Read Kakao Map place rows from a Daum search page."""
    rows = []
    seen: set[str] = set()
    for block in _ITEM_RE.findall(page or ""):
        ident_match = re.search(r"place\.map\.kakao\.com/(\d{5,})", block)
        name_match = _NAME_RE.search(block)
        name = _plain(name_match.group(1) if name_match else None)
        if not ident_match or not name:
            continue
        ident = ident_match.group(1)
        if ident in seen:
            continue
        seen.add(ident)
        rating = _RATING_RE.search(block)
        photo = _PHOTO_RE.search(block)
        category = _plain((_CATEGORY_RE.search(block).group(1) if _CATEGORY_RE.search(block) else None))
        address = _plain((_ADDR_RE.search(block).group(1) if _ADDR_RE.search(block) else None))
        rows.append({
            "id": ident,
            "name": name,
            "category": category,
            "rating": parse_rating(rating.group(1) if rating else None),
            "reviews": parse_count(rating.group(2) if rating else None),
            "address": address,
            "photo_url": photo_url(photo.group(1) if photo else None),
        })
    return rows


_default_open = reader("kakao", _MAX_BODY, compressed=True, keep={
    "/places/panel3/": PAGE_S, "/places/tab/": REVIEWS_S})


def _read(url: str, *, headers: dict[str, str], timeout: float, opener: Callable | None) -> bytes:
    request = Request(url, headers=headers, method="GET")
    return send(request, timeout, opener or _default_open, "Kakao Map", _MAX_BODY)


def search_page(query: str, *, timeout: float = 20.0, opener: Callable | None = None) -> str:
    url = f"{SEARCH_URL}?w=tot&q={quote(query)}"
    raw = _read(
        url,
        headers={
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "ko-KR,ko;q=0.9",
            "Referer": "https://search.daum.net/",
            "User-Agent": _USER_AGENT,
        },
        timeout=timeout,
        opener=opener,
    )
    return raw.decode("utf-8", "replace")


def list_restaurants(query: str, *, opener: Callable | None = None) -> list[dict[str, Any]]:
    return parse_list(search_page(query, opener=opener))


def _json(url: str, *, opener: Callable | None = None) -> dict[str, Any]:
    raw = _read(
        url,
        headers={
            "Accept": "application/json, text/plain, */*",
            "pf": "web",
            "appVersion": "6.6.0",
            "Referer": f"{WEB_BASE}/",
            "User-Agent": _USER_AGENT,
        },
        timeout=20.0,
        opener=opener,
    )
    reject_html(raw, url, "Kakao Map", provider="kakao", record_refusal=opener is None)
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Kakao Map returned an unreadable payload") from error
    if not isinstance(parsed, dict):
        raise ValueError("Kakao Map returned an unexpected payload")
    return parsed


def panel(ident: str, *, opener: Callable | None = None) -> dict[str, Any]:
    return _json(f"{PANEL_URL}/{ident}", opener=opener)


def reviews(ident: str, *, page: int = 1, opener: Callable | None = None) -> dict[str, Any]:
    data = _json(f"{REVIEWS_URL}/{ident}?page={max(1, int(page))}", opener=opener)
    items = data.get("reviews") if isinstance(data.get("reviews"), list) else []
    return {
        "items": [row for row in items if isinstance(row, dict)],
        "has_next": bool(data.get("has_next")),
        "score_set": data.get("score_set") if isinstance(data.get("score_set"), dict) else {},
    }


def photos(ident: str, *, page: int = 1, opener: Callable | None = None) -> dict[str, Any]:
    data = _json(f"{PHOTOS_URL}/{ident}?page={max(1, int(page))}", opener=opener)
    items = data.get("photos") if isinstance(data.get("photos"), list) else []
    counts = data.get("counts") if isinstance(data.get("counts"), dict) else {}
    return {
        "items": [row for row in items if isinstance(row, dict)],
        "has_next": bool(data.get("has_next")),
        "total": parse_count(counts.get("total")),
    }


# Re-export the Korean query helpers Kakao Map search shares with Naver Place.
__all__ = [
    "cuisine_query",
    "list_restaurants",
    "panel",
    "parse_list",
    "photo_url",
    "photos",
    "place_query",
    "restaurant_id",
    "restaurant_url",
    "reviews",
    "search_text",
]
