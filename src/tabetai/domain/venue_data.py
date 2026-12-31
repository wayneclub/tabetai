"""Deterministic projection of proven source records. No reads, clock or mutation."""

from datetime import datetime

from tabetai.domain.platforms import PLATFORMS
from tabetai.domain.values import restaurant_photos
from tabetai.domain.venue import identity_conflict, related_names, same_fact, same_place


def _ordered(key):
    ranks = ((key(profile), name) for name, profile in PLATFORMS.items())
    return tuple(name for rank, name in sorted(ranks) if rank)


CONTACT = _ordered(lambda p: p.contact)
BUDGET = _ordered(lambda p: p.budget)
HOURS = tuple(name for name, p in PLATFORMS.items() if p.hours)
PRIORITY = {
    "name": (),
    "cuisine": (),
    "area_genre": (),
    "address": CONTACT,
    "telephone": CONTACT,
    "access": CONTACT,
    "geo": CONTACT,
    "hours": HOURS,
    "closing_days": HOURS,
    "average_price_text": BUDGET,
    "official_menu_url": CONTACT,
    "budget_lunch": BUDGET,
    "budget_dinner": BUDGET,
}
COURSE = (
    "id",
    "plan_id",
    "name",
    "meal",
    "price_jpy",
    "tax",
    "summary",
    "photo_url",
    "url",
    "requires_card",
    "all_you_can_eat",
    "seat_only",
    "rule",
    "cancel_policy",
    "reserve_limit",
    "request_reservation",
    "date_ranges",
    "months",
    "unparsed_dates",
    "min_people",
    "max_people",
    "start_time",
    "end_time",
    "weekdays",
    "holidays",
    "unparsed_days",
)
# Confirmed duplicates show the best maintained source first, whichever seller was picked.
MAINTAINED = {"address": tuple(name for name, p in PLATFORMS.items() if p.maintains_address)}
STATES = {"ok", "not_read", "failed", "refused", "paused"}


def _fields(row, keys):
    return {key: row[key] for key in keys if row.get(key) not in (None, "", [], {})}


def _item(row, keys):
    result = _fields(row, keys)
    price = result.get("price_jpy")
    if not isinstance(price, (float, int)) or price <= 0:
        result.pop("price_jpy", None)
    if result.get("tax") not in ("included", "excluded"):
        result.pop("tax", None)
    return result


def deadline_state(value, as_of):
    """Only explicit instants can establish whether a cancellation deadline passed."""
    try:
        until = datetime.fromisoformat(value.removesuffix(" JST") + ("+09:00" if value.endswith(" JST") else ""))
        now = datetime.fromisoformat(as_of)
        if until.tzinfo and now.tzinfo:
            return "open" if until > now else "elapsed"
    except (AttributeError, TypeError, ValueError):
        pass
    return "unknown"


def seats(check, *, date, people, time, as_of):
    """Normalize one dated observation. A missing or stale observation proves nothing."""
    result = _fields(dict(date=date, people=people, state="not_checked"), ("date", "people", "state"))
    if not date or not people or not check:
        return result
    if check.get("date") != date or check.get("people") != people:
        return result
    try:
        now, observed = datetime.fromisoformat(as_of), datetime.fromisoformat(check["checked_at"])
        if not now.tzinfo or not observed.tzinfo:
            return result
        age = (now - observed).total_seconds()
    except (KeyError, ValueError, TypeError):
        return result
    if not 0 <= age <= 90:
        return result
    result["checked_at"] = check["checked_at"]
    times = [v.get("time") if isinstance(v, dict) else v for v in check.get("slots") or []]
    times = sorted({t for t in times if isinstance(t, str) and t})
    status = check.get("availability_status")
    if status in ("failed", "unsupported", "not_checked", "not_open_yet"):
        state = status
    elif check.get("times_status") == "times_not_shown":
        state = "not_checked"
    elif time and check.get("time") == time and check.get("slot_available") is True:
        state = "exact_available"
        result["times"] = sorted(set(times) | {time})
    elif times:
        result["times"] = times
        state = "exact_available" if time in times else "nearby_available" if time else "day_available"
    elif check.get("date_available") is True or status == "date_only":
        state = "day_available"
    elif (
        status == "unavailable"
        or check.get("date_available") is False
        or (time and check.get("time") == time and check.get("slot_available") is False)
    ):
        state = "unavailable"
    else:
        state = "not_checked"
    result["state"] = state
    return result


