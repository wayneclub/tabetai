"""Read-only Resy HTTP client and verified handoff URL helpers.

Resy's REST API (``https://api.resy.com``) requires a client key in the
``Authorization: ResyAPI api_key="..."`` header. Supply it at runtime via the
``RESY_API_KEY`` environment variable; never store keys in Git.

Per ``docs/integrations/v2-markets.md``, this module is strictly read-only and
never submits, changes, or cancels reservations or polls availability.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import threading
import urllib.request
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit

from tabetai.providers.transport import paced
from tabetai.providers.transport.errors import status_error

WEB_BASE = "https://resy.com"
API_BASE = "https://api.resy.com"
BLOG_API_BASE = "https://blog-live.offload-resy.com/wp-json/wp/v2"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_RESY_HOSTS = frozenset({"resy.com", "www.resy.com"})
_VENUE_PATH_RE = re.compile(r"^/cities/([a-z0-9-]+)/venues/([a-z0-9-]+)/?$", re.IGNORECASE)
_SHORT_PATH_RE = re.compile(r"^/cities/([a-z0-9-]+)/([a-z0-9-]+)/?$", re.IGNORECASE)  # links from Google Maps
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,120}$", re.IGNORECASE)
_APP_SCRIPT_RE = re.compile(r'src=["\']([^"\']*modules/app\.[^"\']+\.js[^"\']*)["\']')
_ANY_SCRIPT_RE = re.compile(r'src=["\']([^"\']*\.js[^"\']*)["\']')
_WEB_API_KEY_RE = re.compile(r'apiKey["\']?\s*[:=]\s*["\']([A-Za-z0-9]{20,45})["\']')
_KEY_LOCK = threading.Lock()
_CACHED_WEB_KEY: str | None = None


class ResyConfigError(RuntimeError):
    """Raised when no Resy API key is configured or discoverable from ``resy.com``."""


def discover_web_api_key(
    *,
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> str | None:
    """Fetch Resy's public anonymous web ``apiKey`` from ``resy.com`` at runtime.

    Avoids storing any key in Git while allowing unauthenticated read-only calls
    to ``api.resy.com`` without user credentials or a browser.
    """
    fetch = opener or _default_open
    headers = {"User-Agent": _USER_AGENT, "Accept": "text/html,*/*", "Referer": f"{WEB_BASE}/"}
    try:
        html = fetch(urllib.request.Request(f"{WEB_BASE}/", headers=headers), timeout).decode("utf-8", "replace")
    except Exception:
        return None
    candidates = _APP_SCRIPT_RE.findall(html)
    for src in _ANY_SCRIPT_RE.findall(html):
        if src not in candidates and (src.startswith("modules/") or src.startswith("/modules/")):
            candidates.append(src)
    for src in candidates:
        url = src if src.startswith("http") else f"{WEB_BASE}/{src.lstrip('./')}"
        try:
            parts = urlsplit(url)
            if parts.scheme != "https" or parts.hostname not in _RESY_HOSTS:
                continue
            js = fetch(
                urllib.request.Request(url, headers={"User-Agent": _USER_AGENT, "Referer": f"{WEB_BASE}/"}),
                timeout,
            ).decode("utf-8", "replace")
        except Exception:
            continue
        match = _WEB_API_KEY_RE.search(js)
        if match:
            return match.group(1)
    return None


def get_api_key(
    explicit: str | None = None,
    *,
    discover: bool = True,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> str:
    """Return the Resy API key from ``explicit``, ``RESY_API_KEY``, or runtime web discovery."""
    global _CACHED_WEB_KEY
    key = (explicit if explicit is not None else os.environ.get("RESY_API_KEY") or "").strip()
    if key:
        return key
    if discover:
        with _KEY_LOCK:
            if _CACHED_WEB_KEY:
                return _CACHED_WEB_KEY
            found = discover_web_api_key(opener=opener)
            if found:
                _CACHED_WEB_KEY = found
                return found
    raise ResyConfigError(
        "Could not resolve a Resy API key from RESY_API_KEY or resy.com public web config. "
        "Set RESY_API_KEY in the environment to call api.resy.com."
    )


def parse_venue_url(value: str | None) -> tuple[str, str] | None:
    """Extract ``(location_slug, venue_slug)`` from a Resy venue URL."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    parts = urlsplit(text)
    if parts.scheme not in ("https", "http") or parts.hostname not in _RESY_HOSTS or parts.username is not None:
        return None
    match = _VENUE_PATH_RE.match(parts.path) or _SHORT_PATH_RE.match(parts.path)
    if not match or match.group(2).lower() == "venues":
        return None
    return match.group(1).lower(), match.group(2).lower()


