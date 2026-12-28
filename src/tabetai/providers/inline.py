"""Read-only Taiwan inline.app reservation URL helpers and HTTP client.

Note: ``inline.app`` is protected by Cloudflare and PerimeterX on some routes
(``px-captcha`` HTTP 403). This module never bypasses bot protection and never
submits, modifies, or cancels reservations. Handoff URLs always work offline.
"""

from __future__ import annotations

import json
import re
import urllib.request
from html import unescape
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlencode, urlsplit

from tabetai.providers.transport.errors import status_error

WEB_BASE = "https://inline.app"
API_BASE = "https://inline.app/api"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_INLINE_HOSTS = frozenset({"inline.app", "www.inline.app"})
_ID_RE = re.compile(r"^[A-Za-z0-9:_-]{4,120}$")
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


def canonical_url(company_id: str, branch_id: str, *, language: str | None = None) -> str | None:
    """Build a canonical HTTPS ``inline.app`` booking handoff URL."""
    if not _ID_RE.fullmatch(company_id or "") or not _ID_RE.fullmatch(branch_id or ""):
        return None
    url = f"{WEB_BASE}/booking/{quote(company_id, safe='-_')}/{quote(branch_id, safe='-_')}"
    if language:
        return f"{url}?{urlencode({'language': language})}"
    return url


def _default_open(request: urllib.request.Request, timeout: float) -> bytes:
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read(_MAX_BODY + 1)


def _fetch(
    url: str,
    *,
    accept: str,
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": accept,
            "Referer": f"{WEB_BASE}/",
        },
        method="GET",
    )
    fetch = opener or _default_open
    try:
        raw = fetch(request, timeout)
    except HTTPError as error:
        retry_after = error.headers.get("Retry-After") if error.headers else None
        raise status_error(url, error.code, f"inline.app HTTP {error.code}", retry_after) from error
    if len(raw) > _MAX_BODY:
        raise ValueError(f"inline.app response exceeded {_MAX_BODY} bytes")
    return raw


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
