"""Favorites: local list, taste profile, nearby and sharing helpers.

Pure code so every install behaves the same; the host only presents.
Storage is a local JSON file the caller owns; nothing leaves the device.
"""
import json
import math
import re
from collections import Counter
from pathlib import Path

from tabetai.domain.platforms import DEFAULT


def rating(item):
    """The rating to show. `rating_from` names the platform unless it is the main one: scales differ."""
    if item.get("rating"):
        platform = item.get("rating_source") or item.get("provider") or DEFAULT
        value = item["rating"]
    else:
        platform, value = item.get("provider"), item.get("source_rating")
    return {"rating": value, **({"rating_from": platform} if value and platform != DEFAULT else {})}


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
             "address": x.get("address"), **rating(x),
             "provider": x.get("provider"), "url": x.get("url"), "maps": maps_link(x)}
            for x in items]


def maps_link(place):
    """Google Maps search link for one favorite (name + area)."""
    import urllib.parse
    q = " ".join(str(v or "") for v in (place.get("name"), _area(place), place.get("address"))).strip()
    return "https://maps.google.com/?q=" + urllib.parse.quote_plus(q)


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
