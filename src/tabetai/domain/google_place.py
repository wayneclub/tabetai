"""Google Maps ids, official links, and which Google place a restaurant is. Pure code."""
import base64
import re
import struct
import unicodedata
from urllib.parse import parse_qs, urlencode, urlsplit

from tabetai.domain.venue import (
    SAME_SPOT_M,
    _SHARED_DESK,
    _address_parts,
    _parts,
    distance_m,
    identity_conflict,
    names,
    phone_number,
    proven_by_contact,
    same_phone,
    same_place,
    similar_name,
)

SHORTLIST_MAX = 20  # Google's limit for one shortlist link
_ID = re.compile(r"ChIJ[\w-]{20,60}")


def place_id(feature):
    """The public place id of a feature id (0x...:0x...). It holds the same two numbers."""
    high, low = (int(half, 16) for half in feature.split(":"))
    raw = b"\x0a\x12\x09" + struct.pack("<Q", high) + b"\x11" + struct.pack("<Q", low)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def feature_id(pid):
    """The feature id that a public place id holds, or None."""
    try:
        raw = base64.urlsafe_b64decode(pid + "=" * (-len(pid) % 4))
    except (TypeError, ValueError):
        return None
    if len(raw) != 20 or raw[:3] != b"\x0a\x12\x09" or raw[11:12] != b"\x11":
        return None
    return f"0x{struct.unpack('<Q', raw[3:11])[0]:x}:0x{struct.unpack('<Q', raw[12:])[0]:x}"


def linked_place(url):
    """The place id in one of the links that `place_link` makes, or None."""
    parts = urlsplit(url or "")
    if (parts.scheme, parts.netloc, parts.path) != ("https", "www.google.com", "/maps/search/"):
        return None
    pid = parse_qs(parts.query).get("query_place_id", [None])[0]
    return pid if is_place_id(pid) else None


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


def _same_but_for_the_floor(row, candidate):
    """One full name with its branch, one block and one spot. Google often gives the wrong floor of a building."""
    here, there = (_address_parts(str(x.get("address") or "")) for x in (row, candidate))
    apart = distance_m(row.get("geo"), candidate.get("geo"))
    named = {_parts(name) for name in names(row)} & {_parts(name) for name in names(candidate)}
    phones = row.get("telephone"), candidate.get("telephone")
    return (any(branch for _, branch in named) and all(here[1:]) and here[1:] == there[1:]
            and apart is not None and apart <= SAME_SPOT_M and (not all(phones) or same_phone(*phones)))


def _same_numbered_shop(row, candidate):
    """秀徳 3号店 and 築地伝統江戸前握り 秀徳 3号店 at one block and spot. A platform's own 050 number may differ."""
    here, there = (_address_parts(str(x.get("address") or "")) for x in (row, candidate))
    apart = distance_m(row.get("geo"), candidate.get("geo"))
    numbered = any(similar_name(x, y) and _parts(x)[1] == _parts(y)[1] and re.fullmatch(r"\d+号店", _parts(x)[1])
                   for x in names(row) for y in names(candidate))
    phones = [phone_number(x.get("telephone")) for x in (row, candidate)]
    agree = not all(phones) or phones[0] == phones[1] or any(phone.startswith("050") for phone in phones)
    return (numbered and agree and all(here[1:]) and here[1:] == there[1:]
            and not (here[0] and there[0] and here[0] != there[0]) and apart is not None and apart <= SAME_SPOT_M)


def _same_room(row, candidate):
    """One phone in one numbered room is one shop, whatever script each page writes its name in."""
    rows = row, candidate
    if any(_SHARED_DESK.search(f"{names(x)} {x.get('address')}") for x in rows):
        return False
    here, there = (_address_parts(str(x.get("address") or "")) for x in rows)
    rooms = []
    for x, parts in zip(rows, (here, there)):
        text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(x.get("address") or "")))
        room = re.search(r"\d\D*?([^\d\s-]{2,}\d{2,4})(?:号室?)?$", text)
        rooms.append(room and room[1])
    return bool(all(rooms) and rooms[0] == rooms[1] and all(here[1:]) and here[1:] == there[1:]
                and same_phone(row.get("telephone"), candidate.get("telephone"))
                and not phone_number(row.get("telephone")).startswith("050"))


