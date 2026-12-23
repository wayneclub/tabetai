"""Tabetai workspace."""

import argparse
import json
import os



# ---------- favorites (stored only in the user's own Muse, never uploaded) ----------
def _default_data_file(new_name, legacy_name):
    new = os.path.expanduser(f"~/workspace/{new_name}")
    legacy = os.path.expanduser(f"~/workspace/{legacy_name}")
    # Renamed from tabemasu: keep reading existing local data in place.
    return new if os.path.exists(new) or not os.path.exists(legacy) else legacy


FAV_DEFAULT = _default_data_file("tabetai-favorites.json", "tabemasu-favorites.json")


def _load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f: data = json.load(f)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ValueError(f"corrupt data file {path}: fix or delete it; nothing was overwritten")
        if not isinstance(data, dict): raise ValueError(f"corrupt data file {path}: expected a JSON object")
        for k, v in default.items(): data.setdefault(k, v)
        return data
    return dict(default)


def _fav_load(path):
    return _load_json(path, {"favorites": []})


def _remove_unique(items, index, name, kind):
    """Remove by index, or by name only when it matches exactly one entry.

    Substring removal used to delete every entry containing the text, so
    removing one favorite could silently wipe several same-named branches.
    """
    if index:
        if not 1 <= index <= len(items):
            raise ValueError(f"no {kind} at index {index} (have {len(items)})")
        return [items.pop(index - 1)]
    if name:
        exact = [x for x in items if (x.get("name") or "") == name]
        hits = exact or [x for x in items if name in (x.get("name") or "")]
        if not hits:
            raise ValueError(f"no {kind} matching {name!r}; nothing removed")
        if len(hits) > 1:
            names = ", ".join(repr(x.get("name")) for x in hits)
            raise ValueError(f"{name!r} matches {len(hits)} {kind}s ({names}); "
                             "remove by --index instead; nothing removed")
        items.remove(hits[0]); return hits
    raise ValueError(f"remove needs --index or --name")


def _fav_save(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)  # atomic: a crash never truncates the only copy


def favorite(args, *, render_favorites):
    """Favorites: add by rank from a recommend summary; list; remove by name or
    index; compare builds a fixed-template comparison card HTML + compact JSON.
    Data lives only in the user's workspace."""
    path = args.file or FAV_DEFAULT
    data = _fav_load(path); favs = data["favorites"]
    if args.fav_cmd == "add":
        with open(args.summary, encoding="utf-8") as f: summary = json.load(f)
        r = next((x for x in (summary.get("restaurants") or []) + (summary.get("more_restaurants") or []) if x.get("rank") == args.rank), None)
        if not r: raise ValueError(f"no rank {args.rank} in summary")
        if not r.get("url") or not r.get("name"):
            raise ValueError("summary entry has no name/url; cannot favorite it")
        entry = dict(r)  # shared restaurant-record schema, stored whole, never rewritten
        entry["query"] = summary.get("query")
        favs[:] = [x for x in favs if x.get("url") != entry["url"]] + [entry]
        _fav_save(path, data)
        return {"added": entry["name"], "count": len(favs), "file": path}
    if args.fav_cmd == "list":
        return {"count": len(favs), "favorites": [
            {"index": i + 1, "name": x.get("name"), "rating": x.get("rating"),
             "price_jpy": x.get("price_jpy"), "url": x.get("url")} for i, x in enumerate(favs)]}
    if args.fav_cmd == "remove":
        removed = _remove_unique(favs, args.index, args.name, "favorite")
        _fav_save(path, data)
        return {"removed": len(removed),
                "removed_names": [x.get("name") for x in removed], "count": len(favs)}
    if args.fav_cmd == "compare":
        if not favs: raise ValueError("no favorites yet")
        os.makedirs(args.out_dir, exist_ok=True)
        html = render_favorites(args, favs)
        cpath = os.path.join(args.out_dir, "favorites-compare.html")
        with open(cpath, "w", encoding="utf-8") as f: f.write(html)
        return {"count": len(favs), "compare_html": cpath,
                "favorites": [{"name": x.get("name"), "rating": x.get("rating"),
                               "price_jpy": x.get("price_jpy")} for x in favs]}
    raise ValueError("favorite needs add/list/remove/compare")


