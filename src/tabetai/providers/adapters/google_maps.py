"""Google Maps as a list of places, in any country. Read-only, ratings only: no menus, prices or seats."""
from tabetai.domain.cuisines import CUISINES
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import google_places as client
from tabetai.providers.geography.places import area_point


def _row(place):
    return {
        "provider": "google_maps", "id": place["place_id"], "provider_id": f"google_maps:{place['place_id']}",
        "name": place["name"], "url": place["url"], "rating": place["rating"], "reviews": place["reviews"],
        "address": place["address"], "telephone": place["telephone"],
        "geo": {"lat": place["lat"], "lng": place["lng"]}, "description": place.get("about"),
    }


class GoogleMapsCatalog:
    """Only `search`. A place is found by position, because words alone find an area and not its restaurants."""

    def __init__(self, find=client.search):
        self._find = find

    def search(self, query: SearchQuery) -> list[dict]:
        if not query.area:
            raise ValueError("Google Maps needs an area.")
        japan = query.market == "JP"
        # A shop keeps the name it has at home. English is the fallback that Google fills best elsewhere.
        spoken = {"lang": "ja" if japan else "en", "country": query.market.lower()}
        near = area_point(query.area) if japan else None
        if not near:
            places = self._find(query.area, **spoken)
            if not places:
                raise ValueError(f"Google Maps does not know the area {query.area!r}.")
            near = {"lat": places[0]["lat"], "lng": places[0]["lng"]}
        cuisine = (CUISINES[query.genre][0] if japan else query.genre.replace("_", " ")) if query.genre in CUISINES else query.genre
        words = query.keyword or (query.dish[0] if query.dish else None) or cuisine or ("レストラン" if japan else "restaurant")
        rows = [_row(place) for place in self._find(words, near, **spoken)]
        return [r for r in rows if not (query.min_rating and r["rating"] and r["rating"] < query.min_rating)][:query.limit]


def create_catalog():
    return GoogleMapsCatalog()