def _offer(row):
    result = _fields(row, ("provider", "booking_url", "checked_at", "read_failed"))
    if row.get("offer_checked_at"):
        result["checked_at"] = row["offer_checked_at"]
    result["seats"] = row.get("seat_observation") or {"state": "not_checked"}
    for key, keys in (("courses", COURSE), ("menu", ("name", "price_jpy", "desc"))):
        if key not in (row.get("read_failed") or ()):
            items = [_item(v, keys) for v in row.get(key) or () if isinstance(v, dict)]
            if any(items):
                result[key] = [item for item in items if item]
    rules = _fields(
        row.get("rules") or {},
        (
            "cancellation",
            "deposit",
            "guest_booking",
            "login_required",
            "requires_card",
            "free_cancellation_deadline", "deadline_state",
        ),
    )
    if rules:
        result["rules"] = rules
    return result


def _priority(row, order):
    name = row["provider"]
    return (order.index(name) if name in order else len(order), name, row.get("url") or "")


def _fact(row, value):
    return {"value": value, **_fields(row, ("provider", "url", "checked_at"))}


def combine(main, others):
    """One primary, at most one proven page per source. Rebuild to retract a source."""
    primary = main["provider"]
    rows = [main]
    sources, facts, conflicts, offers, evidence, ratings = {}, {}, [], [], {}, {}
    for row in sorted(others, key=lambda r: _priority(r, CONTACT)):
        if any(r["provider"] == row["provider"] for r in rows):
            continue
        if row.get("proven") == "page":  # its own page settled it, so another spelling of the address is no conflict
            rows.append(row)
            continue
        if identity_conflict(main, row):
            continue
        if (row.get("proven") or same_place(main, row) is True) and all(same_place(other, row) is not False for other in rows[1:]):
            rows.append(row)
    usable = []
    for row in rows:
        provider = row["provider"]
        state = row.get("state", "ok")
        state = state if state in STATES else "failed"
        sources[provider] = dict(_fields(row, ("id", "url", "checked_at")), state=state)
        if state != "ok":
            continue
        usable.append(row)
        offers.append(_offer(row))
        origin = row.get("rating_source") or provider
        if row.get("rating") and (origin not in ratings or origin == provider):
            # A direct observation supersedes a syndicated copy, without losing the seller link.
            ratings[origin] = _fields(row, ("rating", "reviews", "url", "checked_at"))
        if row.get("diet_evidence"):
            evidence[provider] = _fact(row, row["diet_evidence"])
    for key, order in PRIORITY.items():
        choices = sorted(
            usable,
            key=lambda r: (r["provider"] not in MAINTAINED.get(key, ()), r is not main, _priority(r, order)),
        )
        values = []
        for row in choices:
            if not order and row is not main:
                continue
            if key in ("hours", "closing_days") and row["provider"] not in order:
                continue
            if key.startswith("budget_") and row["provider"] not in order and row is not main:
                continue
            value = row.get(key)
            if value and not any(same_fact(key, v["value"], value) for v in values):
                values.append(_fact(row, value))
        if values:
            facts[key] = values[0]
        if len(values) > 1:
            conflicts.append({"fact": key, "values": values})
    photos = [(r, restaurant_photos(r, r.get("photo_url"))) for r in usable]
    complete = next(((r, urls) for r, urls in photos if len(urls) >= 5), None)
    if complete or photos:
        row, urls = complete or photos[0]
        if urls:
            facts["photos"] = _fact(row, urls)
    for key in ("name", "branch"):
        variants = [_fact(r, r[key]) for r in usable if r.get(key)]
        if len({v["value"] for v in variants}) > 1 and not (
            key == "name" and all(r is main or related_names(main, r) for r in usable)  # another spelling
        ):
            conflicts.append({"fact": key, "values": variants})
    if len(evidence) > 1 and any(
        v["value"] != next(iter(evidence.values()))["value"] for v in evidence.values()
    ):
        conflicts.append({"fact": "diet", "values": list(evidence.values())})
    return {
        "main": f"{primary}:{main.get('id') or main['url']}",
        "sources": sources,
        "facts": facts,
        "offers": offers,
        "conflicts": conflicts,
        "ratings": ratings,
        "diet_evidence": evidence,
    }
