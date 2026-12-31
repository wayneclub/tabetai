"""Read-only Zenchef adapter backed by public widget JSON endpoints.

Used by ``official_check`` when a restaurant's own site links to or embeds a
Zenchef booking widget (``rid=<digits>`` or ``data-restaurant="<digits>"``).
Never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from tabetai.domain.values import utc_now_iso
from tabetai.domain.venue_data import seats
from tabetai.providers.clients import zenchef as client
from tabetai.providers.transport.reading import Opener

_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
_ORDER = ("exact_available", "nearby_available", "day_available", "unavailable", "not_bookable_that_day", "unsupported_party")


def restaurant_id(value: str | None) -> str | None:
    """Return the numeric Zenchef ``restaurantId`` extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, *, date: str | None = None, people: int | None = None, locale: str | None = None) -> str | None:
    """Return the canonical HTTPS Zenchef booking URL."""
    rid = client.restaurant_id(value)
    if not rid:
        return None
    return client.restaurant_url(rid, day=date, pax=people, lang=locale)


def _norm_time(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    match = _TIME_RE.match(raw.strip())
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return f"{hour:02d}:{minute:02d}"
    return None


def _party_int_list(raw: Any) -> list[int]:
    if not isinstance(raw, list):
        return []
    out: list[int] = []
    for item in raw:
        if isinstance(item, bool):
            continue
        if isinstance(item, int) and item > 0:
            out.append(item)
        elif isinstance(item, str) and item.isdigit() and int(item) > 0:
            out.append(int(item))
    return out


def parse_day(
    days: list[dict[str, Any]],
    *,
    date: str,
    people: int,
    rid: str,
    locale: str | None = None,
) -> dict[str, Any]:
    """Normalize one day's Zenchef ``getAvailabilities`` payload into slots and state hints."""
    day_row = next((row for row in days if str(row.get("date") or "") == date), None)
    if not day_row:
        return {"slots": [], "waitlist_times": [], "open_shifts": 0, "party_supported": True, "course_required": False}
    shifts = day_row.get("shifts") or []
    slots: list[dict[str, Any]] = []
    seen_times: set[str] = set()
    waitlist_times: list[str] = []
    open_shifts = 0
    saw_guests: set[int] = set()
    course_required = False

    for shift in shifts:
        if not isinstance(shift, dict):
            continue
        if shift.get("closed") is True:
            continue
        open_shifts += 1
        if shift.get("marked_as_full") is True:
            continue
        if shift.get("is_offer_required") is True:
            course_required = True
        shift_name = str(shift.get("name") or "").strip() or None
        for slot in shift.get("shift_slots") or []:
            if not isinstance(slot, dict) or slot.get("closed") is True:
                continue
            time_str = _norm_time(slot.get("name") or slot.get("slot_name"))
            if not time_str:
                continue
            guests = _party_int_list(slot.get("possible_guests"))
            waitlist_guests = _party_int_list(slot.get("waitlist_possible_guests"))
            saw_guests.update(guests)
            cap = slot.get("capacity") or {}
            if isinstance(cap, dict):
                cmin, cmax = cap.get("min"), cap.get("max")
                if isinstance(cmin, int) and isinstance(cmax, int) and 0 < cmin <= cmax:
                    saw_guests.update(range(cmin, cmax + 1))
            if slot.get("marked_as_full") is True:
                continue
            if people in guests:
                if time_str not in seen_times:
                    seen_times.add(time_str)
                    slots.append({
                        "time": time_str,
                        "shift": shift_name,
                        "form_url": client.restaurant_url(rid, day=date, pax=people, lang=locale),
                    })
            elif people in waitlist_guests and time_str not in waitlist_times:
                waitlist_times.append(time_str)

    slots.sort(key=lambda row: row["time"])
    party_supported = not saw_guests or (min(saw_guests) <= people <= max(saw_guests))
    return {
        "slots": slots,
        "waitlist_times": sorted(waitlist_times),
        "open_shifts": open_shifts,
        "party_supported": party_supported,
        "course_required": course_required,
    }


def _check_payload(
    *,
    rid: str,
    date: str,
    people: int,
    time: str | None,
    locale: str | None,
    days: list[dict[str, Any]],
) -> dict[str, Any]:
    started = utc_now_iso()
    parsed = parse_day(days, date=date, people=people, rid=rid, locale=locale)
    base_url = client.restaurant_url(rid)
    form_url = client.restaurant_url(rid, day=date, pax=people, lang=locale)
    slots = parsed["slots"]
    checked: dict[str, Any] = {
        "provider": "zenchef",
        "url": base_url,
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
    if parsed["course_required"]:
        checked["course_required"] = True
    if not parsed["open_shifts"]:
        state = "not_bookable_that_day"
    elif not parsed["party_supported"] and not slots:
        state = "unsupported_party"
    else:
        seen = seats(checked, date=date, people=people, time=time, as_of=utc_now_iso())
        state = seen["state"] if seen["state"] in _ORDER else "seats_not_read"
    checked["state"] = state
    if parsed["waitlist_times"] and not slots:
        checked["waitlist_times"] = parsed["waitlist_times"]
    return checked


def booking_check(
    args: Any,
    *,
    opener: Opener | None = None,
    get_days: Callable[[str, str], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Read live Zenchef availability for one ``rid``/URL, date, and party size."""
    rid = client.restaurant_id(getattr(args, "url", None))
    if not rid:
        raise ValueError("A valid Zenchef URL or restaurantId is required.")
    date = str(args.date)
    people = int(getattr(args, "people", None) or 2)
    time = getattr(args, "time", None)
    locale = getattr(args, "locale", None)
    days = get_days(rid, date) if get_days else client.get_availabilities(rid, date, date, opener=opener)
    return _check_payload(rid=rid, date=date, people=people, time=time, locale=locale, days=days)


def check(
    link: dict[str, Any],
    place: dict[str, Any],
    args: Any,
    *,
    opener: Opener | None = None,
    get_days: Callable[[str, str], list[dict[str, Any]]] | None = None,
) -> dict[str, Any] | None:
    """Read a Zenchef widget linked from the restaurant's own official site."""
    url = link.get("url") or ""
    rid = client.restaurant_id(url)
    if not rid:
        return None
    date = str(args.date)
    people = int(getattr(args, "people", None) or 2)
    time = getattr(args, "time", None)
    locale = getattr(args, "locale", None)
    days = get_days(rid, date) if get_days else client.get_availabilities(rid, date, date, opener=opener)
    checked = _check_payload(rid=rid, date=date, people=people, time=time, locale=locale, days=days)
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
        **({k: checked[k] for k in ("course_required", "waitlist_times") if checked.get(k)}),
    }
