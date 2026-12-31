"""Read public dining availability from Reserve with Google pages.

Google Maps ``preview/place`` responses list ``maps/reserve/v/dine/c/<code>``
URLs for restaurants that publish inventory through Reserve with Google
partners (including Yelp Guest Manager). Fetching that URL with plain HTTP
returns the merchant metadata, partner name, IANA timezone, allowed party
sizes, and available slot timestamps.

Specific dates, times, and party sizes use the ``/maps/reserve/dine`` endpoint
with ``c`` (dining code), ``ld`` (local datetime ``YYYYMMDDTHHMM00``),
``ssst`` (UTC ISO timestamp ``YYYY-MM-DDTHH:MM:00.000Z``), and ``ps`` (party
size) over plain HTTP GET.
"""

from __future__ import annotations

import datetime as dt
import html as html_lib
import json
import re
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlsplit
from zoneinfo import ZoneInfo

from tabetai.providers.transport.web import page as fetch_plain

_RESERVE_HOSTS = frozenset({"www.google.com", "google.com"})
_RESERVE_PATH_RE = re.compile(r"^/maps/reserve/v/dine/c/([A-Za-z0-9_-]+)/?$")
_DINE_CODE_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_DS0_RE = re.compile(r"AF_initDataCallback\(\{key:\s*'ds:0'[^}]*?data:")
_SLOT_RE = re.compile(r'aria-label="([^"]+)"[^>]*data-bts="(\d+)"')
_ATTR_RE = re.compile(
    r'data-(merchant-name|merchant-id|timezone-offset-millis)="([^"]*)"'
)
_PROVIDER_BADGE_RE = re.compile(
    r'<img[^>]+alt="([^"]+)"[^>]*>\s*<span[^>]*class="b2p8uc"[^>]*>\1</span>'
)
_NO_TABLES_RE = re.compile(r"There are no tables available\b", re.I)


def reserve_code(value: str | None) -> str | None:
    """Return the Reserve with Google dining code from a URL, or ``None``."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return None
    if (
        parts.scheme != "https"
        or parts.hostname not in _RESERVE_HOSTS
        or parts.username is not None
        or parts.password is not None
    ):
        return None
    match = _RESERVE_PATH_RE.match(parts.path)
    if match:
        return match.group(1)
    if parts.path == "/maps/reserve/dine" and parts.query:
        code = (parse_qs(parts.query).get("c") or [""])[0].strip()
        if _DINE_CODE_RE.fullmatch(code):
            return code
    return None


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS Reserve with Google dining URL, or ``None``."""
    code = reserve_code(value)
    if not code:
        return None
    return f"https://www.google.com/maps/reserve/v/dine/c/{code}"


def _extract_ds0(page_html: str) -> list[Any] | None:
    match = _DS0_RE.search(page_html)
    if not match:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(page_html[match.end() :])
    except ValueError:
        return None
    return data if isinstance(data, list) else None


def _partner_name(ds0: list[Any] | None, page_html: str) -> str | None:
    badge = _PROVIDER_BADGE_RE.search(page_html)
    if badge:
        return html_lib.unescape(badge.group(1)).strip() or None
    if ds0 and len(ds0) > 8 and isinstance(ds0[8], list):
        try:
            merchant = ds0[8][1][0][0]
            if isinstance(merchant, list) and len(merchant) > 9 and isinstance(merchant[9], list):
                for item in merchant[9]:
                    if isinstance(item, list) and item and isinstance(item[0], str):
                        candidate = item[0].strip()
                        if candidate and not candidate.lower().startswith(("http://", "https://")):
                            return candidate
        except (IndexError, TypeError):
            pass
    return None


def _timezone(ds0: list[Any] | None, attrs: dict[str, str]) -> tuple[str | None, dt.tzinfo]:
    tz_name: str | None = None
    if ds0 and len(ds0) > 8 and isinstance(ds0[8], list):
        try:
            merchant = ds0[8][1][0][0]
            if isinstance(merchant, list) and len(merchant) > 10 and isinstance(merchant[10], str):
                candidate = merchant[10].strip()
                if "/" in candidate:
                    tz_name = candidate
        except (IndexError, TypeError):
            pass
    if tz_name:
        try:
            return tz_name, ZoneInfo(tz_name)
        except Exception:
            pass
    raw_offset = attrs.get("timezone-offset-millis")
    if raw_offset:
        try:
            offset_ms = int(raw_offset)
            return None, dt.timezone(dt.timedelta(milliseconds=offset_ms))
        except ValueError:
            pass
    return None, dt.timezone.utc


