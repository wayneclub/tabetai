"""Read public CoverManager widget availability over pure HTTP.

CoverManager's booking widget calls:
``POST https://www.covermanager.com/reservation/update_hours/0``
with form fields ``language``, ``restaurant``, ``people``, ``dia`` (``DD-MM-YYYY``),
returning JSON (with ``Content-Type: text/html``) whose ``hour_box`` HTML lists
bookable ``<option value="HH:MM">`` slots.

Never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime
from typing import Any
from urllib.parse import urlencode, urlsplit

from tabetai.providers.transport.reading import Opener, reader, send

WEB_BASE = "https://www.covermanager.com"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 4 * 1024 * 1024
_HOSTS = frozenset({"covermanager.com", "www.covermanager.com"})
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,120}$")
_PATH_RE = re.compile(
    r"^/(?:[a-z]{2}/)?(?:reserve/module_restaurant|reservation/module_restaurant|reserve)/([A-Za-z0-9][A-Za-z0-9_-]{1,120})(?:/|$)",
    re.I,
)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_LANG_MAP = {
    "es": "spanish",
    "fr": "french",
    "it": "italian",
    "de": "german",
    "pt": "portuguese",
    "en": "english",
}

_DEFAULT_OPENER = reader("covermanager", _MAX_BODY, compressed=True)


def restaurant_slug(value: str | None) -> str | None:
    """Extract a CoverManager restaurant slug from a URL or bare slug."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if _SLUG_RE.match(text):
        return text
    parts = urlsplit(text)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username is not None or host not in _HOSTS:
        return None
    match = _PATH_RE.match(parts.path or "")
    return match.group(1) if match else None


def restaurant_url(slug: str, locale: str | None = None) -> str:
    """Build the canonical HTTPS CoverManager booking URL."""
    raw = str(slug).strip()
    if not _SLUG_RE.match(raw):
        raise ValueError(f"Invalid CoverManager restaurant slug: {slug!r}")
    lang = _lang_name(locale)
    if lang and lang != "english":
        return f"{WEB_BASE}/reservation/module_restaurant/{raw}/{lang}"
    return f"{WEB_BASE}/reservation/module_restaurant/{raw}/english"


def _lang_name(locale: str | None) -> str:
    raw = (locale or "en").strip().lower().split("-", 1)[0].split("_", 1)[0]
    return _LANG_MAP.get(raw, "english")


def _to_dmy(date_iso: str) -> str:
    text = str(date_iso or "").strip()
    if not _DATE_RE.match(text):
        raise ValueError(f"Invalid date (expected YYYY-MM-DD): {date_iso!r}")
    return datetime.strptime(text, "%Y-%m-%d").strftime("%d-%m-%Y")


def party_limits(slug: str, *, opener: Opener | None = None) -> tuple[int | None, int | None]:
    """The smallest and largest party that the booking page takes. The list of hours ignores both."""
    req = urllib.request.Request(restaurant_url(slug), headers={"User-Agent": _USER_AGENT, "Accept": "text/html"})
    page = send(req, 15.0, opener or _DEFAULT_OPENER, "CoverManager", _MAX_BODY).decode("utf-8", errors="replace")
    found = (re.search(rf'\bvar {name}_people = "(\d+)"', page) for name in ("min", "max"))
    least, most = (int(m[1]) if m else None for m in found)
    return least, most


def update_hours(
    slug: str,
    date: str,
    people: int,
    *,
    locale: str | None = None,
    opener: Opener | None = None,
) -> dict[str, Any]:
    """Fetch bookable hours from ``POST /reservation/update_hours/0``."""
    raw_slug = restaurant_slug(str(slug))
    if not raw_slug:
        raise ValueError(f"Invalid CoverManager restaurant slug: {slug!r}")
    dia = _to_dmy(date)
    pax = int(people)
    if pax < 1:
        raise ValueError(f"Invalid party size: {people!r}")
    lang = _lang_name(locale)
    body = urlencode({
        "language": lang,
        "restaurant": raw_slug,
        "people": str(pax),
        "hour": "",
        "dia": dia,
        "time_fix": "",
        "skip_blocked_tables": "false",
        "marketplace": "false",
    }).encode("utf-8")
    url = f"{WEB_BASE}/reservation/update_hours/0"
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "User-Agent": _USER_AGENT,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Origin": WEB_BASE,
            "Referer": restaurant_url(raw_slug, locale),
        },
        method="POST",
    )
    raw = send(req, 15.0, opener or _DEFAULT_OPENER, "CoverManager", _MAX_BODY)
    data = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        raise ValueError("Unexpected CoverManager JSON payload")
    return data