def _same_line(row, candidate):
    """One phone at one spot, and a word of the name in common: 홍대 교도리 and 교도리 홍대본점.

    A Korean platform hides the number behind one of its own that often ends alike: 0507-1341-3801 for 02-336-3801."""
    apart = distance_m(row.get("geo"), candidate.get("geo"))
    here, there = (_address_parts(str(x.get("address") or "")) for x in (row, candidate))
    if apart is None or apart > SAME_SPOT_M or any(_SHARED_DESK.search(f"{names(x)} {x.get('address')}") for x in (row, candidate)):
        return False
    if here[3] and there[3] or here[0] and there[0] and here[0] != there[0]:
        return False  # two Japanese addresses tell rooms and floors apart, which the rules above read
    phones = [re.sub(r"\D", "", x.get("telephone") or "") for x in (row, candidate)]
    lent = [bool(re.fullmatch(r"050\d{9}", phone)) for phone in phones]
    agree = same_phone(row.get("telephone"), candidate.get("telephone")) if lent[0] == lent[1] else phones[0][-4:] == phones[1][-4:]
    if not agree or len(min(phones, key=len)) < 8:
        return False
    words = [set(re.findall(r"\w{2,}", unicodedata.normalize("NFKC", " ".join(names(x))).casefold())) for x in (row, candidate)]
    scripts = [bool(re.search(r"[가-힣]", " ".join(found))) for found in words]
    # Chinese runs its words together: 茹絲葵牛排館 and 茹絲葵經典牛排館 share their first three characters.
    runs = [{word[:3] for word in found if re.match(r"[\u4e00-\u9fff]{3}", word)} for found in words]
    latin = [all(word.isascii() for word in found) for found in words]  # Nikusho Nakata Honten and 肉匠なか田 本店
    return bool(words[0] & words[1] or runs[0] & runs[1]) or scripts[0] != scripts[1] or not any(lent) and latin[0] != latin[1]


def match_place(row, candidates):
    """("found", [one]), ("unsure", [several]) or ("not_found", [])."""
    # "Dusit Gallery - Dusit Thani Kyoto": Google adds the hotel after a dash.
    rows = [{**c, "geo": {"lat": c["lat"], "lng": c["lng"]},
             **({"venue_alias": c["name"].split(" - ")[0]} if " - " in (c.get("name") or "") else {})} for c in candidates]
    proven = [c for c, r in zip(candidates, rows) if not identity_conflict(row, r) and (
              same_place(row, r) is True or proven_by_contact(row, r)
              or _same_but_for_the_floor(row, r) or _same_numbered_shop(row, r) or _same_room(row, r)
              or _same_line(row, r))]
    if len(proven) > 1:
        # Sister shops share a door. Only the phone tells them apart.
        proven = [c for c in proven if same_phone(row.get("telephone"), c.get("telephone"))] or proven
    if len(proven) == 1:
        return "found", proven
    possible = proven or [c for c, r in zip(candidates, rows) if same_place(row, r) is not False]
    return ("unsure", possible[:3]) if possible else ("not_found", [])


def find_place(row, search, latin=None):
    """Look one restaurant up and stop once it is proven. `row` holds its identity facts.

    `latin` searches in English, for a country whose map names are in another script: "Goji Kitchen + Bar" is
    "โกจิคิทเช่น + บาร์" in Thai, which no comparison of names can prove."""
    near = row.get("geo") if (row.get("geo") or {}).get("lat") is not None else None
    label = row.get("name_ja") or row.get("name_ko") or row.get("name")
    found, state = {}, ("not_found", [])
    tries = [(label, near), (row.get("telephone"), None), (" ".join(filter(None, (label, row.get("address")))), None)]
    for query, around in tries:
        if not query or state[0] == "found":
            continue
        found.update((place["feature"], place) for place in search(query, around))
        state = match_place(row, list(found.values()))
    if latin and state[0] == "not_found" and label and label.isascii():
        state = match_place(row, latin(label, near))
    return state


# The first box that holds the point wins, so Japan's western islands come before their neighbors.
_COUNTRY_BOXES = (
    ("JP", 24, 31, 122.9, 132),  # Okinawa and Amami
    ("JP", 31, 34, 128, 132),  # Kyushu, Goto and Iki
    ("JP", 34, 34.75, 129.1, 132),  # Tsushima
    ("KR", 33, 39, 126, 130), ("JP", 24, 46, 129, 146),
    ("TW", 21, 26, 119, 123), ("HK", 22, 23, 113, 115),
    ("CN", 18, 54, 73, 135), ("TH", 5, 21, 97, 106),
    ("VN", 8, 24, 102, 110), ("US", 24, 50, -125, -66),
    ("MX", 14, 33, -118, -86), ("BR", -34, 6, -74, -34),
    ("ES", 36, 44, -10, 4), ("FR", 41, 51, -5, 10),
    ("DE", 47, 55, 5, 15), ("IT", 36, 47, 6, 19),
)


def country_from_latlng(lat, lng):
    """Coarse country for union language choice; None when unsure."""
    if not (isinstance(lat, (int, float)) and isinstance(lng, (int, float))):
        return None
    for code, lat_lo, lat_hi, lng_lo, lng_hi in _COUNTRY_BOXES:
        if lat_lo <= lat <= lat_hi and lng_lo <= lng <= lng_hi:
            return code
    return None


def card_size(url):
    """The copy that fits a card. "-rj" asks for JPEG: a PNG of the same picture has five times the bytes."""
    return url and url.replace("=w1200", "=w640-rj")
