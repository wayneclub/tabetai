"""Read public iFoodie restaurant facts over plain HTTP JSON.

Signed-out pages are enough: ``https://ifoodie.tw/api`` answers explore,
restaurant, check-in, dish, menu-photo and gallery reads with no login cookie.
The website itself is Traditional Chinese; locale only changes the search
aliases Tabetai sends.
"""

from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import re
import urllib.request
from typing import Any, Callable
from urllib.parse import quote, urlencode, urlsplit

from tabetai.domain.market_food import bundled_query_aliases
from tabetai.domain.market_places import district_city, local_names
from tabetai.providers.clients import listing
from tabetai.providers.transport import web
from tabetai.providers.transport.disk_cache import DiskCache
from tabetai.providers.transport.reading import LIST_S, reader, reject_html, send
from tabetai.providers.transport.cooldown import refusal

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

_NAMES = local_names("TW")


def _place(text, district):
    # Longest wins: New Taipei contains Taipei, and 新竹縣 contains 新竹.
    return max(((len(token), name) for token, name in _NAMES.items()
                if name.endswith("區") == district and listing.contains(text, token)), default=(0, None))[1]


@lru_cache(maxsize=1)
def _cuisine_aliases():
    return bundled_query_aliases("TW")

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
    return listing.alias(name, _cuisine_aliases())


def search_queries(text: str | None) -> list[str]:
    """Return the typed words, plus a Chinese cuisine label when they name one."""
    return listing.with_alias(text, _cuisine_aliases())


def resolve_place(area: str | None) -> tuple[str | None, str | None]:
    """Return ``(city_name, area_name)`` as iFoodie spells them."""
    text = (area or "").strip()
    if not text:
        return None, None
    city, district = _place(text, False), _place(text, True)
    if city is None and district:
        city = district_city(district)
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


_default_open = reader("ifoodie", _MAX_BODY, keep={"/api/": LIST_S})
# These two paged lists need source-level validation, not a body-size rule.
_menu_open = reader("ifoodie", _MAX_BODY)
_MENU_PAGES = DiskCache("ifoodie-menu-pages")
_MENU_TERMINAL_S = 300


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
    fetch = opener or (_menu_open if path.endswith(("/dish/", "/menu/")) else _default_open)
    raw = send(request, timeout, fetch, "iFoodie", _MAX_BODY)
    reject_html(raw, url, "iFoodie", provider="ifoodie", record_refusal=opener is None)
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


class _PagedRows(list):
    partial = False


def _confirmed_menu_page(path: str, payload: dict, size: int, seen: set[str]) -> bool:
    """The observed successful dish/menu list envelope, with complete, unique rows."""
    if (set(payload) != {"success", "response", "info"} or payload["success"] is not True
            or payload["info"] != {} or not isinstance(payload["response"], list)):
        return False
    batch = payload["response"]
    ids = [row["id"] for row in batch if isinstance(row, dict)
           and isinstance(row.get("id"), str) and row["id"].strip()]
    if not (len(batch) <= size and len(ids) == len(batch) == len(set(ids)) and not seen.intersection(ids)):
        return False
    if path.endswith("/dish/"):
        return all(isinstance(row.get("name"), str) and row["name"].replace("🌟", "").strip() for row in batch)
    if path.endswith("/menu/"):
        for row in batch:
            url = row.get("url") or row.get("src")
            try:
                if not isinstance(url, str) or not url.startswith(("https://", "http://")) or not urlsplit(url).hostname:
                    return False
            except ValueError:
                return False
        return True
    return False


def _menu_page(path: str, params: dict, *, prefix: str | None, seen: set[str], opener: Callable | None) -> dict:
    """Keep validated pages and only a confirmed terminal page for five minutes.

    The digest of all preceding pages is the observed source revision; a different
    prefix cannot reuse a previous tail. Replace rather than retain old revisions.
    An injected transport or unconfirmed prefix does not use the persistent cache.
    """
    if opener is not None or prefix is None:
        return api_get(path, params, opener=opener)
    key = json.dumps(["ifoodie-menu-page-v1", API_BASE, path, params], sort_keys=True)
    with web.one_reader(key):
        found = _MENU_PAGES.read_json(key)
        if isinstance(found, dict) and found.get("prefix") == prefix:
            payload = found.get("payload")
            if isinstance(payload, dict) and _confirmed_menu_page(path, payload, params["limit"], seen):
                if payload["response"] or params["offset"] > 0:
                    return payload
        payload = api_get(path, params)
        if _confirmed_menu_page(path, payload, params["limit"], seen):
            batch = payload["response"]
            if batch or params["offset"] > 0:
                _MENU_PAGES.write_json(key, {"prefix": prefix, "payload": payload}, LIST_S if batch else _MENU_TERMINAL_S)
        return payload


def _paged_rows(
    path: str,
    params: dict[str, Any] | None = None,
    *,
    page_size: int = 20,
    max_pages: int = 10,
    opener: Callable | None = None,
) -> list[dict[str, Any]]:
    """Read every page of a restaurant list until iFoodie stops returning new ids."""
    rows = _PagedRows()
    seen: set[str] = set()
    offset = 0
    size = max(1, int(page_size))
    prefix: str | None = "start"
    for _ in range(max(1, int(max_pages))):
        try:
            payload = _menu_page(path, {**(params or {}), "limit": size, "offset": offset},
                                 prefix=prefix, seen=seen, opener=opener)
        except (OSError, RuntimeError, ValueError) as error:
            if not rows or refusal(error)[0]:
                raise
            rows.partial = True
            return rows
        batch = payload.get("response")
        if not isinstance(batch, list):
            rows.partial = True
            return rows
        if prefix is not None and _confirmed_menu_page(path, payload, size, seen):
            prefix = hashlib.sha256((prefix + json.dumps(payload, sort_keys=True)).encode()).hexdigest()
        else:
            prefix = None
        added = 0
        for row in batch:
            if not isinstance(row, dict):
                rows.partial = True
                continue
            key = str(row.get("id") or "")
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            rows.append(row)
            added += 1
        if not batch:
            rows.partial = rows.partial or prefix is None
            return rows
        if added == 0:
            rows.partial = True
            return rows
        offset += len(batch)
    rows.partial = True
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
