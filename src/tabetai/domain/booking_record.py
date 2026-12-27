"""What one booking record is, when two are the same booking, and what a repeat may change."""

import re
from datetime import date

STATUSES = ("requested", "confirmed", "cancelled", "completed", "no_show")
_TEXT = ("name", "url", "provider", "provider_id", "account", "total", "cancellation", "cancellation_deadline",
         "change_policy", "phone", "address", "v_points_redeemed", "v_points_earned", "status", "reminder_sent_on")
_DEFAULTS = {
    "booking_number": None, "name": None, "url": None, "provider": None, "provider_id": None, "account": None,
    "date": None, "time": None, "people": None, "plan": "seat_only", "total": None, "cancellation": None,
    "cancellation_deadline": None, "change_policy": None, "phone": None, "address": None, "guest": False,
    "v_points_redeemed": None, "v_points_earned": None, "status": "confirmed",
    # The day-before reminder is on unless the user turned it off.
    "reminder_day_before": True, "reminder_sent_on": None,
}


def number(value):
    """A confirmation number as text: one receipt may give 77 and the next "77"."""
    return str(value).strip() or None if value is not None else None


def given(source):
    """The fields a receipt states, under the names a record uses. An absent one says nothing."""
    b = dict(source or {})
    when = str(b.get("datetime") or "")
    day = re.search(r"\d{4}-\d{2}-\d{2}", when)
    clock = re.search(r"\d{1,2}:\d{2}", str(b.get("visit_time") or when))
    party = re.match(r"\s*(\d+)", str(b.get("party_seat") or ""))
    clock = b.get("time") or (clock and clock[0])
    if clock:
        hours, minutes = clock.split(":")
        clock = f"{int(hours):02d}:{minutes}"
    people = b.get("people") or b.get("party_size") or (party and party[1])
    fields = {
        **{key: b.get(key) for key in _TEXT},
        "booking_number": number(b.get("booking_number")),
        "date": b.get("date") or b.get("visit_date") or (day and day[0]),
        "time": clock,
        "people": int(people) if people else None,
        "plan": b.get("plan") or b.get("course"),
        "guest": None if b.get("guest") is None else bool(b["guest"]),
        "reminder_day_before": None if b.get("reminder_day_before") is None else b["reminder_day_before"] is not False,
    }
    return {key: value for key, value in fields.items() if value is not None}


def cleared(source):
    """The fields a correction empties on purpose, with null."""
    return {key: _DEFAULTS[key] for key in _DEFAULTS if key in source and source[key] is None}


def entry(*layers):
    """A whole, valid record. A later layer wins."""
    row = dict(_DEFAULTS)
    for layer in layers:
        row.update({key: layer[key] for key in _DEFAULTS if key in layer})
    if not row["name"] or not row["date"]:
        raise ValueError("booking record needs at least name and date (YYYY-MM-DD); nothing was saved")
    date.fromisoformat(row["date"])  # raises on a non-calendar date
    if row["status"] not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    if row["people"] is not None and not 1 <= row["people"] <= 100:
        raise ValueError("people must be between 1 and 100")
    return row


def identity(row):
    """The confirmation, or None without a number. A number means nothing outside its platform and account."""
    value = number(row.get("booking_number"))
    if not value:
        return None
    provider = row.get("provider")
    # Nobody knows whose number this is, so the restaurant has to agree too.
    return provider, row.get("account"), value, None if provider else row.get("name")


def _slot(row):
    return row.get("name"), row.get("date"), row.get("time")


def same_booking(new, old):
    """Proven to be one booking: one confirmation, or a request without a number sent in twice."""
    if identity(new) or identity(old):
        return identity(new) == identity(old)
    keys = [key for key in _DEFAULTS if key != "reminder_sent_on"]
    return all(new.get(key) == old.get(key) for key in keys)


def maybe_same(a, b):
    """Not proven either way, because one side leaves out its platform, account or number."""
    if same_booking(a, b):
        return False
    if any(a.get(key) and b.get(key) and a[key] != b[key] for key in ("provider", "account")):
        return False
    numbers = number(a.get("booking_number")), number(b.get("booking_number"))
    if all(numbers):
        return numbers[0] == numbers[1]
    return _slot(a) == _slot(b)


def repeated(old, new):
    """The record after its receipt comes in again, and the fields where the two disagree.

    The receipt may be older than a change, so it only fills in blanks and moves a request forward."""
    said = {key: value for key, value in old.items() if key in _DEFAULTS and value != _DEFAULTS[key]}
    order = {"requested": 0, "confirmed": 1}
    # A receipt without a status is of a confirmed booking.
    if order.get(new.get("status", "confirmed"), 2) > order.get(old.get("status"), 2):
        said.pop("status", None)
    elif old.get("status"):
        said["status"] = old["status"]
    row = entry(new, said)
    return with_reminder(old, row), [key for key in new if key != "reminder_sent_on" and row[key] != new[key]]


def with_reminder(old, row):
    """A new day or time needs a new reminder."""
    moved = any(old.get(key) != row[key] for key in ("date", "time"))
    return {**row, "reminder_sent_on": None if moved else old.get("reminder_sent_on")}