def parse_reserve_html(page_html: str) -> dict[str, Any]:
    """Parse merchant metadata and available slots from a Reserve with Google page."""
    if not isinstance(page_html, str) or not page_html:
        return {
            "merchant_id": None,
            "merchant_name": None,
            "partner": None,
            "timezone": None,
            "party_sizes": [],
            "selected_party_size": None,
            "max_date": None,
            "slots": [],
            "no_tables_shown": False,
        }
    ds0 = _extract_ds0(page_html)
    attrs = {m.group(1): html_lib.unescape(m.group(2)) for m in _ATTR_RE.finditer(page_html)}
    tz_name, tz_info = _timezone(ds0, attrs)
    party_sizes: list[int] = []
    selected_party_size: int | None = None
    max_date: str | None = None
    if ds0:
        if len(ds0) > 0 and isinstance(ds0[0], list):
            party_sizes = [n for n in ds0[0] if isinstance(n, int)]
        if len(ds0) > 1 and isinstance(ds0[1], int):
            selected_party_size = ds0[1]
        if len(ds0) > 5 and isinstance(ds0[5], str):
            max_date = ds0[5]

    slots: list[dict[str, Any]] = []
    seen_ts: set[int] = set()
    for raw_label, raw_bts in _SLOT_RE.findall(page_html):
        try:
            ts = int(raw_bts)
        except ValueError:
            continue
        if ts in seen_ts:
            continue
        seen_ts.add(ts)
        local_dt = dt.datetime.fromtimestamp(ts, tz_info)
        label = html_lib.unescape(raw_label).replace("\u202f", " ").strip()
        label = re.sub(r"^Selected:\s*", "", label)
        slots.append({
            "timestamp": ts,
            "date": local_dt.strftime("%Y-%m-%d"),
            "time": local_dt.strftime("%H:%M"),
            "iso": local_dt.isoformat(),
            "label": label,
        })

    return {
        "merchant_id": attrs.get("merchant-id") or None,
        "merchant_name": attrs.get("merchant-name") or None,
        "partner": _partner_name(ds0, page_html),
        "timezone": tz_name,
        "party_sizes": party_sizes,
        "selected_party_size": selected_party_size,
        "max_date": max_date,
        "slots": slots,
        "no_tables_shown": bool(_NO_TABLES_RE.search(page_html)),
    }


def _max_local_date(max_date: str | None) -> dt.date | None:
    if not isinstance(max_date, str) or len(max_date) < 8:
        return None
    try:
        return dt.date.fromisoformat(f"{max_date[:4]}-{max_date[4:6]}-{max_date[6:8]}")
    except ValueError:
        return None


