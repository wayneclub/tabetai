"""Places by name from OpenStreetMap's public search. It sells and rates nothing: it only says who has a name, and where."""
import json
import urllib.parse
import urllib.request

from tabetai.ports.catalog import SearchQuery
from tabetai.providers.transport import web

SEARCH = "https://nominatim.openstreetmap.org/search?"
CREDIT = "© OpenStreetMap contributors"
_FOOD = {"restaurant", "cafe", "bar", "pub", "fast_food", "food_court", "biergarten", "ice_cream", "bakery"}
_MOST_BYTES = 1_000_000


class OpenStreetMap:
    """The part of a catalog that a witness needs (`booking_compare._witness`)."""

    def by_name(self, query: SearchQuery):
        """Places to eat with every word of the name in the country, near the asked area first."""
        url = SEARCH + urllib.parse.urlencode({
            "q": f"{query.keyword}, {query.area}", "countrycodes": (query.market or "").lower(), "format": "jsonv2",
            "layer": "poi", "limit": 10, "extratags": 1, "namedetails": 1, "accept-language": "en"})
        text = web.kept(url)
        if text is None:
            with web.urlopen(urllib.request.Request(url, headers={"User-Agent": "restaurant-name-lookup/1.0"}), 6) as response:
                text = response.read(_MOST_BYTES).decode("utf-8")
            web.keep(url, text)
        rows = [_row(item) for item in json.loads(text) if item.get("type") in _FOOD and item.get("name")]
        return rows[:query.limit or 5]

    def identity(self, row, locale="en"):
        return row


def _row(item):
    tags, names = item.get("extratags") or {}, item.get("namedetails") or {}
    return {"provider": "openstreetmap", "name": item["name"], "name_en": names.get("name:en"),
            "url": f"https://www.openstreetmap.org/{item['osm_type']}/{item['osm_id']}",
            "address": item["display_name"].removeprefix(item["name"]).lstrip(", "),
            "telephone": tags.get("phone") or tags.get("contact:phone"),
            "geo": {"lat": float(item["lat"]), "lng": float(item["lon"])}, "credit": CREDIT}
