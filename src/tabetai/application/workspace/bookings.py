"""Local bookings workflow."""

import hashlib
import json
import secrets

from tabetai.domain.booking_record import (
    cleared,
    entry,
    given,
    identity,
    maybe_same,
    number,
    repeated,
    same_booking,
    with_reminder,
)
from tabetai.domain.local_day import HOME_ZONE, today_in
from tabetai.storage.workspace import data_file, load_json, locked, save_json

from .selection import _remove_unique

BOOKINGS_DEFAULT = data_file("tabetai-bookings.json", "tabemasu-bookings.json")


def _bookings_load(path):
    """The records, each with an id, and how many had none. Without a save, the next read gives the same ids."""
    data = load_json(path, {"bookings": []})
    unnamed, seen = sum(not row.get("record_id") for row in data["bookings"]), {}
    for row in data["bookings"]:
        if not row.get("record_id"):
            text = json.dumps(row, sort_keys=True, ensure_ascii=False)
            seen[text] = seen.get(text, 0) + 1
            row["record_id"] = "b-" + hashlib.sha256(f"{text}{seen[text]}".encode()).hexdigest()[:12]
        row.setdefault("version", 1)
    return data, unnamed


def _known(row, owner):
    """The record with the platform its page belongs to, for one saved before platforms were."""
    return {**row, "provider": row.get("provider") or (owner(row.get("url")) if owner else None)}


def _stored(row, old=None, replaced=None):
    """The record to save. Its id never changes, and its version changes with its content."""
    kept = {"record_id": old["record_id"], "version": old["version"]} if old else {
        "record_id": "b-" + secrets.token_hex(6), "version": 1}
    replaced = replaced if replaced is not None else (old or {}).get("replaced") or []
    if old and any(old.get(key) != value for key, value in row.items() if key != "reminder_sent_on"):
        kept["version"] += 1
    return {**kept, **row, **({"replaced": replaced} if replaced else {})}


def _save(path, data):
    data["bookings"].sort(key=lambda x: (x["date"], x.get("time") or ""))
    save_json(path, data)


def _today_jp():
    return today_in(HOME_ZONE)


