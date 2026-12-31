"""Read-only DISH Reservation adapter backed by public widget JSON endpoints.

Used by ``official_check`` when a restaurant's own site links to
``reserve.dish.co/<id>`` or ``reservation.dish.co/(shortlink|widget|landingPage)/<id>``.
Never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from tabetai.domain.values import utc_now_iso
from tabetai.domain.venue_data import seats
from tabetai.providers.clients import dish as client
from tabetai.providers.transport.reading import Opener

_ISO_TIME_RE = re.compile(r"T(\d{2}:\d{2})(?::\d{2})?")
_ORDER = ("exact_available", "nearby_available", "day_available", "unavailable", "not_bookable_that_day", "unsupported_party")


def restaurant_id(value: str | None) -> str | None:
    """Return the DISH establishment id extracted from ``value``."""
    return client.establishment_id(value)


def booking_link(value: str | None) -> str | None:
    """Return the canonical HTTPS DISH booking URL."""
    est_id = client.establishment_id(value)
    return client.restaurant_url(est_id) if est_id else None


def parse_slots(payload: dict[str, Any], *, form_url: str) -> list[dict[str, Any]]:
    """Normalize DISH ``slots`` array into sorted ``{time, end_time, form_url}`` dicts."""
    raw_slots = payload.get("slots")
    if not isinstance(raw_slots, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in raw_slots:
        if not isinstance(row, dict):
            continue
        start_match = _ISO_TIME_RE.search(str(row.get("startDate") or ""))
        if not start_match:
            continue
        time_str = start_match.group(1)
        if time_str in seen:
            continue
        seen.add(time_str)
        item: dict[str, Any] = {"time": time_str, "form_url": form_url}
        end_match = _ISO_TIME_RE.search(str(row.get("endDate") or ""))
        if end_match:
            item["end_time"] = end_match.group(1)
        out.append(item)
    out.sort(key=lambda s: s["time"])
    return out


def _check_payload(
    *,
    est_id: str,
    date: str,
    people: int,
    time: str | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    started = utc_now_iso()
    form_url = client.restaurant_url(est_id)
    slots = parse_slots(payload, form_url=form_url)
    checked: dict[str, Any] = {
        "provider": "dish",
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
    # An empty list does not say whether the day is full or closed.
    checked["state"] = "not_bookable_that_day" if not slots else seen["state"] if seen["state"] in _ORDER else "seats_not_read"
    return checked


def booking_check(
    args: Any,
    *,
    opener: Opener | None = None,
    get_payload: Callable[[str, str, int], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Read live DISH availability for one establishment id/URL, date, and party size."""
    est_id = client.establishment_id(getattr(args, "url", None))
    if not est_id:
        raise ValueError("A valid DISH URL or establishment id is required.")
    date = str(args.date)
    people = int(getattr(args, "people", None) or 2)
    time = getattr(args, "time", None)
    payload = get_payload(est_id, date, people) if get_payload else client.get_slots(est_id, date, people, opener=opener)
    return _check_payload(est_id=est_id, date=date, people=people, time=time, payload=payload)


def check(
    link: dict[str, Any],
    place: dict[str, Any],
    args: Any,
    *,
    opener: Opener | None = None,
    get_payload: Callable[[str, str, int], dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Read a DISH booking widget linked from the restaurant's own official site."""
    est_id = client.establishment_id(link.get("url") or "")
    if not est_id:
        return None
    date = str(args.date)
    people = int(getattr(args, "people", None) or 2)
    time = getattr(args, "time", None)
    payload = get_payload(est_id, date, people) if get_payload else client.get_slots(est_id, date, people, opener=opener)
    checked = _check_payload(est_id=est_id, date=date, people=people, time=time, payload=payload)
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