# ---------- waitlist (watch for seats, then book; stored only in the user's Muse) ----------
WAIT_DEFAULT = _default_data_file("tabetai-waitlist.json", "tabemasu-waitlist.json")


def _wait_load(path):
    return _load_json(path, {"waitlist": []})


def waitlist(args, *, check_availability, check_also=None, describe_failure=lambda error: {"error": str(error)}):
    """Seat watchlist: add/list/check/remove. check reports availability over
    plain HTTP and never books by itself; waitlist consent is upfront
    auto-book authorization, so when seats open the agent books immediately
    without re-confirming, then notifies the user (FLOW State 9)."""
    path = args.file or WAIT_DEFAULT
    data = _wait_load(path); items = data["waitlist"]
    if args.wait_cmd == "add":
        entry = {"name": args.name, "url": args.url, "area": args.area,
                 "provider": getattr(args, "provider", None),
                 "also": getattr(args, "also", None),
                 "date": args.date, "time": args.time, "people": args.people,
                 "plan": args.plan or "seat_only", "booking_plan_default": "seat_only", "note": args.note, "status": "watching"}
        items[:] = [x for x in items if not (entry["url"] and x.get("url")==entry["url"] and x.get("date")==entry["date"] and x.get("time")==entry["time"])] + [entry]
        _fav_save(path, data)
        return {"added": entry, "count": len(items), "file": path}
    if args.wait_cmd == "list":
        from datetime import datetime
        from zoneinfo import ZoneInfo
        today = datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
        for x in items:
            if (x.get("date") or "") < today: x["status"] = "expired"
        return {"count": len(items), "waitlist": items}
    if args.wait_cmd == "remove":
        removed = _remove_unique(items, args.index, args.name, "waitlist entry")
        _fav_save(path, data)
        return {"removed": len(removed),
                "removed_names": [x.get("name") for x in removed], "count": len(items)}
    if args.wait_cmd == "check":
        results = []
        from datetime import datetime
        from zoneinfo import ZoneInfo
        today = datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
        for i, x in enumerate(items, 1):
            if args.index and i != args.index: continue
            if (x.get("date") or "") < today:
                x["status"] = "expired"
                results.append({"index": i, "name": x.get("name"), "date": x["date"],
                                "time": x.get("time"), "people": x.get("people"),
                                "available": False, "availability_status": "expired",
                                "availability_reason": "date has passed in Japan time",
                                "booking_url": None, "action": "expired_remove_watch"})
                continue
            try:
                if x.get("also") == "all" and check_also is not None:
                    compared = check_also(x, args.locale)
                    avail = compared.get("available_providers") or []
                    first_p = avail[0] if avail else None
                    first_info = (compared.get("providers") or {}).get(first_p) if first_p else None
                    r = {
                        "available": bool(avail),
                        "availability_status": "available" if avail else "unavailable",
                        "availability_reason": None if avail else "slots_not_listed",
                        "booking_url": (first_info or {}).get("form_url") or x.get("url"),
                        "available_providers": avail,
                    }
                else:
                    r = check_availability(argparse.Namespace(
                        name=x.get("name"), url=x.get("url"), id=None,
                        area=x.get("area"), provider=x.get("provider"),
                        date=x["date"], time=x.get("time"),
                        people=x.get("people") or 2, locale=args.locale))
            except OSError as error:  # one provider's failure must not stop the other watches
                r = {"available": False, "availability_status": "unknown",
                     "availability_reason": "provider_error", "limited": describe_failure(error)}
            x["last_checked_available"] = r["available"]
            x["last_checked_status"] = r["availability_status"]
            results.append({"index": i, "name": x.get("name"), "date": x["date"],
                            "time": x.get("time"), "people": x.get("people"),
                            "provider": x.get("provider"),
                            **({"available_providers": r["available_providers"]} if r.get("available_providers") else {}),
                            "available": r["available"], "availability_status": r["availability_status"],
                            "availability_reason": r["availability_reason"], "booking_url": r.get("booking_url"),
                            "action": "book_immediately_then_notify" if r["available"] else "keep_watching"})
            if r.get("limited"):
                results[-1]["limited"] = r["limited"]
        _fav_save(path, data)
        return {"checked": len(results), "results": results,
                "note": "Availability only — this check never books. Under the "
                        "user's upfront waitlist authorization, book immediately "
                        "when available:true without re-confirming, then notify; "
                        "close the watch with waitlist remove after "
                        "booking/expiry."}
    raise ValueError("waitlist needs add/list/check/remove")


