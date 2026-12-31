"""The booking check of a platform that answers one day and party size with a plain list of start times."""

from __future__ import annotations

from typing import Any

from tabetai.domain.values import large_party_feedback

# Why a day has no time, when the platform tells. Anything else stays unknown and is never "full".
REASONS = {
    "sold_out": ("unavailable", None),
    "closed": ("unavailable", "closed_that_day"),
    "no_booking_day": ("unavailable", "no_booking_day"),  # open for booking on other days, before and after
    "not_open_yet": ("not_open_yet", "after_the_last_day_on_sale"),
    "party_too_small": ("unavailable", "party_too_small"),
    "party_too_large": ("unavailable", "party_too_large"),
    "no_online_booking": ("unsupported", "no_online_booking"),
}


def booking_check(args, catalog, provider: str) -> dict[str, Any]:
    """Read the times on sale. Nothing is submitted, and a failed read raises.

    `catalog.day_times(venue, day, people)` returns the times and, without any, a key of `REASONS` or None."""
    target = getattr(args, "url", None) or getattr(args, "id", None)
    ident = catalog.restaurant_id(str(target or ""))
    if not ident:
        raise ValueError(f"booking-check needs a {provider} restaurant link")
    people, wanted = getattr(args, "people", None) or 2, getattr(args, "time", None)
    times, why = catalog.day_times({"id": ident, "url": target}, args.date, people)
    page = catalog.booking_link(str(target), getattr(args, "locale", None) or "tw")
    slots = [{"time": time, "form_url": page} for time in times]
    result = {
        "provider": provider, "id": ident, "date": args.date, "time": wanted, "people": people, "slots": slots,
        "slot_available": wanted in times if wanted and (times or REASONS.get(why, ("",))[0] == "unavailable") else None,
        "times_status": "shown" if times or REASONS.get(why, ("",))[0] == "unavailable" else "times_not_shown",
        "form_url": page,
        "form": {"note": "Courses, deposits and sign-in are shown on the booking page."},
    }
    if not times:
        status, reason = REASONS.get(why, ("unknown", "slots_not_listed"))
        result.update(availability_status=status, **({"availability_reason": reason} if reason else {}))
        if why == "no_online_booking":
            result["reason"] = why  # a watch would never end
    if feedback := large_party_feedback(people, slots):
        result["large_party"] = feedback
    return result
