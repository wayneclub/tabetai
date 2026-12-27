"""Decide which Google Maps place each favorite is, and what a batch save really did.

Pure code. The signed-in tab only searches, saves and reads the list back.
"""
import unicodedata

from tabetai.domain.favorites import _area, _geo
from tabetai.domain.venue import proven_by_contact, same_phone, same_place

WANT_TO_GO = ("想去的地點", "想去的地方", "Want to go", "行ってみたい", "가고 싶은 장소")
STARRED = ("已加星號的地點", "已加星标的地点", "Starred places", "スター付きの場所", "별표 표시된 장소")

STOPPED = {
    "not_maps": "Open https://www.google.com/maps in the signed-in built-in browser, then run this command again.",
    "signed_out": "Show the browser and ask the user to sign in to Google there. Then run this command again.",
    "google_check": "Google asks for a human check. Let the user complete it in the browser and wait for their word. Do not retry by yourself.",
    "list_not_found": "Show the user the names in `lists` and ask which one. Then run this command again with that name. Never create a list.",
    "same_name_lists": "Several lists have this name. Ask the user to rename one in Google Maps.",
    "page_reloaded": "The tab was reloaded. Run this command again without --result.",
}
FALLBACK = ("Google Maps changed or did not answer. Nothing more was sent. Say so, and offer the links of `favorite maps` "
            "or the file of `favorite export-kml`.")
REASONS = {
    "network": "the connection failed",
    "google_check": "Google asked for a human check",
    "not_tried": "not tried, because Google refused the places before it",
    "accepted": "Google accepted it, but the list does not show it",
    "unread": "the list could not be read back, so it is unknown",
}


def _fold(text):
    return unicodedata.normalize("NFKC", str(text or "")).strip().casefold()


def is_starred(name):
    return _fold(name) in {_fold(x) for x in STARRED}


def is_want_to_go(name):
    return _fold(name) in {_fold(x) for x in WANT_TO_GO}


def target(favorite):
    """The identity facts of one favorite, whether stored compact or as a summary record."""
    place = favorite.get("place") or {}
    return {**place, "name": place.get("name") or favorite.get("name"),
            "address": place.get("address") or favorite.get("address"),
            "telephone": place.get("telephone") or favorite.get("telephone") or favorite.get("phone"),
            "geo": _geo(favorite)}


def search_plan(index, favorite):
    """What the tab needs to look one favorite up."""
    row = target(favorite)
    geo = row["geo"] or {}
    label = row.get("name_ja") or row["name"]
    query = " ".join(str(v) for v in (label, row["address"] or _area(favorite)) if v)
    return {"index": index, "name": label, "query": query, "telephone": row["telephone"],
            "lat": geo.get("lat"), "lng": geo.get("lng")}


def match(favorite, candidates):
    """("found", [one]), ("unsure", [several]) or ("not_found", [])."""
    row = target(favorite)
    rows = [{**c, "geo": {"lat": c["lat"], "lng": c["lng"]}} for c in candidates]
    proven = [c for c, r in zip(candidates, rows) if same_place(row, r) is True or proven_by_contact(row, r)]
    if len(proven) > 1:
        # Sister shops share a door. Only the phone tells them apart.
        proven = [c for c in proven if same_phone(row["telephone"], c.get("telephone"))] or proven
    if len(proven) == 1:
        return "found", proven
    possible = proven or [c for c, r in zip(candidates, rows) if same_place(row, r) is not False]
    return ("unsure", possible[:3]) if possible else ("not_found", [])


def report(result):
    """Judge a save by the list read afterwards, never by Google's answer to the save."""
    saved, already, failed = [], [], [dict(x) for x in result.get("left_out") or []]
    for place in result["places"]:
        name, sent = place["name"], place["sent"]
        if sent == "already":
            already.append(name)
        elif place["in_list"]:
            saved.append(name)
        else:
            # A list read only in part cannot prove that a place is missing.
            reason = "unread" if sent == "accepted" and not result.get("whole") else sent
            failed.append({"name": name, "reason": REASONS.get(reason, "Google refused it")})
    before, after = result.get("before"), result.get("after")
    return {"list": result.get("list"), "saved": saved, "already_in_list": already, "failed": failed,
            "count_before": before, "count_after": after,
            "count_matches": after is not None and after - before == len(saved), "complete": not failed}
