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
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit

from tabetai.providers.transport import paced
from tabetai.providers.transport.errors import status_error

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
_REGIONS = (
    ("bangkok", 1), ("曼谷", 1), ("กรุงเทพ", 1), ("กรุงเทพมหานคร", 1), ("バンコク", 1), ("방콕", 1),
    ("chiang mai", 373), ("chiangmai", 373), ("清邁", 373), ("清迈", 373), ("เชียงใหม่", 373),
    ("チェンマイ", 373),
    ("phuket", 843), ("普吉", 843), ("ภูเก็ต", 843), ("プーケット", 843),
    ("pattaya", 269), ("chonburi", 269), ("chon buri", 269), ("芭達雅", 269), ("芭堤雅", 269),
    ("พัทยา", 269), ("ชลบุรี", 269),
    ("hua hin", 351), ("hua-hin", 351), ("華欣", 351), ("หัวหิน", 351),
    ("chiang rai", 567), ("清萊", 567), ("เชียงราย", 567),
    ("krabi", 842), ("甲米", 842), ("กระบี่", 842),
    ("samui", 844), ("koh samui", 844), ("蘇梅", 844), ("เกาะสมุย", 844),
    ("hat yai", 860), ("hatyai", 860), ("合艾", 860), ("หาดใหญ่", 860),
    ("ayutthaya", 360), ("大城", 360), ("อยุธยา", 360),
    ("khon kaen", 568), ("孔敬", 568), ("ขอนแก่น", 568),
    ("nakhon ratchasima", 566), ("korat", 566), ("呵叻", 566),
    ("udon thani", 569), ("烏隆", 569),
    ("sukhumvit", 1), ("thonglor", 1), ("thong lor", 1), ("silom", 1), ("siam", 1),
    ("ari", 1), ("ekkamai", 1), ("thonglo", 1), ("asok", 1), ("asoke", 1),
)
_CITY_TOKENS = frozenset({
    "bangkok", "曼谷", "กรุงเทพ", "กรุงเทพมหานคร", "バンコク", "방콕",
    "chiang mai", "chiangmai", "清邁", "清迈", "เชียงใหม่", "チェンマイ",
    "phuket", "普吉", "ภูเก็ต", "プーケット",
    "pattaya", "chonburi", "chon buri", "芭達雅", "芭堤雅", "พัทยา", "ชลบุรี",
    "hua hin", "hua-hin", "華欣", "หัวหิน",
    "chiang rai", "清萊", "เชียงราย",
    "krabi", "甲米", "กระบี่",
    "samui", "koh samui", "蘇梅", "เกาะสมุย",
    "hat yai", "hatyai", "合艾", "หาดใหญ่",
    "ayutthaya", "大城", "อยุธยา",
    "khon kaen", "孔敬", "ขอนแก่น",
    "nakhon ratchasima", "korat", "呵叻",
    "udon thani", "烏隆",
    "thailand", "泰國", "泰国", "タイ", "태국",
})

_CUISINE_ALIASES = {
    "sushi": "sushi", "壽司": "ซูชิ", "寿司": "ซูชิ", "초밥": "ซูชิ", "ซูชิ": "ซูชิ",
    "ramen": "ramen", "拉麵": "ราเมน", "拉面": "ราเมน", "ラーメン": "ราเมน", "라면": "ราเมน",
    "ราเมน": "ราเมน",
    "som tam": "ส้มตำ", "somtum": "ส้มตำ", "ส้มตำ": "ส้มตำ", "青木瓜沙拉": "ส้มตำ",
    "pad thai": "ผัดไทย", "ผัดไทย": "ผัดไทย", "泰式炒河粉": "ผัดไทย",
    "boat noodles": "ก๋วยเตี๋ยวเรือ", "ก๋วยเตี๋ยวเรือ": "ก๋วยเตี๋ยวเรือ",
    "khao soi": "ข้าวซอย", "ข้าวซอย": "ข้าวซอย", "泰北咖哩麵": "ข้าวซอย",
    "mango sticky rice": "ข้าวเหนียวมะม่วง", "ข้าวเหนียวมะม่วง": "ข้าวเหนียวมะม่วง",
    "seafood": "อาหารทะเล", "海鮮": "อาหารทะเล", "อาหารทะเล": "อาหารทะเล",
    "steak": "สเต๊ก", "牛排": "สเต๊ก", "สเต๊ก": "สเต๊ก",
    "cafe": "คาเฟ่", "咖啡": "คาเฟ่", "คาเฟ่": "คาเฟ่",
    "japanese": "อาหารญี่ปุ่น", "日本料理": "อาหารญี่ปุ่น", "อาหารญี่ปุ่น": "อาหารญี่ปุ่น",
    "thai": "อาหารไทย", "泰式": "อาหารไทย", "อาหารไทย": "อาหารไทย",
    "korean": "อาหารเกาหลี", "韓式": "อาหารเกาหลี",
    "italian": "อาหารอิตาเลียน", "義式": "อาหารอิตาเลียน",
    "vegetarian": "อาหารมังสวิรัติ", "素食": "อาหารมังสวิรัติ",
    "dessert": "ของหวาน", "甜點": "ของหวาน",
    "hot pot": "ชาบู", "hotpot": "ชาบู", "火鍋": "ชาบู", "ชาบู": "ชาบู",
    "izakaya": "อิซากายะ", "居酒屋": "อิซากายะ",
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
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if _PUBLIC_ID_RE.fullmatch(text):
        return text
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme in ("https", "http"):
        if parts.username or parts.password or not is_wongnai_host(parts.hostname):
            return None
        match = _PATH_RE.match(parts.path)
        return match.group(1) if match else None
    match = _PATH_RE.match(text if text.startswith("/") else f"/{text}")
    return match.group(1) if match else None


def restaurant_url(restaurant: str | None) -> str | None:
    """Return the canonical HTTPS Wongnai restaurant URL."""
    ident = restaurant_id(restaurant) if restaurant else None
    if not ident:
        return None
    return f"{WEB_BASE}/restaurants/{quote(ident, safe='-._')}"


def photo_url(value: Any) -> str | None:
    if isinstance(value, dict):
        value = value.get("contentUrl") or value.get("url") or value.get("photoUrl")
    if not isinstance(value, str) or not value:
        return None
    if value.startswith("//"):
        value = "https:" + value
    if value.startswith("http://"):
        value = "https://" + value[len("http://"):]
    if not value.startswith("https://"):
        return None
    host = urlsplit(value).hostname or ""
    return value if host in _PHOTO_HOSTS or host.endswith(".wongnai.com") else None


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


def resolve_region(area: str | None) -> int | None:
    """Return the Wongnai region id for a Thai city or neighbourhood."""
    text = (area or "").strip()
    if not text:
        return None
    matched = [(len(token), region) for token, region in _REGIONS if _contains(text, token)]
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


def _default_open(request: urllib.request.Request, timeout: float) -> bytes:
    with paced.urlopen(request, timeout, "wongnai") as response:
        return response.read(_MAX_BODY + 1)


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
    open_request = opener or _default_open
    try:
        raw = open_request(request, timeout)
    except HTTPError as error:
        retry_after = error.headers.get("Retry-After") if error.headers else None
        raise status_error(url, error.code, f"Wongnai HTTP {error.code}", retry_after) from error
    if len(raw) > _MAX_BODY:
        raise ValueError(f"Wongnai response exceeded {_MAX_BODY} bytes")
    return raw.decode("utf-8", "replace")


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
