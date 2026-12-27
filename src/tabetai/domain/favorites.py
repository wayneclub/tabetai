"""Favorites: local list, taste profile, nearby and sharing helpers.

Pure code so every install behaves the same; the host only presents.
Storage is a local JSON file the caller owns; nothing leaves the device.
"""
import json
import math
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


def taste_profile(items):
    """Cuisines, areas, price band and atmosphere the user keeps saving."""
    cuisines = Counter(x.get("cuisine") for x in items if x.get("cuisine"))
    areas = Counter(x.get("area") for x in items if x.get("area"))
    prices = [x["avg_price_jpy"] for x in items if x.get("avg_price_jpy")]
    tags = Counter(t for x in items for t in (x.get("tags") or []))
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
        geo = x.get("geo") or {}
        if geo.get("lat") is None or geo.get("lon") is None:
            continue
        d = _km((lat, lon), (geo["lat"], geo["lon"]))
        if d <= within_km:
            out.append({**x, "distance_km": round(d, 2)})
    return sorted(out, key=lambda x: x["distance_km"])


def by_area(items, area):
    return [x for x in items if area in str(x.get("area") or "") or area in str(x.get("address") or "")]


def share_payload(items):
    """Portable list a friend's Tabi can import: names and links only."""
    return [{"name": x.get("name"), "area": x.get("area"), "cuisine": x.get("cuisine"),
             "provider": x.get("provider"), "url": x.get("url")} for x in items]


def maps_link(place):
    """Google Maps search link for one favorite (name + area)."""
    import urllib.parse
    q = " ".join(str(place.get(k) or "") for k in ("name", "area", "address")).strip()
    return "https://maps.google.com/?q=" + urllib.parse.quote_plus(q)


def maps_list_links(items):
    return [{"name": x.get("name"), "maps": maps_link(x)} for x in items]


def kml(items, title="tabetai favorites"):
    """KML for Google My Maps import: one pin per favorite with coordinates."""
    import xml.sax.saxutils as sx
    pins = []
    for x in items:
        geo = x.get("geo") or {}
        if geo.get("lat") is None or geo.get("lon") is None:
            continue
        pins.append(
            "<Placemark><name>" + sx.escape(str(x.get("name") or "")) + "</name>"
            "<description>" + sx.escape(str(x.get("url") or "")) + "</description>"
            f"<Point><coordinates>{geo['lon']},{geo['lat']},0</coordinates></Point></Placemark>")
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>'
            + sx.escape(title) + "</name>" + "".join(pins) + "</Document></kml>")
