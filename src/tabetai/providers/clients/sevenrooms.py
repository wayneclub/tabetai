"""Read public SevenRooms venue metadata and live availability over pure HTTP.

SevenRooms is a B2B direct-booking widget platform (no consumer search directory,
no ratings, and no user reviews). Its public signed-out widget endpoints under
``https://www.sevenrooms.com/api-yoa`` expose:
- ``GET /dining/widget_info?venue_url_key=<slug>``: venue profile, address,
  coordinates, Google Maps place id, phone, timezone, currency, supported
  languages, header/logo images, and default tax/service/gratuity settings.
- ``GET /dining/venue_info?venue_url_key=<slug>``: venue policy text, upgrades
  inventory, and header image photo dict.
- ``GET /availability/dates?venue=<slug>&party_size=<n>&start_date=<YYYY-MM-DD>``:
  valid bookable dates.
- ``GET /availability/ng/widget/range?...``: live shifts, timeslots, pricing,
  cancellation policies, credit-card rules, slot photos, and descriptions.
- ``GET /availability/widget/experiences/range?...``: bookable experiences.

Never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urljoin, urlsplit

from tabetai.providers.transport.reading import PAGE_S, Opener, reader, reject_html, send

WEB_BASE = "https://www.sevenrooms.com"
API_BASE = f"{WEB_BASE}/api-yoa"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_HOSTS = frozenset({"sevenrooms.com", "www.sevenrooms.com"})
_PHOTO_HOSTS = frozenset({"sevenrooms.com", "www.sevenrooms.com", "cdn.sevenrooms.com"})
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,120}$")
_RESERVATIONS_PATH_RE = re.compile(r"^/reservations/([A-Za-z0-9][A-Za-z0-9_-]{1,120})(?:/|$)")
_EXPLORE_PATH_RE = re.compile(r"^/explore/([A-Za-z0-9][A-Za-z0-9_-]{1,120})(?:/|$)")
_TIME_12H_RE = re.compile(r"^(\d{1,2}):(\d{2})\s*(AM|PM)$", re.I)
_TIME_24H_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::\d{2})?$")
_ISO_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[ T](\d{2}:\d{2})(?::\d{2})?")

_LANG_MAP = {
    "tw": "zh_HK",
    "zh-tw": "zh_HK",
    "zh-hant": "zh_HK",
    "zh-hk": "zh_HK",
    "hk": "zh_HK",
    "cn": "zh_CN",
    "zh-cn": "zh_CN",
    "zh-hans": "zh_CN",
    "zh": "zh_HK",
    "en": "en",
    "en-us": "en",
    "en-gb": "en",
    "ja": "ja",
    "jp": "ja",
    "ko": "ko",
    "kr": "ko",
    "fr": "fr",
    "es": "es",
    "it": "it",
    "de": "de",
    "nl": "nl",
    "nb": "nb",
    "no": "nb",
    "pt": "pt",
    "tr": "tr",
    "th": "th",
    "ar": "ar",
}

_DEFAULT_OPENER = reader(
    "sevenrooms",
    _MAX_BODY,
    compressed=True,
    keep={
        "/api-yoa/dining/widget_info": PAGE_S,
        "/api-yoa/dining/venue_info": PAGE_S,
    },
)


def lang_code(locale: str | None) -> str:
    """Normalize a Tabetai locale code to a SevenRooms ``selected_lang_code``."""
    raw = (locale or "en").strip().lower().replace("_", "-")
    if raw in _LANG_MAP:
        return _LANG_MAP[raw]
    prefix = raw.split("-", 1)[0]
    return _LANG_MAP.get(prefix, "en")


def url_key(value: str | None) -> str | None:
    """Extract a SevenRooms venue ``url_key`` from a URL or bare slug."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if _SLUG_RE.match(text):
        return text
    parts = urlsplit(text)
    if parts.scheme != "https" or parts.username is not None or (parts.hostname or "").lower() not in _HOSTS:
        return None
    for pattern in (_RESERVATIONS_PATH_RE, _EXPLORE_PATH_RE):
        match = pattern.match(parts.path or "")
        if match:
            return match.group(1)
    qs = parse_qs(parts.query)
    for key in ("venue", "venue_url_key"):
        candidate = (qs.get(key) or [None])[0]
        if isinstance(candidate, str) and _SLUG_RE.match(candidate.strip()):
            return candidate.strip()
    return None


def restaurant_url(slug: str) -> str:
    """Return the canonical HTTPS SevenRooms reservation URL."""
    return f"{WEB_BASE}/reservations/{quote(slug, safe='_-')}"


def explore_url(slug: str) -> str:
    """Return the SevenRooms explore search URL for a venue."""
    return f"{WEB_BASE}/explore/{quote(slug, safe='_-')}/reservations/create/search"


