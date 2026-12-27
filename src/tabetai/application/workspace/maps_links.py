"""Official Google Maps shortlist links for the favorites. No browser and no sign-in on our side."""
import re
from concurrent.futures import ThreadPoolExecutor

from tabetai.domain.favorites import maps_link
from tabetai.domain.google_place import find_place, is_place_id, shortlist_links
from tabetai.domain.maps_save import target


def known_id(favorite):
    found = (favorite.get("google") or {}).get("place_id")
    return found if is_place_id(found) else None


def look_up(favorite, search):
    """("found" | "unsure" | "not_found" | "failed", places). Never raises, never guesses."""
    try:
        return find_place(target(favorite), search)
    except Exception:
        return "failed", []


def remember(favorite, place):
    favorite["google"] = {key: place[key] for key in ("place_id", "url", "name", "rating", "reviews")
                          if place.get(key) is not None}


def choices_of(places):
    return [{"name": p["name"], "address": p.get("address"), "place_id": p["place_id"]} for p in places]


def _picks(values):
    picks = {}
    for value in values or []:
        found = re.fullmatch(r"(\d+)=(\S+)", value)
        if not found or not is_place_id(found[2]):
            raise ValueError("--pick needs INDEX=PLACE_ID from `unsure`, such as 2=ChIJ...")
        picks[int(found[1])] = found[2]
    return picks


def maps_links(args, favs, search):
    """Look up what is still unknown, then build the links. Changes `favs` where a place was found."""
    if not favs:
        raise ValueError("no favorites yet")
    picks = _picks(args.pick)
    wanted = list(dict.fromkeys(args.index or range(1, len(favs) + 1)))
    wrong = [i for i in [*wanted, *picks] if i not in range(1, len(favs) + 1)]
    if wrong:
        raise ValueError(f"no favorite {wrong[0]}; see `favorite list`")
    unknown = [i for i in wanted if i in picks or not known_id(favs[i - 1])]
    with ThreadPoolExecutor(max_workers=3) as pool:
        states = dict(zip(unknown, pool.map(lambda i: look_up(favs[i - 1], search), unknown)))
    left = {"unsure": [], "not_found": [], "failed": []}
    ready, names = [], {}
    for index in wanted:
        favorite = favs[index - 1]
        if index in states:
            state, found = states[index]
            if index in picks and state in ("found", "unsure"):
                chosen = [p for p in found if p["place_id"] == picks[index]]
                state, found = ("found", chosen) if chosen else ("unsure", found)
            if state != "found":
                left[state].append({"index": index, "name": favorite.get("name"), "search": maps_link(favorite),
                                    **({"choices": choices_of(found)} if state == "unsure" else {})})
                continue
            remember(favorite, found[0])
        ready.append(known_id(favorite))
        names.setdefault(known_id(favorite), favorite.get("name"))
    links = [{"url": url, "count": len(ids), "places": [names[i] for i in ids]} for url, ids in shortlist_links(ready)]
    tasks = []
    if links:
        tasks.append("Give the user every `url` in `links` as a tappable link, with its places. Say: it opens in Google Maps, "
                     "press Save (儲存) there and choose a list. Each link needs its own Save. Nothing is saved until they "
                     "do it, so never say that it was.")
    if left["unsure"]:
        tasks.append("For `unsure`, ask which choice is right, then run this again with `--pick INDEX=PLACE_ID`.")
    if left["not_found"] or left["failed"]:
        tasks.append("Name every place in `not_found` (no proven match) and `failed` (Google could not be read) as left out. "
                     "Their `search` link opens a plain Maps search.")
    return {"count": len(names), "links": links, **{key: value for key, value in left.items() if value},
            "task": " ".join(tasks)}
