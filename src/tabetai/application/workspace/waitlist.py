"""Local waitlist workflow."""

import argparse

from tabetai.application.integration.combined import IDENTITY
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
        elif result.get("status") == "ok" and name not in available:
            unchecked[name] = state or "not_checked"
    found = {
        "available": False,
        "booking_url": entry.get("url"),
        **({"unchecked_providers": unchecked} if unchecked else {}),
    }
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
    if answered:
        return {**found, "availability_status": "unavailable", "availability_reason": "slots_not_listed"}
    failed = any(result.get("status") == "error" for result in providers.values())
    return {
        **found,
        "availability_status": "unknown",
        "availability_reason": "provider_error" if failed else "seats_not_confirmed",
    }


def waitlist(
    args, *, check_availability, check_also=None, describe_failure=lambda error: {"error": str(error)}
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
        from datetime import datetime
        from zoneinfo import ZoneInfo

        today = datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
        for x in items:
            if (x.get("date") or "") < today:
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
        from datetime import datetime
        from zoneinfo import ZoneInfo

        today = datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()
        for i, x in enumerate(items, 1):
            if args.index and i != args.index:
                continue
            if (x.get("date") or "") < today:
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
                        "availability_reason": "date has passed in Japan time",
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
            except (OSError, ValueError) as error:  # one provider's failure must not stop the other watches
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
                    **{k: r[k] for k in ("available_providers", "unchecked_providers") if r.get(k)},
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
            "close the watch with waitlist remove after "
            "booking/expiry.",
        }
    raise ValueError("waitlist needs add/list/check/remove")
