"""Read-only Taiwan inline.app reservation URL helpers and HTTP client.

Note: ``inline.app`` is protected by Cloudflare and PerimeterX on some routes
(``px-captcha`` HTTP 403). This module never bypasses bot protection and never
submits, modifies, or cancels reservations. Handoff URLs always work offline.
"""

from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime, timezone
from html import unescape
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlencode, urlsplit

from tabetai.providers.transport import paced
from tabetai.providers.transport.errors import status_error

WEB_BASE = "https://inline.app"
API_BASE = "https://inline.app/api"
DINING_WEB_BASE = "https://dining.inline.app"
DINING_API_BASE = "https://diner-network-api.inline.app"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_INLINE_HOSTS = frozenset({"inline.app", "www.inline.app"})
_PHOTO_HOSTS = frozenset({"inline.imgix.net"})
_ID_RE = re.compile(r"^[A-Za-z0-9:_-]{4,120}$")
_PLACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,120}$")
_META_RE = re.compile(
    r'<meta[^>]+(?:property|name)=["\'](og:title|og:description|og:image|description)["\'][^>]+content=["\']([^"\']*)["\']',
    re.IGNORECASE,
)


def parse_booking_url(value: str | None) -> tuple[str, str] | None:
    """Extract ``(company_id, branch_id)`` from an ``inline.app/booking/...`` URL."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme not in ("https", "http") or parts.hostname not in _INLINE_HOSTS or parts.username is not None:
        return None
    segments = [unquote(seg) for seg in parts.path.split("/") if seg]
    if len(segments) < 3 or segments[0] != "booking":
        return None
    company_id, branch_id = segments[1], segments[2]
    if not _ID_RE.fullmatch(company_id) or not _ID_RE.fullmatch(branch_id):
        return None
    return company_id, branch_id


def photo_url(value: Any) -> str | None:
    """Keep a public inline image URL. Other hosts are dropped."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme != "https" or parts.hostname not in _PHOTO_HOSTS or parts.username is not None:
        return None
    return text


def canonical_url(company_id: str, branch_id: str, *, language: str | None = None) -> str | None:
    """Build a canonical HTTPS ``inline.app`` booking handoff URL."""
    if not _ID_RE.fullmatch(company_id or "") or not _ID_RE.fullmatch(branch_id or ""):
        return None
    url = f"{WEB_BASE}/booking/{quote(company_id, safe='-_')}/{quote(branch_id, safe='-_')}"
    if language:
        return f"{url}?{urlencode({'language': language})}"
    return url


def _default_open(request: urllib.request.Request, timeout: float) -> bytes:
    with paced.urlopen(request, timeout, "inline") as response:
        return response.read(_MAX_BODY + 1)


def _fetch(
    url: str,
    *,
    accept: str,
    referer: str = f"{WEB_BASE}/",
    origin: str | None = None,
    method: str = "GET",
    body: bytes | None = None,
    content_type: str | None = None,
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> bytes:
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": accept,
        "Referer": referer,
    }
    if origin:
        headers["Origin"] = origin
    if content_type:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    fetch = opener or _default_open
    try:
        raw = fetch(request, timeout)
    except HTTPError as error:
        retry_after = error.headers.get("Retry-After") if error.headers else None
        raise status_error(url, error.code, f"inline.app HTTP {error.code}", retry_after) from error
    if len(raw) > _MAX_BODY:
        raise ValueError(f"inline.app response exceeded {_MAX_BODY} bytes")
    return raw


def api_language(locale: str | None) -> str:
    """Normalize a Tabetai locale to ``diner-network-api`` language tags."""
    low = (locale or "").lower()
    return "en-us" if low.startswith("en") else "zh-tw"


def _csv(value: str | list[str] | tuple[str, ...] | None) -> str | None:
    if not value:
        return None
    if isinstance(value, (list, tuple)):
        parts = [str(v).strip() for v in value if str(v).strip()]
        return ",".join(parts) if parts else None
    text = str(value).strip()
    return text or None