def photo_url(value: str | None) -> str | None:
    """Normalize a SevenRooms photo path or URL to an allowed HTTPS URL."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.startswith("/"):
        text = urljoin(WEB_BASE, text)
    elif text.startswith("//"):
        text = "https:" + text
    parts = urlsplit(text)
    if parts.scheme != "https" or parts.username is not None:
        return None
    if (parts.hostname or "").lower() not in _PHOTO_HOSTS:
        return None
    return text


def place_id_from_gmaps_link(value: str | None) -> str | None:
    """Extract a Google Maps ``place_id`` from ``gmaps_link_by_place_id``."""
    if not isinstance(value, str) or not value.strip():
        return None
    parts = urlsplit(value.strip())
    qs = parse_qs(parts.query)
    place_id = (qs.get("query_place_id") or [None])[0]
    if isinstance(place_id, str) and place_id.strip():
        return place_id.strip()
    q_val = (qs.get("q") or [None])[0]
    if isinstance(q_val, str) and q_val.startswith("place_id:"):
        pid = q_val.split("place_id:", 1)[1].strip()
        return pid or None
    return None


def parse_time_24(value: str | None) -> str | None:
    """Normalize ``'5:00 PM'``, ``'17:00'``, or ``'2026-12-31 17:00:00'`` to ``'HH:MM'``."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    iso = _ISO_DATETIME_RE.match(text)
    if iso:
        return iso.group(1)
    m12 = _TIME_12H_RE.match(text)
    if m12:
        hour = int(m12.group(1))
        minute = int(m12.group(2))
        ampm = m12.group(3).upper()
        if not (1 <= hour <= 12 and 0 <= minute <= 59):
            return None
        if ampm == "AM":
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
        return f"{hour:02d}:{minute:02d}"
    m24 = _TIME_24H_RE.match(text)
    if m24:
        hour = int(m24.group(1))
        minute = int(m24.group(2))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return f"{hour:02d}:{minute:02d}"
    return None


def _get_json(
    path: str,
    params: dict[str, Any],
    *,
    opener: Opener | None = None,
    timeout: float = 15.0,
) -> Any:
    url = f"{API_BASE}{path}?{urlencode(params)}"
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "application/json",
        },
    )
    raw = send(request, timeout, opener or _DEFAULT_OPENER, "SevenRooms", _MAX_BODY)
    reject_html(raw, url, "SevenRooms", provider="sevenrooms", record_refusal=True)
    payload = json.loads(raw.decode("utf-8"))
    if isinstance(payload, dict) and "data" in payload:
        return payload.get("data")
    return payload


def _get_dict(
    path: str,
    params: dict[str, Any],
    *,
    opener: Opener | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    data = _get_json(path, params, opener=opener, timeout=timeout)
    if not isinstance(data, dict):
        raise ValueError("SevenRooms returned an unexpected JSON shape")
    return data


def widget_info(slug: str, *, opener: Opener | None = None) -> dict[str, Any]:
    """Fetch public venue settings and metadata for a SevenRooms ``url_key``."""
    return _get_dict("/dining/widget_info", {"venue_url_key": slug}, opener=opener)


def venue_info(slug: str, *, opener: Opener | None = None) -> dict[str, Any]:
    """Fetch public venue policy, upgrades, and header photo dict."""
    return _get_dict("/dining/venue_info", {"venue_url_key": slug}, opener=opener)


def valid_dates(
    slug: str,
    *,
    party_size: int = 2,
    start_date: str | None = None,
    opener: Opener | None = None,
) -> list[str]:
    """Return valid bookable dates (YYYY-MM-DD) for ``slug``."""
    params: dict[str, Any] = {
        "venue": slug,
        "party_size": max(1, int(party_size or 2)),
    }
    if start_date:
        params["start_date"] = start_date
    data = _get_dict("/availability/dates", params, opener=opener)
    dates = data.get("valid_dates")
    return [d for d in dates if isinstance(d, str) and d.strip()] if isinstance(dates, list) else []


_VALID_NUM_DAYS = frozenset({1, 3})


def availability_range(
    slug: str,
    *,
    start_date: str,
    party_size: int = 2,
    time_slot: str = "19:00",
    num_days: int = 1,
    halo_size_interval: int = 64,
    selected_lang_code: str = "en",
    opener: Opener | None = None,
) -> dict[str, Any]:
    """Fetch live availability shifts and timeslots for ``slug``.

    SevenRooms' widget range endpoint accepts ``num_days`` of ``1`` or ``3`` only.
    """
    days = int(num_days or 1)
    if days not in _VALID_NUM_DAYS:
        raise ValueError(f"SevenRooms availability_range only supports num_days=1 or 3 (got {num_days!r})")
    params = {
        "venue": slug,
        "start_date": start_date,
        "num_days": days,
        "party_size": max(1, int(party_size or 2)),
        "time_slot": parse_time_24(time_slot) or "19:00",
        "channel": "SEVENROOMS_WIDGET",
        "halo_size_interval": max(1, int(halo_size_interval or 64)),
        "selected_lang_code": selected_lang_code,
    }
    return _get_dict("/availability/ng/widget/range", params, opener=opener)


def experiences_range(
    slug: str,
    *,
    start_date: str,
    party_size: int = 2,
    num_days: int = 1,
    selected_lang_code: str = "en",
    opener: Opener | None = None,
) -> list[dict[str, Any]]:
    """Fetch bookable experiences for ``slug`` over ``num_days`` starting at ``start_date``."""
    data = _get_json(
        "/availability/widget/experiences/range",
        {
            "venue": slug,
            "start_date": start_date,
            "num_days": max(1, int(num_days or 1)),
            "party_size": max(1, int(party_size or 2)),
            "channel": "SEVENROOMS_WIDGET",
            "selected_lang_code": selected_lang_code,
        },
        opener=opener,
    )
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        exps = data.get("experiences")
        if isinstance(exps, list):
            return [item for item in exps if isinstance(item, dict)]
    return []