# ---------- bookings (local record list; never uploaded) ----------
# Wayne approved 2026-12-22: keep a local booking list so the agent can
# check duplicates/cancellation deadlines and remind the user the day
# before. This is the user's private itinerary: it lives only in their
# own workspace (~/workspace/tabetai-bookings.json), is gitignored, and
# must never be pushed, shared, or copied into fixtures/examples.
BOOKINGS_DEFAULT = _default_data_file("tabetai-bookings.json",
                                      "tabemasu-bookings.json")
BOOKING_STATUSES = ("confirmed", "cancelled", "completed", "no_show")


def _bookings_load(path):
    return _load_json(path, {"bookings": []})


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
        # Calendar sync state (local record only, never uploaded):
        # calendar_added is true only when the agent itself created the
        # event in the paired-device calendar -- the only calendar
        # path (no .ics/Google/subscription fallback, Wayne 2026-12-22).
        # calendar_source: "device" | None.
        # calendar_id/calendar_name identify which calendar holds it.
        # The device event_id is deliberately NOT stored: device
        # event ids are session-only ("never persist them"), so
        # change/cancel re-find the event via calendar.search
        # (restaurant name + date, booking number in notes).
        "calendar_added": bool(b.get("calendar_added"))
            and b.get("calendar_source") in ("device", None),
        "calendar_source": "device" if b.get("calendar_source") == "device"
            else None,
        "calendar_name": b.get("calendar_name"),
        "calendar_id": b.get("calendar_id"),
    }
    if not entry["name"] or not entry["date"]:
        raise ValueError("booking record needs at least name and date "
                         "(YYYY-MM-DD); nothing was saved")
    _date.fromisoformat(entry["date"])  # raises on a non-calendar date
    if entry["status"] not in BOOKING_STATUSES:
        raise ValueError(f"status must be one of {BOOKING_STATUSES}")
    if entry["people"] is not None and not 1 <= entry["people"] <= 100:
        raise ValueError("people must be between 1 and 100")
    return entry


def _annotate_booking(entry, index, today):
    from datetime import date as _date, timedelta
    visit = _date.fromisoformat(entry["date"])
    remind_on = visit - timedelta(days=1)
    out = dict(entry)
    out.update({
        "index": index,
        "days_until": (visit - today).days,
        "reminder": {
            "day_before": bool(entry.get("reminder_day_before", True)),
            "remind_on_jst": remind_on.isoformat(),
            "due": bool(entry.get("status") == "confirmed"
                        and entry.get("reminder_day_before", True)
                        and remind_on <= today <= visit
                        and not entry.get("reminder_sent_on")),
            "sent_on": entry.get("reminder_sent_on"),
        },
    })
    return out


def _find_booking(items, index, booking_number, name=None):
    if index:
        if not 1 <= index <= len(items):
            raise ValueError(f"no booking at index {index} (have {len(items)})")
        return index - 1
    if booking_number:
        hits = [i for i, x in enumerate(items)
                if x.get("booking_number") == booking_number]
        if len(hits) != 1:
            raise ValueError(f"booking number matches {len(hits)} records; "
                             "use --index; nothing changed")
        return hits[0]
    if name:
        removed = _remove_unique(list(items), None, name, "booking")
        return items.index(removed[0])
    raise ValueError("needs --index or --booking-number")


