"""Google Maps ids, official links, and which Google place a restaurant is. Pure code."""
import base64
import re
import struct
from urllib.parse import urlencode

from tabetai.domain.venue import proven_by_contact, same_phone, same_place

SHORTLIST_MAX = 20  # Google's limit for one shortlist link
_ID = re.compile(r"ChIJ[\w-]{20,60}")


def place_id(feature):
    """The public place id of a feature id (0x...:0x...). It holds the same two numbers."""
    high, low = (int(half, 16) for half in feature.split(":"))
    raw = b"\x0a\x12\x09" + struct.pack("<Q", high) + b"\x11" + struct.pack("<Q", low)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def is_place_id(value):
    return isinstance(value, str) and bool(_ID.fullmatch(value))


def place_link(name, pid):
    return "https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": name, "query_place_id": pid})


def shortlist_links(ids):
    """Official links that open up to 20 places each, where the user saves them to a list."""
    ids = list(dict.fromkeys(ids))
    if not all(map(is_place_id, ids)):
        raise ValueError("not a Google place id")
    return [("https://www.google.com/maps/@?api=1&map_action=shortlist&place_ids=" + ",".join(part), part)
            for part in (ids[n:n + SHORTLIST_MAX] for n in range(0, len(ids), SHORTLIST_MAX))]


def match_place(row, candidates):
    """("found", [one]), ("unsure", [several]) or ("not_found", [])."""
    rows = [{**c, "geo": {"lat": c["lat"], "lng": c["lng"]}} for c in candidates]
    proven = [c for c, r in zip(candidates, rows) if same_place(row, r) is True or proven_by_contact(row, r)]
    if len(proven) > 1:
        # Sister shops share a door. Only the phone tells them apart.
        proven = [c for c in proven if same_phone(row.get("telephone"), c.get("telephone"))] or proven
    if len(proven) == 1:
        return "found", proven
    possible = proven or [c for c, r in zip(candidates, rows) if same_place(row, r) is not False]
    return ("unsure", possible[:3]) if possible else ("not_found", [])


def find_place(row, search):
    """Look one restaurant up and stop once it is proven. `row` holds its identity facts."""
    near = row.get("geo") if (row.get("geo") or {}).get("lat") is not None else None
    label = row.get("name_ja") or row.get("name")
    found, state = {}, ("not_found", [])
    tries = [(label, near), (row.get("telephone"), None), (" ".join(filter(None, (label, row.get("address")))), None)]
    for query, around in tries:
        if not query or state[0] == "found":
            continue
        found.update((place["feature"], place) for place in search(query, around))
        state = match_place(row, list(found.values()))
    return state
