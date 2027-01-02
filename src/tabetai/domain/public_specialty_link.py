"""Native iFoodie branch link identity; no I/O and no source content."""
import re
from urllib.parse import quote, urlsplit

WEB_BASE = "https://ifoodie.tw"
_HOSTS = frozenset({"ifoodie.tw", "www.ifoodie.tw"})
_ID_RE = re.compile(r"^[0-9a-f]{24}$", re.I)
_PATH_ID_RE = re.compile(r"^/restaurant/([0-9a-f]{24})(?:-|$)", re.I)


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
