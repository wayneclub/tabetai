"""Local bookings workflow."""

import json

from tabetai.storage.workspace import data_file, load_json, save_json

from .selection import _remove_unique

BOOKINGS_DEFAULT = data_file("tabetai-bookings.json", "tabemasu-bookings.json")
BOOKING_STATUSES = ("requested", "confirmed", "cancelled", "completed", "no_show")


def _bookings_load(path):
    return load_json(path, {"bookings": []})


def _today_jp():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo("Asia/Tokyo")).date()


def _booking_entry(source, overrides=None):
    """Normalize a success-card booking dict (+ explicit overrides)."""
    import re
    from datetime import date as _date

    b = dict(source or {})
    for k, v in (overrides or {}).items():
        if v is not None:
            b[k] = v
    when = str(b.get("datetime") or "")
    m = re.search(r"(\d{4}-\d{2}-\d{2})", when)
    visit_date = b.get("date") or b.get("visit_date") or (m.group(1) if m else None)
    m = re.search(r"(\d{1,2}:\d{2})", str(b.get("visit_time") or when))
    visit_time = b.get("time") or (m.group(1) if m else None)
    if visit_time:
        hh, mm = visit_time.split(":")
        visit_time = f"{int(hh):02d}:{mm}"
    people = b.get("people") or b.get("party_size")
    if people is None:
        m = re.match(r"\s*(\d+)", str(b.get("party_seat") or ""))
        people = int(m.group(1)) if m else None
    entry = {
        "booking_number": b.get("booking_number"),
        "name": b.get("name"),
        "url": b.get("url"),
        "provider": b.get("provider"),
        "provider_id": b.get("provider_id"),
        "date": visit_date,
        "time": visit_time,
        "people": int(people) if people else None,
        "plan": b.get("plan") or b.get("course") or "seat_only",
        "total": b.get("total"),
        "cancellation": b.get("cancellation"),
        "cancellation_deadline": b.get("cancellation_deadline"),
        "change_policy": b.get("change_policy"),
        "phone": b.get("phone"),
        "address": b.get("address"),
        "guest": bool(b.get("guest")),
        "v_points_redeemed": b.get("v_points_redeemed"),
        "v_points_earned": b.get("v_points_earned"),
        "status": b.get("status") or "confirmed",
        # Day-before proactive reminder is on by default (Wayne, 2026-12-22);
        # only an explicit opt-out turns it off.
        "reminder_day_before": b.get("reminder_day_before") is not False,
        "reminder_sent_on": b.get("reminder_sent_on"),
    }
    if not entry["name"] or not entry["date"]:
        raise ValueError("booking record needs at least name and date (YYYY-MM-DD); nothing was saved")
    _date.fromisoformat(entry["date"])  # raises on a non-calendar date
    if entry["status"] not in BOOKING_STATUSES:
        raise ValueError(f"status must be one of {BOOKING_STATUSES}")
    if entry["people"] is not None and not 1 <= entry["people"] <= 100:
        raise ValueError("people must be between 1 and 100")
    return entry


def _same_booking(new, old):
    """One number, or one place and time, on one platform. Two platforms can hold two bookings."""
    if new.get("provider") and old.get("provider") and new["provider"] != old["provider"]:
        return False
    if new["booking_number"] and old.get("booking_number") == new["booking_number"]:
        return True
    return all(old.get(key) == new[key] for key in ("name", "date", "time"))


def _annotate_booking(entry, index, today):
    from datetime import date as _date
    from datetime import timedelta

    visit = _date.fromisoformat(entry["date"])
    remind_on = visit - timedelta(days=1)
    out = {
        k: v for k, v in entry.items() if not k.startswith("calendar_") and k not in ("event_id", "calendar")
    }
    out.update(
        {
            "index": index,
            "days_until": (visit - today).days,
            "reminder": {
                "day_before": bool(entry.get("reminder_day_before", True)),
                "remind_on_jst": remind_on.isoformat(),
                "due": bool(
                    entry.get("status") == "confirmed"
                    and entry.get("reminder_day_before", True)
                    and remind_on <= today <= visit
                    and not entry.get("reminder_sent_on")
                ),
                "sent_on": entry.get("reminder_sent_on"),
            },
        }
    )
    return out


def _find_booking(items, index, booking_number, name=None):
    if index:
        if not 1 <= index <= len(items):
            raise ValueError(f"no booking at index {index} (have {len(items)})")
        return index - 1
    if booking_number:
        hits = [i for i, x in enumerate(items) if x.get("booking_number") == booking_number]
        if len(hits) != 1:
            raise ValueError(f"booking number matches {len(hits)} records; use --index; nothing changed")
        return hits[0]
    if name:
        removed = _remove_unique(list(items), None, name, "booking")
        return items.index(removed[0])
    raise ValueError("needs --index or --booking-number")


