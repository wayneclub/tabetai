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
    "no_table_for_this_party": ("unavailable", "no_table_for_this_party"),  # two people still find one that day
    "no_online_booking": ("unsupported", "no_online_booking"),
}


def other_party(people: int, finds_table) -> str | None:
    """Why this party finds no table on a day when two people do: `finds_table(2)` asks for them."""
    return "no_table_for_this_party" if people != 2 and finds_table(2) else None


def limits(least=None, most=None, last=None) -> dict[str, Any]:
    """Whom and until when a restaurant takes bookings online, by its own page. What the page does not say is left out."""
    least, most = (int(size) if str(size or "").isdigit() and int(size) > 0 else None for size in (least, most))
    return {**({"min_people": least} if least and least > 1 else {}), **({"max_people": most} if most else {}),
            **({"last_day": str(last)[:10]} if last else {})}


class KnownLimits:
    """For a catalog whose seat reads also tell the limits of the restaurant. `limits_of` sends no request."""

    def keep_limits(self, ident, *told, **more) -> None:
        self.__dict__.setdefault("_limits", {})[ident] = limits(*told, **more)

    def limits_of(self, venue: dict[str, Any]) -> dict[str, Any]:
        return self.__dict__.get("_limits", {}).get(self.restaurant_id(str(venue.get("url") or venue.get("id") or ""))) or {}


def outside_limits(people: int, least: int | None, most: int | None) -> str | None:
    """Why the restaurant never takes a party of this size, by the limits that its page states."""
    return "party_too_small" if people < (least or 1) else "party_too_large" if people > (most or people) else None


def explain(why: str | None, until: str | None = None) -> dict[str, Any]:
    """The fields that tell why a day has no time. `until` is the last day on sale."""
    status, reason = REASONS.get(why, ("unknown", "slots_not_listed"))
    return {"availability_status": status, **({"availability_reason": reason} if reason else {}),
            **({"reason": why} if why == "no_online_booking" else {}),  # a watch would never end
            **({"open_until": until} if until and why == "not_open_yet" else {})}


def listed(times: list[str], wanted: str | None, why: str | None, until: str | None = None) -> dict[str, Any]:
    """The fields that every check answers with, for the times on sale or the reason for none."""
    known = bool(times) or REASONS.get(why, ("",))[0] == "unavailable"
    return {"slot_available": wanted in times if wanted and known else None, "times_status": "shown" if known else "times_not_shown",
            **({} if times else explain(why, until))}


def booking_check(args, catalog, provider: str) -> dict[str, Any]:
    """Read the times on sale. Nothing is submitted, and a failed read raises.

    `catalog.day_times(venue, day, people)` returns the times and, without any, a key of `REASONS` or None.
    A catalog that knows the last day on sale has `day_answer`, which returns that day too."""
    target = getattr(args, "url", None) or getattr(args, "id", None)
    ident = catalog.restaurant_id(str(target or ""))
    if not ident:
        raise ValueError(f"booking-check needs a {provider} restaurant link")
    people, wanted = getattr(args, "people", None) or 2, getattr(args, "time", None)
    venue, answer = {"id": ident, "url": target}, getattr(catalog, "day_answer", None)
    times, why, until = answer(venue, args.date, people) if answer else (*catalog.day_times(venue, args.date, people), None)
    page = catalog.booking_link(str(target), getattr(args, "locale", None) or "tw")
    slots = [{"time": time, "form_url": page} for time in times]
    result = {
        "provider": provider, "id": ident, "date": args.date, "time": wanted, "people": people, "slots": slots,
        **listed(times, wanted, why, until),
        **({"booking_limits": told} if (told := catalog.limits_of(venue) if hasattr(catalog, "limits_of") else limits(last=until)) else {}),
        "form_url": page,
        "form": {"note": "Courses, deposits and sign-in are shown on the booking page."},
    }
    if feedback := large_party_feedback(people, slots):
        result["large_party"] = feedback
    return result