def canonical_url(
    location: str,
    url_slug: str,
    *,
    date: str | None = None,
    seats: int | None = None,
) -> str | None:
    """Build a canonical HTTPS Resy venue handoff URL."""
    loc = (location or "").strip().lower()
    slug = (url_slug or "").strip().lower()
    if not _SLUG_RE.fullmatch(loc) or not _SLUG_RE.fullmatch(slug):
        return None
    url = f"{WEB_BASE}/cities/{quote(loc)}/venues/{quote(slug)}"
    query: dict[str, Any] = {}
    if date:
        query["date"] = date
    if seats is not None:
        query["seats"] = int(seats)
    return f"{url}?{urlencode(query)}" if query else url


def _default_open(request: urllib.request.Request, timeout: float) -> bytes:
    request.add_header("Accept-Encoding", "gzip")
    with paced.urlopen(request, timeout, "resy") as response:
        body = response
        if response.headers.get("Content-Encoding", "").lower() == "gzip":
            body = gzip.GzipFile(fileobj=response)
        # Only the public configuration bundle needs a prefix. JSON and
        # ordinary pages must always be read completely, within the size cap.
        if request.host in _RESY_HOSTS and urlsplit(request.full_url).path.endswith(".js"):
            return _configuration_prefix(body)
        return body.read(_MAX_BODY + 1)


def _configuration_prefix(body):
    chunks = bytearray()
    while len(chunks) < _MAX_BODY:
        start = max(0, len(chunks) - 256)
        part = body.read(min(65536, _MAX_BODY - len(chunks)))
        if not part:
            break
        chunks.extend(part)
        if _WEB_API_KEY_RE.search(chunks[start:].decode("utf-8", "replace")):
            break
    return bytes(chunks)


_ACCEPT_LANGUAGES: dict[str, str] = {
    "tw": "zh-TW,zh;q=0.9",
    "cn": "zh-CN,zh;q=0.9",
    "ja": "ja-JP,ja;q=0.9",
    "jp": "ja-JP,ja;q=0.9",
    "kr": "ko-KR,ko;q=0.9",
    "th": "th-TH,th;q=0.9",
    "en": "en-US,en;q=0.9",
}


def accept_language(locale: str | None) -> str | None:
    """Return an ``Accept-Language`` header value for a Tabetai locale."""
    return _ACCEPT_LANGUAGES.get((locale or "").strip().lower())


def _request_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    api_key: str | None = None,
    require_key: bool = True,
    locale: str | None = None,
    timeout: float = 20.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> Any:
    headers = {
        "Accept": "application/json",
        "Origin": WEB_BASE,
        "Referer": f"{WEB_BASE}/",
        "X-Origin": WEB_BASE,
        "User-Agent": _USER_AGENT,
    }
    lang = accept_language(locale)
    if lang:
        headers["Accept-Language"] = lang
    if require_key:
        key = get_api_key(api_key)
        headers["Authorization"] = f'ResyAPI api_key="{key}"'
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    fetch = opener or _default_open
    try:
        raw = fetch(request, timeout)
    except HTTPError as error:
        retry_after = error.headers.get("Retry-After") if error.headers else None
        raise status_error(url, error.code, f"Resy HTTP {error.code}", retry_after) from error
    if len(raw) > _MAX_BODY:
        raise ValueError(f"Resy response exceeded {_MAX_BODY} bytes")
    return json.loads(raw.decode("utf-8"))