def _annotate_booking(entry, index, today):
    from datetime import date as _date
    from datetime import timedelta

    visit = _date.fromisoformat(entry["date"])
    remind_on = visit - timedelta(days=1)
    out = {
        k: v for k, v in entry.items() if not k.startswith("calendar_") and k not in ("event_id", "calendar", "replaced")
    }
    out.update(
        {
            "index": index,
            "days_until": (visit - today).days,
            "reminder": {
                "day_before": bool(entry.get("reminder_day_before", True)),
                "remind_on": remind_on.isoformat(),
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


def _options(args, *names):
    return {name: getattr(args, name) for name in names if getattr(args, name, None) is not None}


def _position(items, row):
    return next(i for i, x in enumerate(items) if x["record_id"] == row["record_id"])


def _find_booking(items, args):
    """The position of the one record meant. A record that changed since the user saw it is not that record."""
    wanted, index = getattr(args, "id", None), getattr(args, "index", None)
    booking_number, name = getattr(args, "booking_number", None), getattr(args, "name", None)
    if wanted:
        pos = _by_id(items, wanted)
        if index is not None or (booking_number and number(items[pos].get("booking_number")) != number(booking_number)):
            raise ValueError("conflicting booking selectors; nothing changed")
    elif index:
        if not 1 <= index <= len(items):
            raise ValueError(f"no booking at index {index} (have {len(items)})")
        row = items[index - 1]
        raise ValueError(f"positions move when bookings change; index {index} is now {row['name']!r} on {row['date']}. "
                         f"If that is the one, use --id {row['record_id']}; nothing changed")
    elif booking_number:
        hits = [i for i, x in enumerate(items) if number(x.get("booking_number")) == number(booking_number)]
        if len(hits) != 1:
            raise ValueError(f"booking number matches {len(hits)} records; use --id; nothing changed")
        pos = hits[0]
    elif name and args.bookings_cmd == "remove":
        pos = _position(items, _remove_unique(list(items), None, name, "booking")[0])
    else:
        raise ValueError("needs --id or --booking-number")
    seen = getattr(args, "version", None)
    if seen is not None and seen != items[pos]["version"]:
        raise ValueError(f"this booking changed since it was shown (version {seen}, now {items[pos]['version']}); "
                         "list it again and ask the user before repeating the change; nothing changed")
    return pos


def _by_id(items, wanted):
    matches = [i for i, x in enumerate(items) if x["record_id"] == wanted]
    if len(matches) > 1:
        raise ValueError("duplicate record id; nothing changed")
    pos = matches[0] if matches else None
    if pos is None:
        raise ValueError(f"no booking with id {wanted}; nothing changed")
    return pos


def bookings(args, today=None, owner=None, zone=None):
    """Local booking records: add/list/reminders/update/remove/check.

    `reminders` returns confirmed bookings whose day-before reminder is
    due (at the restaurant), including same-day bookings made after the
    reminder date; --within-days N also returns reminders due within N
    days so a schedule can be set ahead. --mark records that the
    reminder was sent, so it is not repeated. Nothing here uploads,
    books, or contacts Tabelog.
    """
    path = args.file or BOOKINGS_DEFAULT

    def day_at(row):
        return today or (today_in(zone(row)) if zone else _today_jp())

    if args.bookings_cmd in ("list", "check") or args.bookings_cmd == "reminders" and not getattr(args, "mark", False):
        return _run(args, path, day_at, owner)
    with locked(path):
        return _run(args, path, day_at, owner)


def _run(args, path, day_at, owner):
    from datetime import timedelta

    data, unnamed = _bookings_load(path)
    items = data["bookings"]
    known = [_known(x, owner) for x in items]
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
        receipt_url = getattr(args, "url", None) or source.get("url")
        if owner and receipt_url and source.get("provider") and owner(receipt_url) not in (None, source["provider"]):
            raise ValueError("receipt provider conflicts with its URL; nothing changed")
        if owner and not source.get("provider"):
            source["provider"] = owner(getattr(args, "url", None) or source.get("url"))
        new = given({**source, **_options(args, "name", "url", "date", "time", "people", "booking_number", "status")})
        row = entry(new)
        pos = next((i for i, x in enumerate(known) if same_booking(row, x)), None)
        past = next((i for i, x in enumerate(items) if identity(row) in map(identity, x.get("replaced") or [])), None)
        if pos is None and past is not None:
            return {
                "unchanged": _annotate_booking(items[past], past + 1, day_at(items[past])),
                "count": len(items),
                "file": path,
                "note": "This number was replaced by the one shown. Nothing was saved.",
            }
        if pos is None:
            differs, doubts = [], [x["record_id"] for x in known if any(maybe_same(row, y) for y in (x, *(x.get("replaced") or [])))]
            saved, action = _stored(row), "added"
            items.append(saved)
        else:
            doubts = []
            row, differs = repeated(known[pos], new)
            saved, action = _stored(row, items[pos]), "updated"
            items[pos] = saved
        _save(path, data)
        return {
            action: _annotate_booking(saved, _position(items, saved) + 1, day_at(saved)),
            **({"possible_duplicates": doubts} if doubts else {}),
            **({"not_changed": differs, "next_step": "The saved record says otherwise. If the receipt is newer, use "
                f"update --id {saved['record_id']}."} if differs else {}),
            "count": len(items),
            "file": path,
            "note": f"{note} Ask the user whether possible_duplicates are this same booking; both were kept." if doubts else note,
        }
    if args.bookings_cmd == "list":
        rows = [_annotate_booking(x, i + 1, day_at(x)) for i, x in enumerate(items)]
        if getattr(args, "upcoming", False):
            rows = [r for r in rows if r["days_until"] >= 0 and r["status"] in ("requested", "confirmed")]
        return {"count": len(rows), "bookings": rows, "file": path, "note": note}
    if args.bookings_cmd == "check":
        pairs = [[a["record_id"], b["record_id"]] for i, a in enumerate(known) for b in known[i + 1:]
                 if maybe_same(a, b) or same_booking(a, b)]
        return {
            "count": len(items),
            "without_id": unnamed,
            "possible_duplicates": pairs,
            "file": path,
            "note": "Nothing was written. The next change saves the missing ids. Ask the user about each pair.",
        }
    if args.bookings_cmd == "reminders":
        within = getattr(args, "within_days", 0) or 0
        chosen = getattr(args, "ids", None)
        for wanted in chosen or []:
            _by_id(items, wanted)
        due, waiting = [], []
        for i, x in enumerate(items):
            if chosen and x["record_id"] not in chosen:
                continue
            today = day_at(x)
            row = _annotate_booking(x, i + 1, today)
            remind_on = today.fromisoformat(row["reminder"]["remind_on"])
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
            "today_jst": day_at({}).isoformat(),
            "note": "Remind proactively (restaurant, date and local time, "
            "party, cancellation deadline, arrive 10 minutes "
            "early, watch email/phone for restaurant-side "
            "changes); then mark sent so it is not repeated.",
        }
    if args.bookings_cmd == "update":
        pos = _find_booking(items, args)
        old, source = known[pos], {}
        if getattr(args, "booking_json", None):
            with open(args.booking_json, encoding="utf-8") as f:
                source = json.load(f)
            if source.get("record_id") and source["record_id"] != old["record_id"]:
                raise ValueError("receipt targets a different record; nothing changed")
            if source.get("version") is not None and source["version"] != old["version"]:
                raise ValueError("receipt refers to a stale record; nothing changed")
            if owner and source.get("url") and source.get("provider") and owner(source["url"]) not in (None, source["provider"]):
                raise ValueError("receipt provider conflicts with its URL; nothing changed")
            if source.get("url") and not source.get("provider"):  # the old platform does not hold the new booking
                source = {"provider_id": None, **source, "provider": owner(source["url"]) if owner else None}
            if "provider" in source and source["provider"] != old["provider"]:
                source.setdefault("account", None)
        source.update(_options(args, "date", "time", "people", "status"))
        row = with_reminder(old, entry(old, cleared(source), given(source)))
        renamed = identity(old) != identity(row)
        if renamed and identity(row) and any(identity(row) == identity(x) for i, x in enumerate(known) if i != pos):
            raise ValueError("another record already has this booking number; nothing changed")
        replaced = [x for x in old.get("replaced") or [] if identity(x) != identity(row)]
        if renamed and identity(old):
            replaced.append({key: old.get(key) for key in ("provider", "account", "booking_number", "name")})
        saved = items[pos] = _stored(row, old, replaced)
        _save(path, data)
        return {
            "updated": _annotate_booking(saved, _position(items, saved) + 1, day_at(saved)),
            "count": len(items),
            "file": path,
            "note": note,
        }
    if args.bookings_cmd == "remove":
        pos = _find_booking(items, args)
        removed = items.pop(pos)
        save_json(path, data)
        return {"removed": removed, "count": len(items)}
    raise ValueError("bookings needs add/list/reminders/update/remove/check")
