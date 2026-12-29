"""Read public iFoodie restaurant facts over plain HTTP JSON.

Signed-out pages are enough: ``https://ifoodie.tw/api`` answers explore,
restaurant, check-in, dish, menu-photo and gallery reads with no login cookie.
The website itself is Traditional Chinese; locale only changes the search
aliases Tabetai sends.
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

WEB_BASE = "https://ifoodie.tw"
API_BASE = "https://ifoodie.tw/api"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_HOSTS = frozenset({"ifoodie.tw", "www.ifoodie.tw"})
_ID_RE = re.compile(r"^[0-9a-f]{24}$", re.I)
_PATH_ID_RE = re.compile(r"^/restaurant/([0-9a-f]{24})(?:-|$)", re.I)

_CITIES = (
    ("台北市", "台北市"), ("臺北市", "台北市"), ("台北", "台北市"), ("臺北", "台北市"),
    ("taipei", "台北市"), ("타이베이", "台北市"),
    ("新北市", "新北市"), ("新北", "新北市"), ("new taipei", "新北市"),
    ("桃園市", "桃園市"), ("桃園", "桃園市"), ("taoyuan", "桃園市"),
    ("台中市", "台中市"), ("臺中市", "台中市"), ("台中", "台中市"), ("臺中", "台中市"),
    ("taichung", "台中市"),
    ("台南市", "台南市"), ("臺南市", "台南市"), ("台南", "台南市"), ("臺南", "台南市"),
    ("tainan", "台南市"),
    ("高雄市", "高雄市"), ("高雄", "高雄市"), ("kaohsiung", "高雄市"),
    ("基隆市", "基隆市"), ("基隆", "基隆市"), ("keelung", "基隆市"),
    ("新竹市", "新竹市"), ("新竹縣", "新竹縣"), ("新竹", "新竹市"), ("hsinchu", "新竹市"),
    ("嘉義市", "嘉義市"), ("嘉義縣", "嘉義縣"), ("嘉義", "嘉義市"),
    ("宜蘭縣", "宜蘭縣"), ("宜蘭", "宜蘭縣"), ("yilan", "宜蘭縣"),
    ("花蓮縣", "花蓮縣"), ("花蓮", "花蓮縣"), ("hualien", "花蓮縣"),
    ("台東縣", "台東縣"), ("臺東縣", "台東縣"), ("台東", "台東縣"),
    ("屏東縣", "屏東縣"), ("屏東", "屏東縣"),
    ("彰化縣", "彰化縣"), ("彰化", "彰化縣"),
    ("南投縣", "南投縣"), ("南投", "南投縣"),
    ("苗栗縣", "苗栗縣"), ("苗栗", "苗栗縣"),
    ("雲林縣", "雲林縣"), ("雲林", "雲林縣"),
    ("澎湖縣", "澎湖縣"), ("澎湖", "澎湖縣"),
    ("金門縣", "金門縣"), ("金門", "金門縣"),
)

_DISTRICTS = (
    "中正區", "大同區", "中山區", "松山區", "大安區", "萬華區", "信義區", "士林區",
    "北投區", "內湖區", "南港區", "文山區", "板橋區", "三重區", "中和區", "永和區",
    "新莊區", "新店區", "土城區", "蘆洲區", "汐止區", "樹林區", "淡水區",
)

_AREA_ALIASES = {
    "ximending": "萬華區", "西門町": "萬華區", "西門": "萬華區",
    "xinyi": "信義區", "daan": "大安區", "da'an": "大安區",
}

_CUISINE_ALIASES = {
    "sushi": "壽司", "壽司": "壽司", "寿司": "壽司", "초밥": "壽司",
    "ramen": "拉麵", "拉麵": "拉麵", "拉面": "拉麵", "ラーメン": "拉麵", "라면": "拉麵",
    "hot pot": "火鍋", "hotpot": "火鍋", "火鍋": "火鍋", "火锅": "火鍋",
    "yakiniku": "燒肉", "燒肉": "燒肉", "烧肉": "燒肉", "焼肉": "燒肉",
    "izakaya": "居酒屋", "居酒屋": "居酒屋",
    "dumpling": "餃子", "dumplings": "餃子", "餃子": "餃子", "饺子": "餃子",
    "beef noodle": "牛肉麵", "牛肉麵": "牛肉麵", "牛肉面": "牛肉麵",
    "brunch": "早午餐", "早午餐": "早午餐",
    "dessert": "甜點", "甜點": "甜點", "甜点": "甜點",
    "vegetarian": "素食", "素食": "素食",
    "japanese": "日本料理", "日本料理": "日本料理", "日本菜": "日本料理",
    "italian": "義式料理", "義式料理": "義式料理", "意大利": "義式料理",
    "korean": "韓式", "韓式": "韓式", "韩式": "韓式",
    "thai": "泰式", "泰式": "泰式",
}

_SORTS = {
    "rating": "rating",
    "highest_rated": "rating",
    "score": "rating",
    "popular": "popular",
    "reviews": "popular",
    "review_count": "popular",
    "recent": "recent",
}


def is_ifoodie_host(host: str | None) -> bool:
    return bool(host) and host.lower() in _HOSTS


def restaurant_id(value: str | None) -> str | None:
    """Return the 24-character iFoodie restaurant id from a URL, path, or bare id."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if _ID_RE.fullmatch(text):
        return text.lower()
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme in ("https", "http"):
        if not is_ifoodie_host(parts.hostname):
            return None
        match = _PATH_ID_RE.match(parts.path)
        return match.group(1).lower() if match else None
    match = _PATH_ID_RE.match(text if text.startswith("/") else f"/{text}")
    return match.group(1).lower() if match else None


