"""Save favorites into a named Google Maps list, one step per call.

Each call prints a script for the signed-in Maps tab and takes back what that tab answered.
Google session values never leave the tab, so nothing here can store or send them.
"""
import json
import re
import sys
from pathlib import Path

from tabetai.domain.maps_save import (
    FALLBACK, STOPPED, is_starred, is_want_to_go, match, report, search_plan,
)

_TAB = Path(__file__).with_name("maps_tab.js")
_RUN = ("Run `script` in the signed-in Google Maps tab of the built-in browser and wait for its answer. "
        "No answer after 30 seconds: evaluate `window.tabiMapsResult`. ")
_BACK = "Send that answer unchanged on stdin to this same command with `--result -`"


def _call(job, *, load=False):
    data = json.dumps(job, ensure_ascii=False, separators=(",", ":"))
    if load:
        code = re.sub(r"^\s*//.*\n", "", _TAB.read_text(encoding="utf-8"), flags=re.M)
        return re.sub(r"^\s+", "", code, flags=re.M) + f"window.tabiMaps({data})"
    return f"window.tabiMaps?window.tabiMaps({data}):'{{\"error\":\"page_reloaded\"}}'"


def _read(source):
    text = sys.stdin.read(2_000_000) if source == "-" else Path(source).read_text(encoding="utf-8")
    try:
        data = json.loads(text)
        data = json.loads(data) if isinstance(data, str) else data
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ValueError("--result needs the JSON answer of the script, unchanged")
    return data


def _chosen(favs, indexes):
    wanted = list(dict.fromkeys(indexes or range(1, len(favs) + 1)))
    wrong = [i for i in wanted if not 1 <= i <= len(favs)]
    if wrong or not wanted:
        raise ValueError(f"no favorite {wrong[0]}; see `favorite list`" if wrong else "no favorites yet")
    return wanted


def _picks(values):
    picks = {}
    for value in values or []:
        found = re.fullmatch(r"(\d+)=(\d+)", value)
        if not found:
            raise ValueError("--pick needs INDEX=CHOICE, such as 2=1")
        picks[int(found[1])] = int(found[2])
    return picks


def _confirm(args, favs, result):
    picks = _picks(args.pick)
    save, already, unsure, missing, used = [], [], [], [], set()
    for row in result["places"]:
        index = row["index"]
        favorite = favs[index - 1]
        state, found = match(favorite, row["candidates"])
        if state == "unsure" and 1 <= picks.get(index, 0) <= len(found):
            state, found = "found", [found[picks[index] - 1]]
        elif state == "unsure":
            unsure.append({"index": index, "name": favorite.get("name"), "choices": [
                {"choice": n, "name": c["name"], "address": c.get("address")} for n, c in enumerate(found, 1)]})
            continue
        if state == "not_found":
            missing.append({"index": index, "name": favorite.get("name")})
        elif found[0]["in_list"]:
            already.append(found[0]["name"])
        elif found[0]["feature"] not in used:
            used.add(found[0]["feature"])
            save.append({"index": index, **{k: found[0][k] for k in ("name", "feature", "lat", "lng", "address")}})
    left_out = [{"name": x["name"], "reason": "several places fit, and none was chosen"} for x in unsure]
    left_out += [{"name": x["name"], "reason": "not found on Google Maps"} for x in missing]
    out = {"step": "confirm", "list": result["list"], "count_now": result["count"],
           "save": [{"name": x["name"], "address": x.get("address")} for x in save],
           "already_in_list": already, "unsure": unsure, "not_found": missing}
    if not save:
        return {**out, "task": "Nothing can be saved yet. Say why. For `unsure`, ask which choice is right and run "
                               "this command again with the same answer and `--pick INDEX=CHOICE`."}
    job = {"step": "save", "list": result["list"], "want_to_go": is_want_to_go(args.list), "left_out": left_out,
           "places": [{k: v for k, v in x.items() if k != "address"} for x in save]}
    return {**out, "script": _call(job), "task": (
        "Tell the user the list name, its count and every place in `save`, and what is left out. For `unsure` offer the "
        "choices; an answer means this command again with the same answer and `--pick INDEX=CHOICE`. Ask once whether "
        "to save. Only after a yes: " + _RUN + _BACK + ".")}


def maps_save(args, favs):
    if is_starred(args.list):
        return {"step": "stopped", "reason": "starred_unsupported",
                "task": "Starred places is not a list that takes a batch. Ask for another list."}
    if not args.result:
        chosen = _chosen(favs, args.index)
        job = {"step": "check", "list": args.list, "want_to_go": is_want_to_go(args.list),
               "places": [search_plan(i, favs[i - 1]) for i in chosen]}
        return {"step": "check", "script": _call(job, load=True),
                "task": "This only reads. " + _RUN + _BACK + "."}
    result = _read(args.result)
    if result.get("error"):
        reason = str(result["error"])
        lists = {"lists": result["lists"]} if result.get("lists") else {}
        return {"step": "stopped", "reason": reason, **lists, "task": STOPPED.get(reason, FALLBACK)}
    if result.get("step") == "check":
        return _confirm(args, favs, result)
    if result.get("step") == "save":
        done = report(result)
        return {"step": "done", **done, "script": _call({"step": "show"}), "task": (
            "Run `script` to open the list, and check there that the name and the number fit `list` and `count_after`. "
            "Then report the saved places, the number before and after, and every entry of `failed` with its reason. "
            "Say that all were saved only when `complete` is true. If `count_matches` is false, say that the number "
            "does not add up.")}
    raise ValueError("--result is not an answer of this command's script")