def bookings(args, today=None, owner=None):
    """Local booking records: add/list/reminders/update/remove.

    `reminders` returns confirmed bookings whose day-before reminder is
    due (Japan time), including same-day bookings made after the
    reminder date; --within-days N also returns reminders due within N
    days so a schedule can be set ahead. --mark records that the
    reminder was sent, so it is not repeated. Nothing here uploads,
    books, or contacts Tabelog.
    """
    from datetime import timedelta

    path = args.file or BOOKINGS_DEFAULT
    data = _bookings_load(path)
    items = data["bookings"]
    today = today or _today_jp()
    note = (
        "Local record only (user's own Muse, never uploaded). "
        "Day-before reminder is on by default; schedule it when the "
        "booking succeeds and re-check with `bookings reminders`."
    )
    if args.bookings_cmd == "add":
        source = {}
        if getattr(args, "booking_json", None):
            with open(args.booking_json, encoding="utf-8") as f:
                source = json.load(f)
        if owner and not source.get("provider"):
            source["provider"] = owner(getattr(args, "url", None) or source.get("url"))
        entry = _booking_entry(
            source,
            {
                "name": getattr(args, "name", None),
                "url": getattr(args, "url", None),
                "date": getattr(args, "date", None),
                "time": getattr(args, "time", None),
                "people": getattr(args, "people", None),
                "booking_number": getattr(args, "booking_number", None),
                "status": getattr(args, "status", None),
            },
        )
        # Same booking number (or same restaurant/date/time) updates in
        # place instead of duplicating the local record.
        pos = next(
            (i for i, x in enumerate(items) if _same_booking(entry, x)),
            None,
        )
        if pos is None:
            items.append(entry)
            pos = len(items) - 1
            action = "added"
        else:
            if items[pos].get("date") != entry["date"] or items[pos].get("time") != entry["time"]:
                entry["reminder_sent_on"] = None
            items[pos] = entry
            action = "updated"
        items.sort(key=lambda x: (x["date"], x.get("time") or ""))
        save_json(path, data)
        pos = items.index(entry)
        return {
            action: _annotate_booking(entry, pos + 1, today),
            "count": len(items),
            "file": path,
            "note": note,
        }
    if args.bookings_cmd == "list":
        rows = [_annotate_booking(x, i + 1, today) for i, x in enumerate(items)]
        if getattr(args, "upcoming", False):
            rows = [r for r in rows if r["days_until"] >= 0 and r["status"] in ("requested", "confirmed")]
        return {"count": len(rows), "bookings": rows, "file": path, "note": note}
    if args.bookings_cmd == "reminders":
        within = getattr(args, "within_days", 0) or 0
        due, waiting = [], []
        for i, x in enumerate(items):
            row = _annotate_booking(x, i + 1, today)
            remind_on = today.fromisoformat(row["reminder"]["remind_on_jst"])
            if x.get("status") == "requested" and row["days_until"] >= 0:
                waiting.append(row)
            if (
                x.get("status") == "confirmed"
                and x.get("reminder_day_before", True)
                and row["days_until"] >= 0
                and remind_on <= today + timedelta(days=within)
                and (not x.get("reminder_sent_on") or getattr(args, "include_sent", False))
            ):
                row["reminder"]["due_now"] = remind_on <= today
                due.append(row)
                if getattr(args, "mark", False) and remind_on <= today:
                    x["reminder_sent_on"] = today.isoformat()
                    row["reminder"]["sent_on"] = today.isoformat()
                    row["reminder"]["due"] = False
        if getattr(args, "mark", False):
            save_json(path, data)
        return {
            "count": len(due),
            "reminders": due,
            "waiting": waiting,
            "today_jst": today.isoformat(),
            "note": "Remind proactively (restaurant, Japan date/time, "
            "party, cancellation deadline, arrive 10 minutes "
            "early, watch email/phone for restaurant-side "
            "changes); then mark sent so it is not repeated.",
        }
    if args.bookings_cmd == "update":
        pos = _find_booking(items, getattr(args, "index", None), getattr(args, "booking_number", None))
        source = dict(items[pos])
        if getattr(args, "booking_json", None):
            with open(args.booking_json, encoding="utf-8") as f:
                new = json.load(f)
            if new.get("url") and not new.get("provider"):  # the old platform does not hold the new booking
                new = {"provider_id": None, **new, "provider": owner(new["url"]) if owner else None}
            source.update(new)
        entry = _booking_entry(
            source,
            {
                "date": getattr(args, "date", None),
                "time": getattr(args, "time", None),
                "people": getattr(args, "people", None),
                "status": getattr(args, "status", None),
            },
        )
        if entry["date"] != items[pos].get("date") or entry["time"] != items[pos].get("time"):
            entry["reminder_sent_on"] = None  # new slot, new day-before reminder
        else:
            entry["reminder_sent_on"] = items[pos].get("reminder_sent_on")
        items[pos] = entry
        items.sort(key=lambda x: (x["date"], x.get("time") or ""))
        save_json(path, data)
        return {
            "updated": _annotate_booking(entry, items.index(entry) + 1, today),
            "count": len(items),
            "file": path,
            "note": note,
        }
    if args.bookings_cmd == "remove":
        pos = _find_booking(
            items,
            getattr(args, "index", None),
            getattr(args, "booking_number", None),
            getattr(args, "name", None),
        )
        removed = items.pop(pos)
        save_json(path, data)
        return {"removed": removed, "count": len(items)}
    raise ValueError("bookings needs add/list/reminders/update/remove")
