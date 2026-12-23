"""Whether two providers mean the same restaurant.

A wrong match can send someone to the wrong door, and a missed one only shows a
place twice, so anything short of proof is "possible". Distances are starting values.
"""
import math
import re
import unicodedata

SAME_SPOT_M = 50
SAME_BLOCK_M = 300
_BRANCH = re.compile(r"(?:^|[\s(\[【])([^\s(\[【]+店|本店)[)\]】]?$|(本店|\d+号店)$")
_JAPANESE = re.compile(r"[぀-ヿ㐀-鿿]")


def _parts(name):
    """(name without spaces, marks or branch; the branch, if it names one)."""
    text = unicodedata.normalize("NFKC", name or "").casefold()
    # Listings add slogans and readings in brackets: 【個室完備】, 一蘭 (いちらん).
    text = (re.sub(r"【[^】]*】|\([^)]*\)", " ", text).strip() or text).strip()
    found = _BRANCH.search(text)
    branch = (found.group(1) or found.group(2)) if found and found.start() > 0 else ""
    core = text[:found.start()] if branch else text
    return re.sub(r"[\W_]+", "", core), re.sub(r"[\W_]+", "", branch)


def _names(a, b):
    """equal, similar, unknown (cannot be compared) or different."""
    (left, left_branch), (right, right_branch) = _parts(a), _parts(b)
    if not left or not right or bool(_JAPANESE.search(left)) != bool(_JAPANESE.search(right)):
        return "unknown"
    if left_branch and right_branch and left_branch != right_branch:
        return "different"
    if left == right or left + left_branch == right + right_branch:
        return "equal"
    short, long = sorted((left, right), key=len)
    return "similar" if len(short) >= 2 and short in long else "different"


def similar_name(a, b):
    """The names could be one restaurant. Position or phone has to prove it."""
    return _names(a, b) in ("equal", "similar")


def distance_m(a, b):
    """Metres between two {"lat", "lng"} positions, or None."""
    try:
        lat1, lng1, lat2, lng2 = (math.radians(float(v)) for v in (a["lat"], a["lng"], b["lat"], b["lng"]))
    except (TypeError, KeyError, ValueError):
        return None
    x = (lng2 - lng1) * math.cos((lat1 + lat2) / 2)
    return 6371000 * math.hypot(x, lat2 - lat1)


def _digits(phone):
    return re.sub(r"\D", "", phone or "")


def same_place(a, b):
    """True when proven, False when they conflict, None when only possible."""
    for key in ("branch", "floor", "ward"):
        if a.get(key) and b.get(key) and str(a[key]).strip() != str(b[key]).strip():
            return False
    names, apart = _names(a.get("name"), b.get("name")), distance_m(a.get("geo"), b.get("geo"))
    if names == "different" or (apart is not None and apart > SAME_BLOCK_M):
        return False
    if apart is None or names == "unknown":
        return None
    phone = _digits(a.get("telephone"))
    if names == "equal" and (apart <= SAME_SPOT_M or _parts(a["name"])[1] and _parts(b["name"])[1]):
        return True  # providers place one branch up to a few hundred metres apart
    if phone and phone == _digits(b.get("telephone")):
        return True
    return None
