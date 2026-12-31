"""Local waitlist workflow."""

import argparse

from tabetai.domain.local_day import HOME_ZONE, today_in
from tabetai.application.integration.combined import IDENTITY
from tabetai.domain.values import utc_now_iso
from tabetai.domain.venue_data import seats
from tabetai.storage.workspace import data_file, load_json, save_json

from .selection import _remove_unique

# ---------- waitlist (watch for seats, then book; stored only in the user's Muse) ----------
WAIT_DEFAULT = data_file("tabetai-waitlist.json", "tabemasu-waitlist.json")


def _wait_load(path):
    return load_json(path, {"waitlist": []})


def _compared(compared, entry):
    """Seats across platforms. A platform that gave no answer never counts as full."""
    providers = compared.get("providers") or {}
    available = compared.get("available_providers") or []
    unchecked = {}
    answered = False
    for name, result in providers.items():
        state = (result.get("seats") or {}).get("state")
        if result.get("status") == "error":
            unchecked[name] = result.get("state") or "failed"
        elif state in ("unavailable", "nearby_available"):
            answered = True
        elif result.get("status") == "ok" and name not in available and state != "not_open_yet":
            unchecked[name] = state or "not_checked"
    own = (compared.get("official_site") or {}).get("state")
    if own in ("refused", "paused", "failed", "late"):
        unchecked["official_site"] = own
    found = {
        "available": False,
        "booking_url": entry.get("url"),
        **({"unchecked_providers": unchecked} if unchecked else {}),
    }
    waiting = compared.get("not_open_yet") or {}  # a platform may not tell its last day on sale
    if waiting:
        found.update(not_open_yet=waiting, open_until=max(filter(None, waiting.values()), default=None))
    if available:
        # Seats alone are what the user agreed to, so a seller with them comes first.
        available = sorted(available, key=lambda name: bool((providers.get(name) or {}).get("course_required")))
        first = providers.get(available[0]) or {}
        found.update(
            course_required=bool(first.get("course_required")),
            booking_url=first.get("form_url") or entry.get("url"),
            available_providers=available,
        )
        if (compared.get("identity") or {}).get("confirmed", True):
            return {**found, "available": True, "availability_status": "available", "availability_reason": None}
        return {**found, "availability_status": "unknown", "availability_reason": "place_not_confirmed"}
    request = next((c for c in compared.get("choices") or [] if c.get("request")), None)
    if request:  # the restaurant decides, which a watch for open seats did not agree to
        found.update(request=True, booking_url=request.get("form_url") or entry.get("url"))
    asked = [result for result in providers.values() if result.get("status") != "identity_only"]
    if len(asked) < len(providers) and all(result.get("status") == "not_found" for result in asked):
        return {**found, "availability_status": "unsupported", "availability_reason": "no_booking_page_found"}
    if answered:
        return {**found, "availability_status": "unavailable", "availability_reason": "slots_not_listed"}
    failed = any(result.get("status") == "error" for result in providers.values())
    if waiting and not failed and not unchecked:
        return {**found, "availability_status": "not_open_yet", "availability_reason": "after_the_last_day_on_sale"}
    return {
        **found,
        "availability_status": "unknown",
        "availability_reason": "provider_error" if failed else "seats_not_confirmed",
    }


_NEVER_ONLINE = ("walk_in_only", "reservation_policy_excludes_booking", "no_online_booking")


def one_platform(name, checked, entry):
    """The answer of a single platform's booking check, read like a comparison of one."""
    if checked.get("reason") in _NEVER_ONLINE:
        return {"available": False, "availability_status": "unsupported", "availability_reason": checked.get("reason"),
                "booking_url": entry.url}
    started = utc_now_iso()
    seen = seats({"checked_at": started, **checked}, date=entry.date, people=entry.people, time=entry.time, as_of=utc_now_iso())
    free = seen["state"] in (("exact_available",) if entry.time else ("exact_available", "day_available"))
    request = "send_request" in (checked.get("to_confirm") or ())
    return _compared(
        {
            "providers": {name: {"status": "ok", "seats": seen, "form_url": checked.get("form_url"),
                                 "course_required": checked.get("course_required")}},
            "available_providers": [name] if free else [],
            "not_open_yet": {name: checked.get("open_until")} if seen["state"] == "not_open_yet" else {},
            "choices": [{"provider": name, "request": True, "form_url": checked.get("form_url")}] if request else [],
        },
        {"url": entry.url},
    )


