"""OpenTable as a source of recommendations abroad: its places come from the booking links on Google Maps."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.integration.combined import OtherSources
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import google_maps, opentable

PAGE = """<script type="application/ld+json">{"@type": "Restaurant", "name": "Sample Grill", "telephone": "(212) 555-0100",
    "priceRange": "$31 to $50", "aggregateRating": {"ratingValue": %s, "reviewCount": 900}}</script>"""


def place(n, link, kinds=("Steak house",), **more):
    return {"place_id": f"ChIJ{n:023d}", "name": f"Sample Grill {n}", "url": f"https://maps.example/{n}", "rating": 4.2,
            "reviews": 80, "address": f"{n} Main St", "telephone": None, "lat": 40.71 + n / 100, "lng": -74.0,
            "kinds": list(kinds), "site": None, "booking": [link] if link else [], **more}


PLACES = [place(1, "https://www.opentable.com/restaurant/profile/1001"), place(2, None),
          place(3, "https://www.opentable.com/r/by-name"), place(4, "https://www.opentable.com/restaurant/profile/1004")]
QUERY = SearchQuery(area="New York", genre="steakhouse", market="US", limit=5)


def catalog(asked=None):
    def find(words, near=None, **_):
        if asked is not None:
            asked.append(words)
        return PLACES
    return opentable.OpenTableCatalog(places=google_maps.GoogleMapsCatalog(find))


def pages(rating=4.6):
    session = patch.object(opentable.browser_http, "get_session")
    session.start().return_value.fetch_text.return_value = 200, PAGE % rating
    return session


class ListingTest(TestCase):
    def test_places_that_book_there_are_listed_as_its_own_without_googles_rating(self):
        asked = []
        rows = catalog(asked).listing(QUERY)
        self.assertEqual([row["id"] for row in rows], ["1001", "1004"])
        self.assertEqual((rows[0]["provider"], rows[0]["name"], rows[0]["url"], rows[0]["area_genre"]),
                         ("opentable", "Sample Grill 1", "https://www.opentable.com/restaurant/profile/1001", "New York / Steak house"))
        self.assertIsNone(rows[0]["rating"])
        self.assertTrue(rows[0]["genre_listed"])
        self.assertIn("steakhouse opentable", asked)

    def test_a_search_led_by_opentable_brings_its_own_ratings_best_first_and_keeps_the_floor(self):
        session = pages()
        self.addCleanup(session.stop)
        rows = catalog().search(QUERY)
        self.assertEqual([(r["rating"], r["reviews"]) for r in rows], [(4.6, 900)] * 2)
        self.assertEqual(catalog().search(SearchQuery(area="New York", genre="steakhouse", market="US", min_rating=4.8)), [])

    def test_a_name_is_still_looked_up_by_name(self):
        found = catalog()
        with (patch.object(found, "_named", return_value=[{"name": "Sample Grill"}]) as named,
              patch.object(opentable, "_area_center", return_value={"lat": 1, "lng": 1})):
            self.assertEqual(found.search(SearchQuery(area="New York", keyword="Sample Grill", market="US")), [{"name": "Sample Grill"}])
        named.assert_called_once()

    def test_the_shortlist_reads_the_page_photos_and_reviews(self):
        session = pages()
        self.addCleanup(session.stop)
        found = catalog()
        row, seen = found.listing(QUERY)[0], []
        with (patch.object(found, "photo_gallery", return_value={"photos": [{"url": "https://p.example/1"}]}),
              patch.object(found, "reviews", return_value={"reviews": [
                  {"rating": 5, "text": "Good steak.", "dined_at": "2026-12-20T19:00:00-05:00"}, {"rating": 4, "text": ""}]})):
            info = found.enrich_shortlist(row, "tw", on_photos=seen.extend)
        self.assertEqual((info["rating"], info["reviews"], info["price_text"]), (4.6, 900, "$31–50"))
        self.assertEqual((info["name"], info["hero_photo_urls"], seen), ("Sample Grill 1", ["https://p.example/1"],) + (["https://p.example/1"],))
        self.assertEqual(info["reviews_recent"], [{"rating": 5, "excerpt": "Good steak.", "date": "2026-12-20"}])


class OnePageEachTest(TestCase):
    def test_a_partner_is_never_asked_about_its_own_row(self):
        asked = []

        def partner(name):
            return SimpleNamespace(counterpart=lambda place, *_: asked.append(name) or {"url": f"https://{name}.example/1"})

        others = OtherSources({}, SearchQuery(area="New York", market="US"),
                              partners={"opentable": partner("opentable"), "resy": partner("resy")})
        row = {"name": "Sample Grill", "url": "https://www.opentable.com/restaurant/profile/1001", "provider": "opentable"}
        self.assertEqual([page["provider"] for page in others.matches(row, {}, "tw")], ["resy"])
        self.assertEqual(asked, ["resy"])
