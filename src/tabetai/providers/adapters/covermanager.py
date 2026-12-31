"""Read-only CoverManager adapter backed by public widget XHR endpoints.

Used by ``official_check`` when a restaurant's own site links to or embeds a
CoverManager module URL. Never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from tabetai.domain.values import utc_now_iso
from tabetai.domain.venue_data import seats
from tabetai.providers.clients import covermanager as client
from tabetai.providers.transport.reading import Opener

_OPTION_RE = re.compile(r"<option\b([^>]*)>", re.I)
_VALUE_RE = re.compile(r"""\bvalue\s*=\s*["'](\d{2}:\d{2})["']""", re.I)
_ORDER = ("exact_available", "nearby_available", "day_available", "unavailable", "not_bookable_that_day", "unsupported_party")


def restaurant_id(value: str | None) -> str | None:
    """Return the CoverManager restaurant slug extracted from ``value``."""
    return client.restaurant_slug(value)


def booking_link(value: str | None, locale: str | None = None) -> str | None:
    """Return the canonical HTTPS CoverManager booking URL."""
    slug = client.restaurant_slug(value)
    return client.restaurant_url(slug, locale) if slug else None


def parse_hour_box(payload: dict[str, Any], *, form_url: str) -> list[dict[str, Any]]:
    """Extract sorted ``{time, form_url}`` slots from CoverManager's ``hour_box`` HTML."""
    html = str(payload.get("hour_box") or "")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for match in _OPTION_RE.finditer(html):
        attrs = match.group(1)
        if re.search(r"\bdisabled\b", attrs, re.I):
            continue
        val_match = _VALUE_RE.search(attrs)
        if not val_match:
            continue
        time_str = val_match.group(1)
        if time_str in seen:
            continue
        seen.add(time_str)
        out.append({"time": time_str, "form_url": form_url})
    out.sort(key=lambda s: s["time"])
    return out


def _check_payload(
    *,
    slug: str,
    date: str,
    people: int,
    time: str | None,
    locale: str | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    started = utc_now_iso()
    form_url = client.restaurant_url(slug, locale)
    slots = parse_hour_box(payload, form_url=form_url)
    checked: dict[str, Any] = {
        "provider": "covermanager",
        "url": form_url,
        "date": date,
        "time": time,
        "people": people,
        "checked_at": started,
        "slots": slots,
        "form_url": form_url,
        "guest_booking": True,
        "account_required": False,
        "available": bool(slots),
        "slot_available": (any(s["time"] == time for s in slots) if time else None),
    }
    seen = seats(checked, date=date, people=people, time=time, as_of=utc_now_iso())
    checked["state"] = seen["state"] if seen["state"] in _ORDER else "seats_not_read"
    return checked


def booking_check(
    args: Any,
    *,
    opener: Opener | None = None,
    get_hours: Callable[[str, str, int], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Read live CoverManager availability for one slug/URL, date, and party size."""
    slug = client.restaurant_slug(getattr(args, "url", None))
    if not slug:
        raise ValueError("A valid CoverManager URL or restaurant slug is required.")
    date = str(args.date)
    people = int(getattr(args, "people", None) or 2)
    time = getattr(args, "time", None)
    locale = getattr(args, "locale", None)
    payload = get_hours(slug, date, people) if get_hours else client.update_hours(slug, date, people, locale=locale, opener=opener)
    return _check_payload(slug=slug, date=date, people=people, time=time, locale=locale, payload=payload)


def check(
    link: dict[str, Any],
    place: dict[str, Any],
    args: Any,
    *,
    opener: Opener | None = None,
    get_hours: Callable[[str, str, int], dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Read a CoverManager booking widget linked from the restaurant's own official site."""
    slug = client.restaurant_slug(link.get("url") or "")
    if not slug:
        return None
    date = str(args.date)
    people = int(getattr(args, "people", None) or 2)
    time = getattr(args, "time", None)
    locale = getattr(args, "locale", None)
    payload = get_hours(slug, date, people) if get_hours else client.update_hours(slug, date, people, locale=locale, opener=opener)
    checked = _check_payload(slug=slug, date=date, people=people, time=time, locale=locale, payload=payload)
    return {
        "state": checked["state"],
        "url": checked["url"],
        "checked_at": checked["checked_at"],
        "slots": checked["slots"],
        "form_url": checked["form_url"],
        "guest_booking": True,
        "account_required": False,
        "match": {
            "by": "official_site",
            "name": place.get("name"),
            "address": place.get("address"),
            "phone": place.get("telephone"),
        },
    }