def restaurant_url(restaurant: str | None, name: str | None = None) -> str | None:
    """Return the canonical HTTPS iFoodie restaurant URL."""
    ident = restaurant_id(restaurant) if restaurant and not _ID_RE.fullmatch(restaurant or "") else (
        restaurant.lower() if isinstance(restaurant, str) and _ID_RE.fullmatch(restaurant) else restaurant_id(restaurant)
    )
    if not ident:
        return None
    slug = quote((name or "").strip(), safe="")
    return f"{WEB_BASE}/restaurant/{ident}-{slug}" if slug else f"{WEB_BASE}/restaurant/{ident}"


def cuisine_query(name: str | None) -> str:
    text = (name or "").strip()
    if not text:
        return text
    return _CUISINE_ALIASES.get(text.casefold(), _CUISINE_ALIASES.get(text, text))


def search_queries(text: str | None) -> list[str]:
    """Return the typed words, plus a Chinese cuisine label when they name one."""
    raw = (text or "").strip()
    if not raw:
        return []
    queries = [raw]
    translated = cuisine_query(raw)
    if translated and translated.casefold() != raw.casefold():
        queries.append(translated)
    return queries


def resolve_place(area: str | None) -> tuple[str | None, str | None]:
    """Return ``(city_name, area_name)`` as iFoodie spells them."""
    text = (area or "").strip()
    if not text:
        return None, None
    low = text.casefold()
    city = None
    for token, name in _CITIES:
        if token.casefold() in low or token in text:
            city = name
            break
    district = next((name for name in _DISTRICTS if name in text), None)
    if district is None:
        district = next((mapped for alias, mapped in _AREA_ALIASES.items() if alias in low or alias in text), None)
    if city is None and district:
        city = "台北市"
    return city, district


def sort_key(sort: str | None) -> str | None:
    return _SORTS.get((sort or "").strip().lower())


def api_sort(sort: str | None) -> str | None:
    """iFoodie's `order_by=rating` follows the imported score and puts unrated shops first."""
    key = sort_key(sort)
    if key == "rating":
        return "popular"
    return key


def price_level(budget_max: int | None) -> str | None:
    """Map a per-person TWD ceiling onto iFoodie's 1–4 price bands."""
    if budget_max is None:
        return None
    if budget_max <= 150:
        return "1"
    if budget_max <= 400:
        return "2"
    if budget_max <= 800:
        return "3"
    return "4"


def _default_open(request: urllib.request.Request, timeout: float) -> bytes:
    with paced.urlopen(request, timeout, "ifoodie") as response:
        return response.read(_MAX_BODY + 1)


