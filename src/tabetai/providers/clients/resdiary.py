"""Read public ResDiary widget availability over pure HTTP.

ResDiary's standard booking widget calls:
``GET https://booking.resdiary.com/api/Restaurant/<microsite>/AvailabilitySearch``
with query parameters ``date=<YYYY-MM-DD>``, ``covers=<n>``,
``channelCode=ONLINE``, ``areaId=0``, and ``availabilityType=Reservation``.

Never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any
from urllib.parse import urlencode, urlsplit

from tabetai.providers.transport.reading import Opener, reader, reject_html, send

WEB_BASE = "https://booking.resdiary.com"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 4 * 1024 * 1024
_HOSTS = frozenset({"booking.resdiary.com", "www.resdiary.com", "resdiary.com"})
_MICROSITE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,120}$")
_PATH_RE = re.compile(
    r"^/(?:widget/Standard|TablePlus/Widget/Standard|restaurant)/([A-Za-z0-9][A-Za-z0-9_-]{1,120})(?:/|$)",
    re.I,
)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_DEFAULT_OPENER = reader("resdiary", _MAX_BODY, compressed=True)


def microsite_name(value: str | None) -> str | None:
    """Extract a ResDiary microsite name from a widget/restaurant URL or bare slug."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if _MICROSITE_RE.match(text):
        return text
    parts = urlsplit(text)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username is not None or host not in _HOSTS:
        return None
    match = _PATH_RE.match(parts.path or "")
    return match.group(1) if match else None


def restaurant_url(microsite: str) -> str:
    """Build the canonical HTTPS ResDiary booking widget URL."""
    raw = str(microsite).strip()
    if not _MICROSITE_RE.match(raw):
        raise ValueError(f"Invalid ResDiary microsite name: {microsite!r}")
    return f"{WEB_BASE}/widget/Standard/{raw}"


def availability_search(
    microsite: str,
    date: str,
    people: int,
    *,
    channel_code: str = "ONLINE",
    area_id: int = 0,
    availability_type: str = "Reservation",
    opener: Opener | None = None,
) -> dict[str, Any]:
    """Fetch bookable timeslots from ``GET /api/Restaurant/<microsite>/AvailabilitySearch``."""
    raw_name = microsite_name(str(microsite))
    if not raw_name:
        raise ValueError(f"Invalid ResDiary microsite name: {microsite!r}")
    date_str = str(date or "").strip()
    if not _DATE_RE.match(date_str):
        raise ValueError(f"Invalid date (expected YYYY-MM-DD): {date!r}")
    covers = int(people)
    if covers < 1:
        raise ValueError(f"Invalid party size: {people!r}")
    query = urlencode({
        "date": date_str,
        "covers": covers,
        "channelCode": channel_code,
        "areaId": area_id,
        "availabilityType": availability_type,
    })
    url = f"{WEB_BASE}/api/Restaurant/{raw_name}/AvailabilitySearch?{query}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "application/json",
            "Referer": restaurant_url(raw_name),
        },
        method="GET",
    )
    raw = send(req, 15.0, opener or _DEFAULT_OPENER, "ResDiary", _MAX_BODY)
    reject_html(raw[:512], url, "ResDiary", provider="resdiary", record_refusal=True)
    data = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        raise ValueError("Unexpected ResDiary JSON payload")
    return data
