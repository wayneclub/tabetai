"""Read public Zenchef widget availability over pure HTTP.

Zenchef's public booking widget calls ``https://bookings-middleware.zenchef.com``:
- ``GET /getAvailabilities?restaurantId=<rid>&date_begin=<YYYY-MM-DD>&date_end=<YYYY-MM-DD>``:
  per-day shifts with granular ``shift_slots``, ``possible_guests``,
  ``waitlist_possible_guests``, ``closed``, and ``marked_as_full``.
- ``GET /getAvailabilitiesSummary?restaurantId=<rid>&date_begin=<YYYY-MM-DD>&date_end=<YYYY-MM-DD>``:
  per-day open state and shift-level summary (``possible_guests``,
  ``is_offer_required``, ``offers``).

Never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from tabetai.providers.transport.reading import Opener, reader, reject_html, send

WEB_BASE = "https://bookings.zenchef.com"
API_BASE = "https://bookings-middleware.zenchef.com"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 4 * 1024 * 1024
_HOSTS = frozenset({"bookings.zenchef.com", "www.zenchef.com", "zenchef.com"})
_RID_RE = re.compile(r"^\d{1,12}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_DEFAULT_OPENER = reader("zenchef", _MAX_BODY, compressed=True)


def restaurant_id(value: str | None) -> str | None:
    """Extract a numeric Zenchef ``restaurantId`` / ``rid`` from a URL or bare id."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if _RID_RE.match(text):
        return text
    parts = urlsplit(text)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username is not None:
        return None
    if host not in _HOSTS and not host.endswith(".zenchef.com"):
        return None
    qs = parse_qs(parts.query)
    for key in ("rid", "restaurantId", "restaurant_id"):
        candidate = (qs.get(key) or [None])[0]
        if isinstance(candidate, str) and _RID_RE.match(candidate.strip()):
            return candidate.strip()
    return None


def restaurant_url(
    rid: str | int,
    *,
    day: str | None = None,
    pax: int | None = None,
    lang: str | None = None,
) -> str:
    """Build the canonical HTTPS Zenchef booking URL."""
    raw = str(rid).strip()
    if not _RID_RE.match(raw):
        raise ValueError(f"Invalid Zenchef restaurant id: {rid!r}")
    params: dict[str, Any] = {"rid": raw}
    if day and _DATE_RE.match(day):
        params["day"] = day
    if pax is not None and int(pax) > 0:
        params["pax"] = int(pax)
    if lang:
        params["lang"] = str(lang).strip().lower()[:5]
    return f"{WEB_BASE}/results?{urlencode(params)}"


def _validate_date(value: str) -> str:
    text = str(value or "").strip()
    if not _DATE_RE.match(text):
        raise ValueError(f"Invalid date (expected YYYY-MM-DD): {value!r}")
    return text


def _get_json(path: str, params: dict[str, Any], *, opener: Opener | None = None) -> Any:
    url = f"{API_BASE}/{path.lstrip('/')}?{urlencode(params)}"
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": "application/json",
        "Origin": WEB_BASE,
        "Referer": f"{WEB_BASE}/",
    }
    req = urllib.request.Request(url, headers=headers, method="GET")
    raw = send(req, 15.0, opener or _DEFAULT_OPENER, "Zenchef", _MAX_BODY)
    reject_html(raw[:512], url, "Zenchef", provider="zenchef", record_refusal=True)
    data = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(data, (list, dict)):
        raise ValueError("Unexpected Zenchef JSON payload")
    return data


def get_availabilities(
    rid: str | int,
    date_begin: str,
    date_end: str | None = None,
    *,
    opener: Opener | None = None,
) -> list[dict[str, Any]]:
    """Fetch per-day shift slots from ``GET /getAvailabilities``."""
    raw_id = restaurant_id(str(rid))
    if not raw_id:
        raise ValueError(f"Invalid Zenchef restaurant id: {rid!r}")
    start = _validate_date(date_begin)
    end = _validate_date(date_end or start)
    data = _get_json(
        "getAvailabilities",
        {"restaurantId": raw_id, "date_begin": start, "date_end": end},
        opener=opener,
    )
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    return []


def get_availabilities_summary(
    rid: str | int,
    date_begin: str,
    date_end: str | None = None,
    *,
    opener: Opener | None = None,
) -> list[dict[str, Any]]:
    """Fetch per-day shift summaries from ``GET /getAvailabilitiesSummary``."""
    raw_id = restaurant_id(str(rid))
    if not raw_id:
        raise ValueError(f"Invalid Zenchef restaurant id: {rid!r}")
    start = _validate_date(date_begin)
    end = _validate_date(date_end or start)
    data = _get_json(
        "getAvailabilitiesSummary",
        {"restaurantId": raw_id, "date_begin": start, "date_end": end},
        opener=opener,
    )
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    return []