def api_get(
    path: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """GET one iFoodie JSON API path and return the decoded object."""
    query = urlencode({key: value for key, value in (params or {}).items() if value not in (None, "")})
    url = f"{API_BASE}{path}"
    if query:
        url = f"{url}?{query}"
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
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
        raise status_error(url, error.code, f"iFoodie HTTP {error.code}", retry_after) from error
    if len(raw) > _MAX_BODY:
        raise ValueError(f"iFoodie response exceeded {_MAX_BODY} bytes")
    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, dict) or not parsed.get("success"):
        raise ValueError(f"iFoodie API rejected {path}")
    return parsed


def explore(
    *,
    city: str | None = None,
    area: str | None = None,
    query: str | None = None,
    sort: str | None = None,
    limit: int = 15,
    offset: int = 0,
    price_level: str | None = None,
    opening: bool = False,
    opener: Callable | None = None,
) -> dict[str, Any]:
    payload = api_get(
        "/restaurant/explore/",
        {
            "city_name": city,
            "area_name": area,
            "q": query,
            "order_by": sort,
            "limit": max(1, int(limit)),
            "offset": max(0, int(offset)),
            "price_level": price_level,
            "opening": "true" if opening else None,
        },
        opener=opener,
    )
    rows = payload.get("response") if isinstance(payload.get("response"), list) else []
    info = payload.get("info") if isinstance(payload.get("info"), dict) else {}
    return {"restaurants": [row for row in rows if isinstance(row, dict)], "info": info}


def search_name(query: str, *, limit: int = 10, opener: Callable | None = None) -> list[dict[str, Any]]:
    payload = api_get("/restaurant/search/", {"q": query, "limit": max(1, int(limit))}, opener=opener)
    rows = payload.get("response") if isinstance(payload.get("response"), list) else []
    return [row for row in rows if isinstance(row, dict)]


def restaurant(ident: str, *, opener: Callable | None = None) -> dict[str, Any]:
    payload = api_get(f"/restaurant/{ident}/", {"web_page": "true"}, opener=opener)
    data = payload.get("response")
    if not isinstance(data, dict):
        raise ValueError("iFoodie restaurant payload is missing")
    return data


def checkins(
    ident: str,
    *,
    limit: int = 10,
    offset: int = 0,
    opener: Callable | None = None,
) -> list[dict[str, Any]]:
    payload = api_get(
        "/checkin/",
        {"restaurant_id": ident, "limit": max(1, int(limit)), "offset": max(0, int(offset))},
        opener=opener,
    )
    rows = payload.get("response") if isinstance(payload.get("response"), list) else []
    return [row for row in rows if isinstance(row, dict)]


def photos(ident: str, *, limit: int = 24, opener: Callable | None = None) -> list[dict[str, Any]]:
    payload = api_get(f"/restaurant/{ident}/photos/", {"limit": max(1, int(limit))}, opener=opener)
    rows = payload.get("response") if isinstance(payload.get("response"), list) else []
    return [row for row in rows if isinstance(row, dict)]


def _paged_rows(
    path: str,
    params: dict[str, Any] | None = None,
    *,
    page_size: int = 20,
    max_pages: int = 10,
    opener: Callable | None = None,
) -> list[dict[str, Any]]:
    """Read every page of a restaurant list until iFoodie stops returning new ids."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    offset = 0
    size = max(1, int(page_size))
    for _ in range(max(1, int(max_pages))):
        payload = api_get(path, {**(params or {}), "limit": size, "offset": offset}, opener=opener)
        batch = payload.get("response") if isinstance(payload.get("response"), list) else []
        added = 0
        for row in batch:
            if not isinstance(row, dict):
                continue
            key = str(row.get("id") or "")
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            rows.append(row)
            added += 1
        if not batch or added == 0:
            break
        offset += len(batch)
    return rows


def dishes(ident: str, *, opener: Callable | None = None) -> list[dict[str, Any]]:
    """Read recommended dishes with prices from the signed-out dish list."""
    return _paged_rows(f"/restaurant/{ident}/dish/", page_size=50, opener=opener)


def menu_photos(ident: str, *, opener: Callable | None = None) -> list[dict[str, Any]]:
    """Read menu photos. The public web client sends ``tok=ifoodie`` on this path."""
    return _paged_rows(
        f"/restaurant/{ident}/menu/",
        {"tok": "ifoodie"},
        page_size=20,
        opener=opener,
    )