def waitlist(
    args, *, check_availability, check_also=None, describe_failure=lambda error: {"error": str(error)},
    zone=lambda row: HOME_ZONE,
):
    """Seat watchlist: add/list/check/remove. check reports availability over
    plain HTTP and never books by itself; waitlist consent is upfront
    auto-book authorization, so when seats open the agent books immediately
    without re-confirming, then notifies the user (FLOW State 9)."""
    path = args.file or WAIT_DEFAULT
    data = _wait_load(path)
    items = data["waitlist"]
    if args.wait_cmd == "add":
        entry = {
            "name": args.name,
            "url": args.url,
            "area": args.area,
            "provider": getattr(args, "provider", None),
            "also": getattr(args, "also", None),
            "date": args.date,
            "time": args.time,
            "people": args.people,
            "plan": args.plan or "seat_only",
            "booking_plan_default": "seat_only",
            "note": args.note,
            "status": "watching",
        }
        items[:] = [
            x
            for x in items
            if not (
                entry["url"]
                and x.get("url") == entry["url"]
                and x.get("date") == entry["date"]
                and x.get("time") == entry["time"]
            )
        ] + [entry]
        save_json(path, data)
        return {"added": entry, "count": len(items), "file": path}
    if args.wait_cmd == "list":
        for x in items:
            if (x.get("date") or "") < today_in(zone(x)).isoformat():
                x["status"] = "expired"
        return {"count": len(items), "waitlist": items}
    if args.wait_cmd == "remove":
        removed = _remove_unique(items, args.index, args.name, "waitlist entry")
        save_json(path, data)
        return {
            "removed": len(removed),
            "removed_names": [x.get("name") for x in removed],
            "count": len(items),
        }
    if args.wait_cmd == "check":
        results = []
        for i, x in enumerate(items, 1):
            if args.index and i != args.index:
                continue
            if (x.get("date") or "") < today_in(zone(x)).isoformat():
                x["status"] = "expired"
                results.append(
                    {
                        "index": i,
                        "name": x.get("name"),
                        "date": x["date"],
                        "time": x.get("time"),
                        "people": x.get("people"),
                        "available": False,
                        "availability_status": "expired",
                        "availability_reason": "date has passed at the restaurant",
                        "booking_url": None,
                        "action": "expired_remove_watch",
                    }
                )
                continue
            try:
                if x.get("also") == "all" and check_also is not None:
                    compared = check_also(x, args.locale)
                    r = _compared(compared, x)
                    if (compared.get("identity") or {}).get("confirmed") and compared.get("venue"):
                        # The next check can then prove the restaurant without its first page.
                        x["place"] = {k: compared["venue"][k] for k in IDENTITY if compared["venue"].get(k)}
                else:
                    r = check_availability(
                        argparse.Namespace(
                            name=x.get("name"),
                            url=x.get("url"),
                            id=None,
                            area=x.get("area"),
                            provider=x.get("provider"),
                            date=x["date"],
                            time=x.get("time"),
                            people=x.get("people") or 2,
                            locale=args.locale,
                        )
                    )
            except (OSError, RuntimeError, ValueError) as error:  # one provider's failure must not stop the other watches
                r = {
                    "available": False,
                    "availability_status": "unknown",
                    "availability_reason": "provider_error",
                    "limited": describe_failure(error),
                }
            x["last_checked_available"] = r["available"]
            x["last_checked_status"] = r["availability_status"]
            results.append(
                {
                    "index": i,
                    "name": x.get("name"),
                    "date": x["date"],
                    "time": x.get("time"),
                    "people": x.get("people"),
                    "provider": x.get("provider"),
                    **{k: r[k] for k in ("available_providers", "unchecked_providers", "not_open_yet", "open_until") if r.get(k)},
                    "available": r["available"],
                    "availability_status": r["availability_status"],
                    "availability_reason": r["availability_reason"],
                    "booking_url": r.get("booking_url"),
                    "action": "ask_user_to_choose_course"
                    if r["available"] and r.get("course_required") and x.get("plan") in (None, "seat_only")
                    else "book_immediately_then_notify"
                    if r["available"]
                    else "ask_user_to_confirm_place"
                    if r["availability_reason"] == "place_not_confirmed"
                    else "ask_user_to_send_request"
                    if r.get("request")
                    else "wait_for_opening"
                    if r["availability_status"] == "not_open_yet"
                    else "tell_user_and_remove_watch"
                    if r["availability_reason"] in (*_NEVER_ONLINE, "no_booking_page_found")
                    else "keep_watching",
                }
            )
            if r.get("limited"):
                results[-1]["limited"] = r["limited"]
        save_json(path, data)
        return {
            "checked": len(results),
            "results": results,
            "note": "Availability only — this check never books. Under the "
            "user's upfront waitlist authorization, book immediately "
            "without re-confirming when action says so, then notify. "
            "An action that starts with ask_user needs the user first; "
            "tell_user_and_remove_watch means this shop never opens seats online, or no platform here lists it: say whether to queue or call; "
            "close the watch with waitlist remove after "
            "booking/expiry.",
        }
    raise ValueError("waitlist needs add/list/check/remove")
