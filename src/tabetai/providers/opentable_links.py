"""OpenTable restaurant URLs shared by discovery adapters. No network access."""
import re
import urllib.parse

from tabetai.domain.market_directory import OPENTABLE_HOSTS as ALLOWED_WEB_HOSTS


_SLUG_RE = re.compile(r"/(?:[a-z]{2}(?:-[A-Z]{2})?/)?r/([\w-]+)")
_PROFILE_RE = re.compile(r"/restaurant/profile/(\d+)")
_RID_RE = re.compile(r"^\d{3,10}$")


def restaurant_id(value: str | None) -> str | None:
    """Extract an OpenTable restaurant id or slug from a URL or bare id."""
    if not value:
        return None
    raw = str(value).strip()
    if _RID_RE.match(raw):
        return raw
    if raw.startswith(("http://", "https://")):
        parts = urllib.parse.urlsplit(raw)
        if parts.scheme != "https" or parts.hostname not in ALLOWED_WEB_HOSTS or parts.username is not None:
            return None
        match = _SLUG_RE.search(parts.path) or _PROFILE_RE.search(parts.path)
        if match:
            return match.group(1)
        # The group publishes these legacy branch paths without /r/.
        if parts.hostname == "www.opentable.com" and (legacy := re.fullmatch(
                r"/(sushi-of-gari-[a-z0-9-]{2,50})/?", parts.path)):
            return legacy[1]
        qs = urllib.parse.parse_qs(parts.query)
        rid = (qs.get("rid") or [None])[0]
        return rid if rid and _RID_RE.match(rid) else None
    return raw if re.match(r"^[\w-]{3,80}$", raw) else None


def _host_for(value: str | None = None, locale: str = "tw") -> str:
    """Resolve the OpenTable hostname from an explicit URL, defaulting to JP."""
    if value and value.startswith(("http://", "https://")):
        host = urllib.parse.urlsplit(value).hostname
        if host in ALLOWED_WEB_HOSTS:
            return host if host.startswith("www.") else f"www.{host}"
    return "www.opentable.jp"


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS OpenTable restaurant URL, preserving the source host."""
    rid = restaurant_id(value)
    if not rid:
        return None
    base = f"https://{_host_for(value, locale)}"
    if _RID_RE.match(rid):
        return f"{base}/restaurant/profile/{rid}"
    return f"{base}/r/{rid}"
