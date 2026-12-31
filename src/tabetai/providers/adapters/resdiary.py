"""Read-only ResDiary adapter backed by public widget JSON endpoints.

Used by ``official_check`` when a restaurant's own site links to or embeds a
ResDiary widget URL. Never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from tabetai.domain.values import utc_now_iso
from tabetai.domain.venue_data import seats
from tabetai.providers.clients import resdiary as client
from tabetai.providers.transport.cooldown import refusal
from tabetai.providers.transport.reading import Opener

_ISO_TIME_RE = re.compile(r"T(\d{2}:\d{2})(?::\d{2})?")
_ORDER = ("exact_available", "nearby_available", "day_available", "unavailable", "not_bookable_that_day", "unsupported_party")


def restaurant_id(value: str | None) -> str | None:
    """Return the ResDiary microsite name extracted from ``value``."""
    return client.microsite_name(value)


def booking_link(value: str | None) -> str | None:
    """Return the canonical HTTPS ResDiary booking widget URL."""
    name = client.microsite_name(value)
    return client.restaurant_url(name) if name else None


def parse_timeslots(payload: dict[str, Any], *, form_url: str) -> list[dict[str, Any]]:
    """Normalize ResDiary ``TimeSlots`` into sorted ``{time, leave_time, fee, form_url}`` dicts."""
    raw_slots = payload.get("TimeSlots")
    if not isinstance(raw_slots, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in raw_slots:
        if not isinstance(row, dict):
            continue
        has_standard = row.get("HasStandardAvailability") is True
        has_promos = bool(row.get("AvailablePromotions"))
        if not (has_standard or has_promos):
            continue
        match = _ISO_TIME_RE.search(str(row.get("TimeSlot") or ""))
        if not match:
            continue
        time_str = match.group(1)
        if time_str in seen:
            continue
        seen.add(time_str)
        item: dict[str, Any] = {"time": time_str, "form_url": form_url}
        if isinstance(row.get("LeaveTime"), str) and row["LeaveTime"]:
            item["leave_time"] = row["LeaveTime"][:5]
        fee = row.get("StandardAvailabilityFeeAmount")
        if isinstance(fee, (int, float)) and fee > 0:
            item["fee"] = fee
        if not has_standard and has_promos:
            item["course_required"] = True
        out.append(item)
    out.sort(key=lambda s: s["time"])
    return out


def _check_payload(
    *,
    microsite: str,
    date: str,
    people: int,
    time: str | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    started = utc_now_iso()
    form_url = client.restaurant_url(microsite)
    slots = parse_timeslots(payload, form_url=form_url)
    checked: dict[str, Any] = {
        "provider": "resdiary",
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
    if slots and all(s.get("course_required") for s in slots):
        checked["course_required"] = True
    seen = seats(checked, date=date, people=people, time=time, as_of=utc_now_iso())
    checked["state"] = seen["state"] if seen["state"] in _ORDER else "seats_not_read"
    return checked


def booking_check(
    args: Any,
    *,
    opener: Opener | None = None,
    get_payload: Callable[[str, str, int], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Read live ResDiary availability for one microsite/URL, date, and party size."""
    microsite = client.microsite_name(getattr(args, "url", None))
    if not microsite:
        raise ValueError("A valid ResDiary URL or microsite name is required.")
    date = str(args.date)
    people = int(getattr(args, "people", None) or 2)
    time = getattr(args, "time", None)
    payload = (
        get_payload(microsite, date, people)
        if get_payload
        else client.availability_search(microsite, date, people, opener=opener)
    )
    return _check_payload(microsite=microsite, date=date, people=people, time=time, payload=payload)


def check(
    link: dict[str, Any],
    place: dict[str, Any],
    args: Any,
    *,
    opener: Opener | None = None,
    get_payload: Callable[[str, str, int], dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Read a ResDiary booking widget linked from the restaurant's own official site."""
    microsite = client.microsite_name(link.get("url") or "")
    if not microsite:
        return None
    date = str(args.date)
    people = int(getattr(args, "people", None) or 2)
    time = getattr(args, "time", None)
    try:
        payload = (
            get_payload(microsite, date, people)
            if get_payload
            else client.availability_search(microsite, date, people, opener=opener)
        )
    except OSError as error:
        if not refusal(error)[0]:
            raise
        # Its bot check keeps programs out. The guest still gets the page that the restaurant links to.
        return {"state": "seats_not_read", "form_url": client.restaurant_url(microsite),
                "match": {"by": "official_site", "name": place.get("name")}}
    checked = _check_payload(microsite=microsite, date=date, people=people, time=time, payload=payload)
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
        **({k: checked[k] for k in ("course_required",) if checked.get(k)}),
    }