def discover_filter_options(
    *,
    language: str = "zh-tw",
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> dict[str, Any]:
    """Fetch valid filter option values from ``dining.inline.app``."""
    qs = urlencode({"language": api_language(language)})
    raw = _fetch(
        f"{DINING_API_BASE}/diner-network/discover-filter-options?{qs}",
        accept="application/json",
        referer=f"{DINING_WEB_BASE}/",
        origin=DINING_WEB_BASE,
        timeout=timeout,
        opener=opener,
    )
    data = json.loads(raw.decode("utf-8"))
    fo = data.get("filterOptions") if isinstance(data, dict) else None
    return fo if isinstance(fo, dict) else {}


def search(
    query: str,
    *,
    language: str = "zh-tw",
    page: int = 1,
    limit: int = 20,
    cities: str | list[str] | tuple[str, ...] | None = None,
    districts: str | list[str] | tuple[str, ...] | None = None,
    cuisine_types: str | list[str] | tuple[str, ...] | None = None,
    dining_types: str | list[str] | tuple[str, ...] | None = None,
    business_types: str | list[str] | tuple[str, ...] | None = None,
    dining_purposes: str | list[str] | tuple[str, ...] | None = None,
    price_range: str | None = None,
    currency: str | None = None,
    atmospheres: str | list[str] | tuple[str, ...] | None = None,
    awards: str | list[str] | tuple[str, ...] | None = None,
    others: str | list[str] | tuple[str, ...] | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    dining_start_time: str | None = None,
    dining_end_time: str | None = None,
    flexible_group_size: int | str | None = None,
    lat: float | None = None,
    lng: float | None = None,
    sort_by: str | None = None,
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> dict[str, Any]:
    """Search restaurants via the public ``dining.inline.app`` API (pure HTTP)."""
    params: dict[str, Any] = {
        "language": api_language(language),
        "page": max(1, int(page)),
        "limit": max(1, min(50, int(limit))),
    }
    text = (query or "").strip()
    if text:
        params["query"] = text
    for key, val in (
        ("cities", _csv(cities)),
        ("districts", _csv(districts)),
        ("cuisineTypes", _csv(cuisine_types)),
        ("diningTypes", _csv(dining_types)),
        ("businessTypes", _csv(business_types)),
        ("diningPurposes", _csv(dining_purposes)),
        ("atmospheres", _csv(atmospheres)),
        ("awards", _csv(awards)),
        ("others", _csv(others)),
        ("priceRange", price_range),
        ("currency", currency),
        ("startTime", start_time),
        ("endTime", end_time),
        ("diningStartTime", dining_start_time),
        ("diningEndTime", dining_end_time),
        ("flexibleGroupSize", str(int(flexible_group_size)) if flexible_group_size is not None else None),
    ):
        if val:
            params[key] = val
    if lat is not None and lng is not None:
        params["lat"] = str(lat)
        params["lng"] = str(lng)
    if sort_by in ("distance", "random"):
        params["sortBy"] = sort_by
    url = f"{DINING_API_BASE}/diner-network/search?{urlencode(params)}"
    raw = _fetch(
        url,
        accept="application/json",
        referer=f"{DINING_WEB_BASE}/",
        origin=DINING_WEB_BASE,
        timeout=timeout,
        opener=opener,
    )
    data = json.loads(raw.decode("utf-8"))
    return data if isinstance(data, dict) else {"result": [], "hasMore": False, "total": 0}


def search_suggestions(
    query: str,
    *,
    limit: int = 5,
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> list[dict[str, Any]]:
    """Fetch autocomplete restaurant suggestions from ``dining.inline.app``."""
    text = (query or "").strip()
    if not text:
        return []
    qs = urlencode({"query": text, "limit": max(1, min(20, int(limit)))})
    raw = _fetch(
        f"{DINING_API_BASE}/diner-network/search-suggestions?{qs}",
        accept="application/json",
        referer=f"{DINING_WEB_BASE}/",
        origin=DINING_WEB_BASE,
        timeout=timeout,
        opener=opener,
    )
    data = json.loads(raw.decode("utf-8"))
    result = data.get("result") if isinstance(data, dict) else None
    return [item for item in result if isinstance(item, dict)] if isinstance(result, list) else []


def restaurant_card_preview(
    place_id: str,
    *,
    language: str = "zh-tw",
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> dict[str, Any]:
    """Fetch rich venue preview (including ``companyId`` and ``reviews``) by Google ``placeId``."""
    pid = (place_id or "").strip()
    if not _PLACE_ID_RE.fullmatch(pid):
        raise ValueError(f"Invalid inline Google placeId: {place_id!r}")
    qs = urlencode({"language": api_language(language)})
    raw = _fetch(
        f"{DINING_API_BASE}/diner-network/restaurant-card-preview/{quote(pid, safe='-_')}?{qs}",
        accept="application/json",
        referer=f"{DINING_WEB_BASE}/",
        origin=DINING_WEB_BASE,
        timeout=timeout,
        opener=opener,
    )
    data = json.loads(raw.decode("utf-8"))
    return data if isinstance(data, dict) else {}


def bookable_timeslots(
    branch_id: str,
    date: str,
    *,
    people: int = 2,
    end_date: str | None = None,
    tz_offset: str = "+08:00",
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> dict[str, Any]:
    """Fetch real-time bookable slots from ``dining.inline.app`` (pure HTTP, no login or PerimeterX)."""
    bid = (branch_id or "").strip()
    if not _ID_RE.fullmatch(bid):
        raise ValueError(f"Invalid inline branchId: {branch_id!r}")
    payload = json.dumps(
        {
            "branchId": bid,
            "startTime": f"{date}T00:00:00{tz_offset}",
            "endTime": f"{end_date or date}T23:59:59{tz_offset}",
            "flexibleGroupSize": [max(1, int(people))],
        }
    ).encode("utf-8")
    raw = _fetch(
        f"{DINING_API_BASE}/diner-network/discover/bookable-timeslots",
        accept="application/json",
        referer=f"{DINING_WEB_BASE}/",
        origin=DINING_WEB_BASE,
        method="POST",
        body=payload,
        content_type="application/json",
        timeout=timeout,
        opener=opener,
    )
    data = json.loads(raw.decode("utf-8"))
    return data if isinstance(data, dict) else {}


def parse_bookable_timeslots(
    data: dict[str, Any] | None,
    *,
    date: str | None = None,
    people: int | None = None,
) -> list[dict[str, Any]]:
    """Normalize ``bookable-timeslots`` JSON into a flat list of slot dicts."""
    if not isinstance(data, dict):
        return []
    slots: list[dict[str, Any]] = []
    for day_info in data.get("result") or []:
        if not isinstance(day_info, dict) or day_info.get("status") != "open":
            continue
        day = day_info.get("date")
        if date and day != date:
            continue
        times = day_info.get("times")
        if not isinstance(times, dict):
            continue
        for time_str in sorted(times.keys()):
            sizes = times.get(time_str)
            if not isinstance(sizes, list) or not sizes:
                continue
            if people is not None and int(people) not in sizes:
                continue
            slots.append(
                {
                    "date": day,
                    "time": time_str,
                    "status": "open",
                    "party_sizes": [int(s) for s in sizes if isinstance(s, int)],
                }
            )
    return slots


def _require_ids(company_id: str, branch_id: str) -> tuple[str, str]:
    company = (company_id or "").strip()
    branch = (branch_id or "").strip()
    if not _ID_RE.fullmatch(company) or not _ID_RE.fullmatch(branch):
        raise ValueError("Invalid inline.app company_id or branch_id")
    return company, branch


def branch_profile(
    company_id: str,
    branch_id: str,
    *,
    language: str = "zh-tw",
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> dict[str, Any]:
    """Fetch the signed-out booking-page branch JSON."""
    company, branch = _require_ids(company_id, branch_id)
    qs = urlencode({"language": api_language(language)})
    raw = _fetch(
        f"{WEB_BASE}/booking/api/branch/{quote(company, safe='-_:')}/{quote(branch, safe='-_:')}?{qs}",
        accept="application/json",
        referer=f"{WEB_BASE}/booking/",
        timeout=timeout,
        opener=opener,
    )
    data = json.loads(raw.decode("utf-8"))
    return data if isinstance(data, dict) else {}


def branch_menus(
    company_id: str,
    branch_id: str,
    *,
    when: str | None = None,
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> list[dict[str, Any]]:
    """Fetch the menu photos inline shows for a branch at one instant.

    ``GET /api/menus`` needs ``time``. Without it the same path answers 500.
    """
    company, branch = _require_ids(company_id, branch_id)
    stamp = (when or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")).strip()
    qs = urlencode({"companyId": company, "time": stamp, "branchId": branch})
    raw = _fetch(
        f"{API_BASE}/menus?{qs}",
        accept="application/json",
        referer=f"{WEB_BASE}/booking/",
        timeout=timeout,
        opener=opener,
    )
    data = json.loads(raw.decode("utf-8"))
    rows = data.get("result") if isinstance(data, dict) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def booking_capacities(
    company_id: str,
    branch_id: str,
    *,
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> dict[str, Any]:
    """Fetch read-only capacities JSON from ``GET /api/booking-capacitiesV3``."""
    qs = urlencode({"companyId": company_id, "branchId": branch_id})
    raw = _fetch(f"{API_BASE}/booking-capacitiesV3?{qs}", accept="application/json", timeout=timeout, opener=opener)
    data = json.loads(raw.decode("utf-8"))
    return data if isinstance(data, dict) else {}


def parse_capacities(data: dict[str, Any] | None, *, date: str | None = None) -> list[dict[str, Any]]:
    """Normalize ``booking-capacitiesV3`` JSON into a flat list of slot dicts."""
    if not isinstance(data, dict):
        return []
    calendar = data.get("default")
    if not isinstance(calendar, dict):
        return []
    dates = [date] if date else sorted(calendar.keys())
    slots: list[dict[str, Any]] = []
    for day in dates:
        day_info = calendar.get(day)
        if not isinstance(day_info, dict) or day_info.get("status") == "closed":
            continue
        for period in day_info.get("periods") or []:
            if not isinstance(period, dict):
                continue
            period_name = period.get("name")
            for slot in period.get("slots") or []:
                if not isinstance(slot, dict):
                    continue
                if slot.get("status") == "open" or slot.get("capacityStatus") == "available":
                    slots.append(
                        {
                            "date": day,
                            "time": slot.get("time"),
                            "period": period_name,
                            "status": slot.get("status") or slot.get("capacityStatus"),
                        }
                    )
    return slots


def parse_booking_html(html: str) -> dict[str, str | None]:
    """Extract OpenGraph metadata from an ``inline.app`` booking page HTML."""
    meta: dict[str, str | None] = {"name": None, "description": None, "photo_url": None}
    if not isinstance(html, str) or not html:
        return meta
    for key, val in _META_RE.findall(html):
        k = key.lower()
        text = unescape(val).strip()
        if not text:
            continue
        if k == "og:title" and not meta["name"]:
            meta["name"] = text.split("|", 1)[0].strip() or text
        elif k in ("og:description", "description") and not meta["description"]:
            meta["description"] = text
        elif k == "og:image" and not meta["photo_url"]:
            meta["photo_url"] = text
    return meta


def page_metadata(
    company_id: str,
    branch_id: str,
    *,
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> dict[str, str | None]:
    """Fetch and parse OpenGraph metadata from a public ``inline.app`` booking page."""
    url = canonical_url(company_id, branch_id)
    if not url:
        raise ValueError("Invalid inline.app company_id or branch_id")
    html = _fetch(url, accept="text/html", timeout=timeout, opener=opener).decode("utf-8", "replace")
    return parse_booking_html(html)