def _parse_local_datetime(date: str, time: str, tz_name: str | None) -> tuple[str, str]:
    """Return ``(ld, ssst)`` query values for a local ``YYYY-MM-DD`` and ``HH:MM``."""
    parsed_date = dt.date.fromisoformat(date.strip())
    time_parts = time.strip().split(":")
    if len(time_parts) < 2:
        raise ValueError("time must be HH:MM")
    hour, minute = int(time_parts[0]), int(time_parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("time must be a valid HH:MM")
    tz_info: dt.tzinfo = ZoneInfo(tz_name) if tz_name else dt.timezone.utc
    local_dt = dt.datetime(
        parsed_date.year, parsed_date.month, parsed_date.day, hour, minute, tzinfo=tz_info
    )
    ld = local_dt.strftime("%Y%m%dT%H%M00")
    ssst = local_dt.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:00.000Z")
    return ld, ssst


def prefilled_url(
    url: str,
    *,
    date: str,
    time: str = "19:00",
    party_size: int = 2,
    timezone: str | None = None,
    lang: str = "en",
    country: str = "us",
) -> str:
    """Build a direct Reserve with Google URL prefilled for date, time, and party size."""
    code = reserve_code(url)
    if not code:
        raise ValueError("Not a Reserve with Google dining URL.")
    ps = max(1, int(party_size))
    ld, ssst = _parse_local_datetime(date, time, timezone)
    return "https://www.google.com/maps/reserve/dine?" + urlencode({
        "c": code,
        "ld": ld,
        "ssst": ssst,
        "ps": ps,
        "hl": lang,
        "gl": country,
        "source": "pa",
    })


def availability(
    url: str,
    *,
    date: str | None = None,
    time: str = "19:00",
    party_size: int = 2,
    timezone: str | None = None,
    lang: str = "en",
    country: str = "us",
    fetch: Callable[..., str] | None = None,
) -> dict[str, Any]:
    """Fetch and parse Reserve with Google availability for a dining page URL.

    When ``date`` (``YYYY-MM-DD``) is provided, queries ``/maps/reserve/dine``
    with ``ld``, ``ssst``, and ``ps``. If ``timezone`` is omitted, reads the
    base dining page once first to resolve the restaurant's IANA timezone.
    """
    code = reserve_code(url)
    if not code:
        raise ValueError("Not a Reserve with Google dining URL.")
    canonical = f"https://www.google.com/maps/reserve/v/dine/c/{code}"
    ps = max(1, int(party_size))
    reader = fetch or fetch_plain

    tz_name = timezone
    if date and not tz_name:
        seed_url = f"{canonical}?" + urlencode({
            "source": "pa",
            "hl": lang,
            "gl": country,
            "ps": ps,
        })
        seed_parsed = parse_reserve_html(reader(seed_url, cache=False))
        tz_name = seed_parsed.get("timezone")
        if not tz_name:
            return {
                "merchant_id": seed_parsed.get("merchant_id"),
                "merchant_name": seed_parsed.get("merchant_name"),
                "partner": seed_parsed.get("partner"),
                "timezone": None,
                "party_sizes": seed_parsed.get("party_sizes") or [],
                "selected_party_size": seed_parsed.get("selected_party_size"),
                "max_date": seed_parsed.get("max_date"),
                "slots": [],
                "url": canonical,
                "party_size": ps,
                "date": date,
                "time": time,
                "party_size_matched": None,
                "availability_status": "unknown",
                "availability_reason": "timezone_unavailable",
                "slot_available": None,
            }

    if date:
        target = prefilled_url(
            canonical,
            date=date,
            time=time,
            party_size=ps,
            timezone=tz_name,
            lang=lang,
            country=country,
        )
    else:
        target = f"{canonical}?" + urlencode({
            "source": "pa",
            "hl": lang,
            "gl": country,
            "ps": ps,
        })

    raw = reader(target, cache=False)
    parsed = parse_reserve_html(raw)
    no_tables_shown = parsed.pop("no_tables_shown", False)
    allowed = parsed["party_sizes"]
    selected_ps = parsed["selected_party_size"]
    party_mismatch = (bool(allowed) and ps not in allowed) or (
        selected_ps is not None and selected_ps != ps
    )
    parsed["party_size_matched"] = not party_mismatch
    parsed["url"] = target if date else canonical
    parsed["party_size"] = ps
    if date:
        parsed["date"] = date
        parsed["time"] = time

    if party_mismatch:
        parsed["slots"] = []
        parsed["availability_status"] = "unsupported"
        parsed["availability_reason"] = "party_size_not_supported"
        parsed["slot_available"] = None
        return parsed

    slot_tz = parsed.get("timezone") or tz_name
    for slot in parsed["slots"]:
        slot["form_url"] = prefilled_url(
            canonical,
            date=slot["date"],
            time=slot["time"],
            party_size=ps,
            timezone=slot_tz,
            lang=lang,
            country=country,
        )

    if parsed["slots"]:
        parsed["availability_status"] = "available"
        times = {slot["time"] for slot in parsed["slots"]}
        if date:
            hour, minute = (int(p) for p in time.strip().split(":")[:2])
            parsed["slot_available"] = f"{hour:02d}:{minute:02d}" in times
        else:
            parsed["slot_available"] = None
    else:
        max_day = _max_local_date(parsed.get("max_date"))
        req_day = dt.date.fromisoformat(date.strip()) if date else None
        if max_day and req_day and req_day > max_day:
            parsed["availability_status"] = "not_open_yet"
            parsed["availability_reason"] = "after_the_last_day_on_sale"
            parsed["slot_available"] = None
        elif no_tables_shown:
            parsed["availability_status"] = "unavailable"
            parsed["availability_reason"] = "no_tables_available"
            parsed["slot_available"] = False if date else None
        else:
            parsed["availability_status"] = "unknown"
            parsed["availability_reason"] = "slots_not_listed"
            parsed["slot_available"] = None
    return parsed
