"""Local favorites workflow."""

import json
import os
from operator import itemgetter

from tabetai.domain.favorites import kml, nearby, rating, share_payload, taste_profile
from tabetai.localization.i18n import _lang, _translate_text
from tabetai.localization.kinds import kind_name
from tabetai.storage.workspace import data_file, load_json, save_json

from .maps_links import choices_of, known_id, look_up, maps_links, remember
from .maps_save import maps_save
from .selection import _remove_unique

FAV_DEFAULT = data_file("tabetai-favorites.json", "tabemasu-favorites.json")


def _fav_load(path):
    return load_json(path, {"favorites": []})


def _keep_google(path, found):
    """Add the ids to the file as it is now. Another command may have changed it during the lookup."""
    key = itemgetter("url", "name")
    ids = {key({"url": None, **x}): x["google"] for x in found if known_id(x)}
    data = _fav_load(path)
    changed = [(x, new) for x in data["favorites"]
               if (new := ids.get(key({"url": None, **x}))) and x.get("google") != new]
    for x, new in changed:
        x["google"] = new
    if changed:
        save_json(path, data)


def favorite(args, *, render_favorites, find_google=None):
    """Favorites: add by rank from a recommend summary; list; remove by name or
    index; compare builds a fixed-template comparison card HTML + compact JSON.
    Data lives only in the user's workspace. `find_google` searches Google Maps for a place."""
    path = args.file or FAV_DEFAULT
    data = _fav_load(path)
    favs = data["favorites"]
    if args.fav_cmd == "add":
        with open(args.summary, encoding="utf-8") as f:
            summary = json.load(f)
        r = next(
            (
                x
                for x in (summary.get("restaurants") or []) + (summary.get("more_restaurants") or [])
                if x.get("rank") == args.rank
            ),
            None,
        )
        if not r:
            raise ValueError(f"no rank {args.rank} in summary")
        if not r.get("url") or not r.get("name"):
            raise ValueError("summary entry has no name/url; cannot favorite it")
        entry = dict(r)  # shared restaurant-record schema, stored whole, never rewritten
        entry["query"] = summary.get("query")
        favs[:] = [x for x in favs if x.get("url") != entry["url"]] + [entry]
        save_json(path, data)  # before the lookup, so a slow Google never loses it
        out = {"added": entry["name"], "count": len(favs), "file": path}
        if known_id(entry):
            return {**out, "google_maps": "found"}
        if not find_google:
            return out
        state, found = look_up(entry, find_google)
        if state == "found":
            remember(entry, found[0])
            _keep_google(path, [entry])
        return {**out, "google_maps": state, **({"index": len(favs), "choices": choices_of(found)} if state == "unsure" else {})}
    if args.fav_cmd == "list":
        return {
            "count": len(favs),
            "favorites": [
                {
                    "index": i + 1,
                    "name": x.get("name"),
                    "area": x.get("area") or (x.get("query") or {}).get("area"),
                    "cuisine": kind_name(_translate_text(x.get("cuisine") or x.get("genre_primary") or "", _lang(args)), _lang(args)) or None,
                    **rating(x),
                    "provider": x.get("provider"),
                    "price_jpy": x.get("avg_price_jpy") or x.get("price_jpy"),
                    **({"price": x["price_text"]} if x.get("price_text") else {}),
                    "url": x.get("url"),
                }
                for i, x in enumerate(favs)
            ],
        }
    if args.fav_cmd == "remove":
        removed = _remove_unique(favs, args.index, args.name, "favorite")
        save_json(path, data)
        return {
            "removed": len(removed),
            "removed_names": [x.get("name") for x in removed],
            "count": len(favs),
        }
    if args.fav_cmd == "profile":
        profile = taste_profile(favs)
        return {
            "count": profile["count"],
            "cuisines": [{"name": k, "count": v} for k, v in profile["cuisines"]],
            "areas": [{"name": k, "count": v} for k, v in profile["areas"]],
            "price_band_jpy": list(profile["price_band"]) if profile["price_band"] else None,
            "tags": [{"name": k, "count": v} for k, v in profile["tags"]],
        }
    if args.fav_cmd == "nearby":
        found = nearby(favs, args.lat, args.lng, within_km=args.within_km)
        return {"count": len(found), "within_km": args.within_km, "favorites": [
            {"name": x.get("name"), "distance_km": x["distance_km"], **rating(x),
             "provider": x.get("provider"),
             "url": x.get("url")} for x in found]}
    if args.fav_cmd == "share":
        return {"count": len(favs), "favorites": share_payload(favs)}
    if args.fav_cmd == "maps":
        out = maps_links(args, favs, find_google)
        _keep_google(path, favs)
        return out
    if args.fav_cmd == "maps-save":
        return maps_save(args, favs)
    if args.fav_cmd == "export-kml":
        parent = os.path.dirname(os.path.abspath(args.out))
        os.makedirs(parent, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(kml(favs, title=args.title))
        return {"count": len(favs), "kml": os.path.abspath(args.out)}
    if args.fav_cmd == "compare":
        if not favs:
            raise ValueError("no favorites yet")
        os.makedirs(args.out_dir, exist_ok=True)
        html = render_favorites(args, favs)
        cpath = os.path.join(args.out_dir, "favorites-compare.html")
        with open(cpath, "w", encoding="utf-8") as f:
            f.write(html)
        return {
            "count": len(favs),
            "compare_html": cpath,
            "favorites": [
                {"name": x.get("name"), **rating(x), "price_jpy": x.get("price_jpy")}
                for x in favs
            ],
        }
    raise ValueError("favorite needs add/list/remove/compare/profile/nearby/share/maps/maps-save/export-kml")