def venue(
    url_slug: str,
    location: str,
    *,
    api_key: str | None = None,
    locale: str | None = None,
    timeout: float = 20.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> dict[str, Any]:
    """Fetch venue metadata from ``GET /3/venue`` (includes ``id.resy`` and ``id.google``)."""
    qs = urlencode({"url_slug": url_slug, "location": location})
    return _request_json(f"{API_BASE}/3/venue?{qs}", api_key=api_key, locale=locale, timeout=timeout, opener=opener)


def calendar(
    venue_id: int,
    *,
    start_date: str,
    end_date: str,
    num_seats: int = 2,
    api_key: str | None = None,
    timeout: float = 20.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> dict[str, Any]:
    """Fetch daily availability status from ``GET /4/venue/calendar``."""
    qs = urlencode(
        {
            "venue_id": int(venue_id),
            "num_seats": int(num_seats),
            "start_date": start_date,
            "end_date": end_date,
        }
    )
    return _request_json(f"{API_BASE}/4/venue/calendar?{qs}", api_key=api_key, timeout=timeout, opener=opener)


def find_slots(
    venue_id: int,
    *,
    day: str,
    party_size: int = 2,
    api_key: str | None = None,
    timeout: float = 20.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> dict[str, Any]:
    """Fetch single-day available slots from ``POST /4/find``."""
    payload = {
        "lat": 0,
        "long": 0,
        "day": day,
        "party_size": int(party_size),
        "venue_id": int(venue_id),
    }
    return _request_json(
        f"{API_BASE}/4/find",
        method="POST",
        payload=payload,
        api_key=api_key,
        timeout=timeout,
        opener=opener,
    )


def events(
    venue_id: int,
    *,
    api_key: str | None = None,
    timeout: float = 20.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> dict[str, Any]:
    """Fetch upcoming events from ``GET /3/events/upcoming``."""
    qs = urlencode({"venue_id": int(venue_id)})
    return _request_json(f"{API_BASE}/3/events/upcoming?{qs}", api_key=api_key, timeout=timeout, opener=opener)


def search_venues(text, latitude, longitude, limit, *, api_key=None, opener=None):
    """Read venue hits only. Never send booking details or user coordinates."""
    data = _request_json(
        f"{API_BASE}/3/venuesearch/search", method="POST", timeout=4,
        payload={"query": text, "page": 1, "per_page": min(30, max(1, limit)),
                 "geo": {"latitude": latitude, "longitude": longitude}, "types": ["venue"]},
        api_key=api_key, opener=opener,
    )
    hits = data["search"]["hits"]
    if not isinstance(hits, list):
        raise ValueError("Invalid Resy venue response")
    return hits


def collections(
    location_id: str,
    *,
    include_algo: bool = True,
    api_key: str | None = None,
    timeout: float = 20.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> dict[str, Any] | list[dict[str, Any]]:
    """Fetch city collections from ``GET /3/collections``."""
    qs = urlencode({"location_id": location_id, "include_algo": 1 if include_algo else 0, "isAuth": "false"})
    return _request_json(f"{API_BASE}/3/collections?{qs}", api_key=api_key, timeout=timeout, opener=opener)


def blog_venue(
    resy_id: int,
    *,
    timeout: float = 15.0,
    opener: Callable[[urllib.request.Request, float], bytes] | None = None,
) -> list[dict[str, Any]]:
    """Fetch public editorial metadata for a venue (no API key required)."""
    qs = urlencode({"filter[meta_key]": "resy_id", "filter[meta_value]": int(resy_id)})
    return _request_json(
        f"{BLOG_API_BASE}/venue?{qs}",
        require_key=False,
        timeout=timeout,
        opener=opener,
    )