def bookings(args, today=None):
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
    data = _bookings_load(path); items = data["bookings"]
    today = today or _today_jp()
    note = ("Local record only (user's own Muse, never uploaded). "
            "Day-before reminder is on by default; schedule it when the "
            "booking succeeds and re-check with `bookings reminders`.")
    if args.bookings_cmd == "add":
        source = {}
        if getattr(args, "booking_json", None):
            with open(args.booking_json, encoding="utf-8") as f:
                source = json.load(f)
        entry = _booking_entry(source, {
            "name": getattr(args, "name", None), "url": getattr(args, "url", None),
            "date": getattr(args, "date", None), "time": getattr(args, "time", None),
            "people": getattr(args, "people", None),
            "booking_number": getattr(args, "booking_number", None),
            "status": getattr(args, "status", None)})
        # Same booking number (or same restaurant/date/time) updates in
        # place instead of duplicating the local record.
        pos = next((i for i, x in enumerate(items)
                    if (entry["booking_number"]
                        and x.get("booking_number") == entry["booking_number"])
                    or (x.get("name") == entry["name"]
                        and x.get("date") == entry["date"]
                        and x.get("time") == entry["time"])), None)
        if pos is None:
            items.append(entry); pos = len(items) - 1; action = "added"
        else:
            # Re-adding the same booking must not lose (or duplicate)
            # the calendar event already created for it.
            if items[pos].get("calendar_added") and not entry["calendar_added"]:
                for k in ("calendar_added", "calendar_source",
                          "calendar_name", "calendar_id"):
                    entry[k] = items[pos].get(k)
            if items[pos].get("date") != entry["date"] or \
                    items[pos].get("time") != entry["time"]:
                entry["reminder_sent_on"] = None
            items[pos] = entry; action = "updated"
        items.sort(key=lambda x: (x["date"], x.get("time") or ""))
        _fav_save(path, data)
        pos = items.index(entry)
        return {action: _annotate_booking(entry, pos + 1, today),
                "count": len(items), "file": path, "note": note}
    if args.bookings_cmd == "list":
        rows = [_annotate_booking(x, i + 1, today) for i, x in enumerate(items)]
        if getattr(args, "upcoming", False):
            rows = [r for r in rows if r["days_until"] >= 0
                    and r["status"] == "confirmed"]
        return {"count": len(rows), "bookings": rows, "file": path, "note": note}
    if args.bookings_cmd == "reminders":
        within = getattr(args, "within_days", 0) or 0
        due = []
        for i, x in enumerate(items):
            row = _annotate_booking(x, i + 1, today)
            remind_on = today.fromisoformat(row["reminder"]["remind_on_jst"])
            if (x.get("status") == "confirmed"
                    and x.get("reminder_day_before", True)
                    and row["days_until"] >= 0
                    and remind_on <= today + timedelta(days=within)
                    and (not x.get("reminder_sent_on")
                         or getattr(args, "include_sent", False))):
                row["reminder"]["due_now"] = remind_on <= today
                due.append(row)
                if getattr(args, "mark", False) and remind_on <= today:
                    x["reminder_sent_on"] = today.isoformat()
                    row["reminder"]["sent_on"] = today.isoformat()
                    row["reminder"]["due"] = False
        if getattr(args, "mark", False):
            _fav_save(path, data)
        return {"count": len(due), "reminders": due, "today_jst": today.isoformat(),
                "note": "Remind proactively (restaurant, Japan date/time, "
                        "party, cancellation deadline, arrive 10 minutes "
                        "early, watch email/phone for restaurant-side "
                        "changes); then mark sent so it is not repeated."}
    if args.bookings_cmd == "update":
        pos = _find_booking(items, getattr(args, "index", None),
                            getattr(args, "booking_number", None))
        source = dict(items[pos])
        if getattr(args, "booking_json", None):
            with open(args.booking_json, encoding="utf-8") as f:
                source.update(json.load(f))
        entry = _booking_entry(source, {
            "date": getattr(args, "date", None), "time": getattr(args, "time", None),
            "people": getattr(args, "people", None),
            "status": getattr(args, "status", None)})
        if entry["date"] != items[pos].get("date") or \
                entry["time"] != items[pos].get("time"):
            entry["reminder_sent_on"] = None  # new slot, new day-before reminder
        else:
            entry["reminder_sent_on"] = items[pos].get("reminder_sent_on")
        items[pos] = entry
        items.sort(key=lambda x: (x["date"], x.get("time") or ""))
        _fav_save(path, data)
        return {"updated": _annotate_booking(entry, items.index(entry) + 1, today),
                "count": len(items), "file": path, "note": note}
    if args.bookings_cmd == "remove":
        pos = _find_booking(items, getattr(args, "index", None),
                            getattr(args, "booking_number", None),
                            getattr(args, "name", None))
        removed = items.pop(pos)
        _fav_save(path, data)
        return {"removed": removed, "count": len(items)}
    raise ValueError("bookings needs add/list/reminders/update/remove")
