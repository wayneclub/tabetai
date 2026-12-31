"""Toreta (yoyaku.toreta.in / api.toreta.in/web/v1) pure HTTP JSON adapter.

Read-only endpoints (`contents.json`, `days.json`, `courses.json`, `table_categories.json`,
`smoking.json`) work over plain HTTP without authentication or holding a table.
Write/booking helper methods are declared for explicit user-approved flows only and are
never called by unit tests or automatic checks.
"""

import json
import re
import urllib.parse

from tabetai.domain.values import utc_now_iso as _utc_now_iso
from tabetai.domain.venue import proven_by_contact
from tabetai.providers.transport import web

API_BASE = "https://api.toreta.in/web/v1"
WEB_BASE = "https://yoyaku.toreta.in"
_SLUG_RE = re.compile(r"yoyaku\.toreta\.in/([\w-]+)")


def slug_from_url(value: str | None) -> str | None:
    if not value:
        return None
    raw = str(value).strip()
    match = _SLUG_RE.search(raw)
    if match:
        return match.group(1)
    return raw if re.match(r"^[\w-]+$", raw) else None


def _get_json(url: str, *, cache: bool = True) -> dict:
    raw = web.page(url, headers={"Accept": "application/json"}, cache=cache)
    return json.loads(raw)


def contents(slug: str, *, get_json=_get_json) -> dict:
    """Fetch restaurant metadata and internal `restaurant.key` without holding a seat."""
    data = get_json(f"{API_BASE}/web_reservations/{urllib.parse.quote(slug)}/contents.json")
    return (data or {}).get("restaurant") or {}


def days(key: str, year: int, month: int, seats: int = 2, *, get_json=_get_json) -> dict:
    """Fetch monthly bookable time slots (`GET /days.json`). Does NOT hold a table."""
    qs = urllib.parse.urlencode({"year": int(year), "month": int(month), "seats": int(seats)})
    data = get_json(f"{API_BASE}/web_reservations/{urllib.parse.quote(key)}/days.json?{qs}", cache=False)
    return (data or {}).get("result") or {}


def courses(key: str, year: int, month: int, day: int, start_time: int, *, end_time: int | None = None, get_json=_get_json) -> dict:
    """Fetch available courses for a specific slot (`GET /courses.json`)."""
    params = {"year": int(year), "month": int(month), "day": int(day), "start_time": int(start_time)}
    if end_time is not None:
        params["end_time"] = int(end_time)
    qs = urllib.parse.urlencode(params)
    return get_json(f"{API_BASE}/web_reservations/{urllib.parse.quote(key)}/courses.json?{qs}", cache=False)


def table_categories(key: str, year: int, month: int, day: int, seats: int, start_time: int, *, get_json=_get_json) -> dict:
    """Fetch available seating categories for a slot (`GET /table_categories.json`)."""
    qs = urllib.parse.urlencode({
        "year": int(year), "month": int(month), "day": int(day),
        "seats": int(seats), "start_time": int(start_time),
    })
    return get_json(f"{API_BASE}/web_reservations/{urllib.parse.quote(key)}/table_categories.json?{qs}", cache=False)


def _count(value) -> int | None:
    """A party limit. The site sends it as text."""
    return int(value) if str(value or "").isdigit() else None


def _format_start_time(seconds: int | None) -> str | None:
    if not isinstance(seconds, int) or seconds < 0:
        return None
    hours, rem = divmod(seconds, 3600)
    minutes = rem // 60
    return f"{hours:02d}:{minutes:02d}"


def check(link: dict, place: dict, args, *, get_json=_get_json) -> dict | None:
    """Check one Toreta branch for availability. Returns None when it is another branch."""
    url = link.get("url") or ""
    slug = slug_from_url(url)
    if not slug:
        return None
    info = contents(slug, get_json=get_json)
    shop = {
        "name": info.get("restaurant_name"),
        "address": info.get("restaurant_address"),
        "telephone": info.get("restaurant_tel"),
    }
    by = proven_by_contact(place, shop)
    if not by:
        return None
    answer = {
        "state": "seats_not_read",
        "form_url": f"{WEB_BASE}/{slug}/",
        "guest_booking": True,
        "account_required": False,
        "phone": shop["telephone"],
        "party": [_count(info.get("restaurant_min_seats")), _count(info.get("restaurant_max_seats"))],
        "deposit_enabled": bool(info.get("deposit_enabled")),
        "match": {"by": by, "name": shop["name"], "address": shop["address"], "phone": shop["telephone"]},
        "checked_at": _utc_now_iso(),
    }
    key = info.get("key")
    date_str = getattr(args, "date", None)
    people = getattr(args, "people", 2) or 2
    wanted = getattr(args, "time", None)
    if not key or not date_str:
        return answer
    least, most = answer["party"]
    if (least and people < least) or (most and people > most):
        return {**answer, "state": "unsupported_party"}
    year, month, day = (int(part) for part in date_str.split("-"))
    buckets = days(key, year, month, people, get_json=get_json).get("days")
    # One list per day from the 1st, and one more at the end. Another shape says nothing about the day.
    if not isinstance(buckets, list) or len(buckets) < 28 or len(buckets) < day or not isinstance(buckets[day - 1], list):
        raise ValueError("Toreta sent its days in an unknown format")
    day_slots = buckets[day - 1]
    free: list[dict] = []
    for slot in day_slots:
        if not isinstance(slot, dict):
            continue
        t = _format_start_time(slot.get("start_time"))
        if t:
            free.append({"time": t, "label": slot.get("label"), "start_time": slot.get("start_time"),
                         "deposit_accepted": bool(slot.get("deposit_accepted")), "form_url": answer["form_url"]})
    if not free:
        return {**answer, "state": "not_bookable_that_day", "slots": []}  # closed and full look the same
    times = {s["time"] for s in free}
    state = "exact_available" if wanted in times else ("nearby_available" if wanted else "day_available")
    return {**answer, "state": state, "slots": free}


# Documented write endpoints (not called automatically; require CSRF token + user approval).
WRITE_ENDPOINTS = {
    "create_temp": f"{API_BASE}/temporary_web_reservations.json",
    "customer_info": f"{API_BASE}/temporary_web_reservations/{{id}}/customer_informations.json",
    "deposit": f"{API_BASE}/temporary_web_reservations/{{id}}/deposits.json",
    "commit": f"{API_BASE}/temporary_web_reservations/{{id}}/commit.json",
    "release": f"{API_BASE}/temporary_web_reservations/{{id}}.json",
}
