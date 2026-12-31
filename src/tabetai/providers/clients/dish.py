"""Read public DISH Reservation widget availability over pure HTTP.

DISH's booking widget calls:
``GET https://reservation.dish.co/rest/v1/hydra/establishment/<id>/slots?capacity=<n>&date=<YYYY-MM-DD>``
returning JSON with ``status`` and ``slots`` (each with ISO ``startDate`` and
``endDate``).

Never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any
from urllib.parse import urlencode, urlsplit

from tabetai.providers.transport.reading import Opener, reader, reject_html, send

WEB_BASE = "https://reservation.dish.co"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 4 * 1024 * 1024
_HOSTS = frozenset({"reservation.dish.co", "reserve.dish.co"})
_ID_RE = re.compile(r"^(?:\d{1,12}|hydra-[A-Za-z0-9-]+)$", re.I)
_PATH_ID_RE = re.compile(r"^/(?:shortlink|widget|landingPage)/(\d{1,12}|hydra-[A-Za-z0-9-]+)(?:/|$)", re.I)
_SHORT_PATH_RE = re.compile(r"^/(\d{1,12})(?:/|$)")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_DEFAULT_OPENER = reader("dish", _MAX_BODY, compressed=True)


def establishment_id(value: str | None) -> str | None:
    """Extract a DISH establishment code or hydra id from a URL or bare id."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if _ID_RE.match(text):
        return text
    parts = urlsplit(text)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username is not None or host not in _HOSTS:
        return None
    match = _PATH_ID_RE.match(parts.path or "")
    if match:
        return match.group(1)
    if host == "reserve.dish.co":
        short_match = _SHORT_PATH_RE.match(parts.path or "")
        if short_match:
            return short_match.group(1)
    return None


def restaurant_url(est_id: str) -> str:
    """Build the canonical HTTPS DISH booking URL."""
    raw = str(est_id).strip()
    if not _ID_RE.match(raw):
        raise ValueError(f"Invalid DISH establishment id: {est_id!r}")
    if raw.isdigit():
        return f"{WEB_BASE}/shortlink/{raw}"
    return f"{WEB_BASE}/widget/{raw}"


def establishment_code(est_id: str, *, opener: Opener | None = None) -> str:
    """The number that the seat list wants. A ``hydra-…`` id only opens the widget page, which states it."""
    if est_id.isdigit():
        return est_id
    url = restaurant_url(est_id)
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT, "Accept": "text/html"})
    page = send(req, 15.0, opener or _DEFAULT_OPENER, "DISH", _MAX_BODY).decode("utf-8", errors="replace")
    code = re.search(r'establishmentCode\s*=\s*"(\d{1,12})"', page)
    if not code:
        raise ValueError("The DISH widget page states no establishment code.")
    return code[1]


def get_slots(
    est_id: str,
    date: str,
    people: int,
    *,
    opener: Opener | None = None,
) -> dict[str, Any]:
    """Fetch bookable slots from ``GET /rest/v1/hydra/establishment/<id>/slots``."""
    raw_id = establishment_id(str(est_id))
    if not raw_id:
        raise ValueError(f"Invalid DISH establishment id: {est_id!r}")
    date_str = str(date or "").strip()
    if not _DATE_RE.match(date_str):
        raise ValueError(f"Invalid date (expected YYYY-MM-DD): {date!r}")
    capacity = int(people)
    if capacity < 1:
        raise ValueError(f"Invalid party size: {people!r}")
    query = urlencode({"capacity": capacity, "date": date_str})
    code = establishment_code(raw_id, opener=opener)
    url = f"{WEB_BASE}/rest/v1/hydra/establishment/{code}/slots?{query}"
    referer = restaurant_url(raw_id)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "application/json",
            "Referer": referer,
        },
        method="GET",
    )
    raw = send(req, 15.0, opener or _DEFAULT_OPENER, "DISH", _MAX_BODY)
    reject_html(raw[:512], url, "DISH", provider="dish", record_refusal=True)
    data = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        raise ValueError("Unexpected DISH JSON payload")
    return data
