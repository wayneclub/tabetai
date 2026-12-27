"""Favorites: local list, taste profile, nearby and sharing helpers.

Pure code so every install behaves the same; the host only presents.
Storage is a local JSON file the caller owns; nothing leaves the device.
"""
import json
import math
import re
from collections import Counter
from pathlib import Path


def load(path):
    p = Path(path)
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []


def save(path, items):
    Path(path).write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


def add(items, place):
    """Add or refresh one favorite; keyed by provider+url or name."""
    key = (place.get("provider"), place.get("url")) if place.get("url") else (None, place.get("name"))
    out = [x for x in items
           if ((x.get("provider"), x.get("url")) if x.get("url") else (None, x.get("name"))) != key]
    out.append(place)
    return out


def remove(items, name):
    return [x for x in items if x.get("name") != name]


def _geo(item):
    """Coordinates from either the compact favorite shape or a summary record."""
    geo = item.get("geo") or (item.get("place") or {}).get("geo") or {}
    lat = geo.get("lat", geo.get("latitude"))
    lng = geo.get("lng", geo.get("lon", geo.get("longitude")))
    if lat is None or lng is None:
        return None
    try:
        return {"lat": float(lat), "lng": float(lng)}
    except (TypeError, ValueError):
        return None


def _cuisine(item):
    return item.get("cuisine") or item.get("genre_primary") or (item.get("query") or {}).get("genre")


def _area(item):
    return item.get("area") or (item.get("query") or {}).get("area") or item.get("station")


def _tags(item):
    return item.get("tags") or item.get("pills") or []


def taste_profile(items):
    """Cuisines, areas, price band and atmosphere the user keeps saving."""
    cuisines = Counter(_cuisine(x) for x in items if _cuisine(x))
    areas = Counter(_area(x) for x in items if _area(x))
    prices = [x.get("avg_price_jpy") or x.get("price_jpy") for x in items
              if x.get("avg_price_jpy") or x.get("price_jpy")]
    tags = Counter(tag for x in items for tag in _tags(x))
    return {
        "cuisines": cuisines.most_common(5),
        "areas": areas.most_common(5),
        "price_band": (min(prices), max(prices)) if prices else None,
        "tags": tags.most_common(8),
        "count": len(items),
    }


def _km(a, b):
    lat1, lon1 = a
    lat2, lon2 = b
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    h = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def nearby(items, lat, lon, *, within_km=1.0):
    """Favorites near a point, closest first. Coordinates are used, not kept."""
    out = []
    for x in items:
        geo = _geo(x)
        if not geo:
            continue
        d = _km((lat, lon), (geo["lat"], geo["lng"]))
        if d <= within_km:
            out.append({**x, "distance_km": round(d, 2)})
    return sorted(out, key=lambda x: x["distance_km"])


def by_area(items, area):
    return [x for x in items if area in str(_area(x) or "") or area in str(x.get("address") or "")]


def share_payload(items):
    """Portable list a friend's Tabi can import: names and links only."""
    return [{"name": x.get("name"), "area": _area(x), "cuisine": _cuisine(x),
             "address": x.get("address"), "rating": x.get("rating"),
             "provider": x.get("provider"), "url": x.get("url"), "maps": maps_link(x)}
            for x in items]


def maps_link(place):
    """Google Maps search link for one favorite (name + area)."""
    import urllib.parse
    q = " ".join(str(v or "") for v in (place.get("name"), _area(place), place.get("address"))).strip()
    return "https://maps.google.com/?q=" + urllib.parse.quote_plus(q)


def maps_list_links(items):
    return [{"name": x.get("name"), "maps": maps_link(x)} for x in items]


def kml(items, title="tabetai favorites"):
    """KML for Google My Maps import: one pin per favorite with coordinates."""
    import xml.sax.saxutils as sx
    pins = []
    for x in items:
        geo = _geo(x)
        if not geo:
            continue
        pins.append(
            "<Placemark><name>" + sx.escape(str(x.get("name") or "")) + "</name>"
            "<description>" + sx.escape(str(x.get("url") or "")) + "</description>"
            f"<Point><coordinates>{geo['lng']},{geo['lat']},0</coordinates></Point></Placemark>")
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>'
            + sx.escape(title) + "</name>" + "".join(pins) + "</Document></kml>")


def maps_save_plan(items):
    """Deterministic input for saving favorites into a Google Maps list.

    The signed-in browser supplies the session-bound createitem template;
    this plan supplies only public place fields, in favorite order.
    """
    plan = []
    for x in items:
        geo = _geo(x) or {}
        query = " ".join(str(v or "") for v in (x.get("name"), _area(x), x.get("address"))).strip()
        plan.append({"name": x.get("name"), "query": query, "address": x.get("address"),
                     "lat": geo.get("lat"), "lng": geo.get("lng"), "maps": maps_link(x)})
    return plan


def feature_decimal_pair(text):
    """Google Maps feature id (0x...:0x...) as the decimal pair createitem uses."""
    m = re.search(r"0x([0-9a-fA-F]+):0x([0-9a-fA-F]+)", str(text or ""))
    if not m:
        return None
    return str(int(m.group(1), 16)), str(int(m.group(2), 16))


def createitem_url(template, place):
    """Mutate a fresh, session-bound Maps createitem URL for one place.

    Only coordinates, feature-id pair and place name change. The list id and
    session tail stay exactly as Google issued them; callers must not log or
    persist the template. ``place`` needs name, lat, lng and feature (a Maps
    place URL/id containing 0x...:0x...) or y1/y2 decimal strings.
    """
    import urllib.parse
    parts = urllib.parse.urlsplit(str(template or ""))
    if parts.scheme != "https" or parts.hostname != "www.google.com" or parts.path != "/maps/preview/entitylist/createitem":
        raise ValueError("not a Google Maps createitem template")
    pair = (str(place.get("y1")), str(place.get("y2"))) if place.get("y1") and place.get("y2") else feature_decimal_pair(place.get("feature") or place.get("maps_url"))
    if not pair or place.get("lat") is None or place.get("lng") is None or not place.get("name"):
        raise ValueError("place needs name, lat, lng and a Maps feature id")
    url = str(template)
    url, n = re.subn(r"!3d-?\d+(?:\.\d+)?!4d-?\d+(?:\.\d+)?",
                     f"!3d{float(place['lat'])}!4d{float(place['lng'])}", url, count=1)
    if not n:
        raise ValueError("createitem template has no coordinate fields")
    url, n = re.subn(r"!1y\d+!2y\d+", f"!1y{pair[0]}!2y{pair[1]}", url)
    if not n:
        raise ValueError("createitem template has no feature-id fields")
    encoded = urllib.parse.quote(str(place["name"]), safe="").replace("%20", "+")
    url, n = re.subn(r"!3s[^!]+!9m5", f"!3s{encoded}!9m5", url, count=1)
    if not n:
        raise ValueError("createitem template has no place-name field")
    return url
