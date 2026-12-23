"""Local favorites workflow."""

import json
import os

from tabetai.storage.workspace import data_file, load_json, save_json

from .selection import _remove_unique

FAV_DEFAULT = data_file("tabetai-favorites.json", "tabemasu-favorites.json")


def _fav_load(path):
    return load_json(path, {"favorites": []})


def favorite(args, *, render_favorites):
    """Favorites: add by rank from a recommend summary; list; remove by name or
    index; compare builds a fixed-template comparison card HTML + compact JSON.
    Data lives only in the user's workspace."""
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
        save_json(path, data)
        return {"added": entry["name"], "count": len(favs), "file": path}
    if args.fav_cmd == "list":
        return {
            "count": len(favs),
            "favorites": [
                {
                    "index": i + 1,
                    "name": x.get("name"),
                    "rating": x.get("rating"),
                    "price_jpy": x.get("price_jpy"),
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
                {"name": x.get("name"), "rating": x.get("rating"), "price_jpy": x.get("price_jpy")}
                for x in favs
            ],
        }
    raise ValueError("favorite needs add/list/remove/compare")
