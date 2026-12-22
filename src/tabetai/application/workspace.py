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


def waitlist(args, *, check_availability):
    """Seat watchlist: add/list/check/remove. check reports availability over
    plain HTTP and never books automatically; when seats open, the agent
    notifies the user and books only after final confirmation."""
    path = args.file or WAIT_DEFAULT
    data = _wait_load(path); items = data["waitlist"]
    if args.wait_cmd == "add":
        entry = {"name": args.name, "url": args.url, "area": args.area,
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
            r = check_availability(argparse.Namespace(name=x.get("name"), url=x.get("url"), id=None,
                        area=x.get("area"), date=x["date"], time=x.get("time"),
                        people=x.get("people") or 2, locale=args.locale))
            x["last_checked_available"] = r["available"]
            x["last_checked_status"] = r["availability_status"]
            results.append({"index": i, "name": x.get("name"), "date": x["date"],
                            "time": x.get("time"), "people": x.get("people"),
                            "available": r["available"], "availability_status": r["availability_status"],
                            "availability_reason": r["availability_reason"], "booking_url": r.get("booking_url"),
                            "action": "notify_user_and_confirm_before_booking" if r["available"] else "keep_watching"})
        _fav_save(path, data)
        return {"checked": len(results), "results": results,
                "note": "Open seats are never booked automatically: notify the user "
                        "and book only after final confirmation; after booking or "
                        "expiry, close the watch with waitlist remove."}
    raise ValueError("waitlist needs add/list/check/remove")
