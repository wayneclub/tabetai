"""OpenTable as a source of recommendations: its own list and ratings, and one page per restaurant."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.integration.combined import OtherSources, with_own_photos
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import opentable

PAGE = """<script type="application/ld+json">{"@type": "Restaurant", "name": "Sample Grill - NYC", "telephone": "(212) 555-0100",
    "priceRange": "$31 to $50", "aggregateRating": {"ratingValue": 4.6, "reviewCount": 900}}</script>"""


def listed(number, cuisine):
    return {"restaurantId": number, "name": f"Sample {number}", "coordinates": {"latitude": 40.71, "longitude": -74.0},
            "neighborhood": {"name": "Tribeca"}, "primaryCuisine": {"name": cuisine},
            "statistics": {"reviews": {"allTimeTextReviewCount": 900, "ratings": {"overall": {"rating": 4.6}}}}}


def listing(asked, *shops, **query):
    catalog, terms = opentable.create_catalog(), []

    def answer(variables, site):
        terms.append((variables["originalTerm"], site))
        return {"data": {"restaurantSearchV2": {"searchResults": {"restaurants": list(shops)}}}}

    with (patch.object(catalog, "_listing_payload", side_effect=answer),
          patch.object(opentable, "_area_center", return_value={"lat": 40.71, "lng": -74.0})):
        return catalog.listing(SearchQuery(genre=asked, **query)), terms


class ListingTest(TestCase):
    def test_a_list_has_its_own_ratings_and_says_which_cuisine_is_proven(self):
        rows, terms = listing("hot_pot", listed(1001, "Hot Pot"), listed(1002, "French"), area="New York", market="US")
        self.assertEqual(terms, [("hot pot", "www.opentable.com")])
        self.assertEqual([(r["rating"], r["reviews"], r["area_genre"]) for r in rows],
                         [(4.6, 900, "Tribeca / Hot Pot"), (4.6, 900, "Tribeca / French")])
        self.assertEqual([r.get("word_listed") for r in rows], [True, None])

    def test_a_word_that_is_no_cuisine_label_keeps_the_whole_list(self):
        rows, _ = listing("brunch", listed(1001, "American"), listed(1002, "French"), area="New York", market="US")
        self.assertTrue(all(r["genre_listed"] and "word_listed" not in r for r in rows))
        rows, _ = listing("french", listed(1001, "フランス料理"), listed(1002, "日本料理"), area="銀座", market="JP")
        self.assertEqual([(r["id"], r["genre_listed"]) for r in rows], [("1001", True)])

    def test_another_city_abroad_is_left_out(self):
        there = {**listed(1002, "French"), "coordinates": {"latitude": 41.07, "longitude": -74.0}}  # 40 km north
        rows, _ = listing("french", listed(1001, "French"), there, area="New York", market="US")
        self.assertEqual([r["id"] for r in rows], ["1001"])

    def test_a_place_put_on_the_middle_of_the_city_needs_an_address_there(self):
        rows = [{"id": name, "geo": {"lat": lat, "lng": 55.27}, "address": address} for name, lat, address in (
            ("abu dhabi", 25.2, "Galleria Mall, Abu Dhabi"), ("dubai", 25.2, "DIFC, Dubai"), ("placed", 25.21, "Somewhere"))]
        near = opentable._nearby(rows, {"lat": 25.2, "lng": 55.27}, "Dubai", "AE")
        self.assertEqual([row["id"] for row in near], ["dubai", "placed"])

    def test_japan_is_asked_in_japanese(self):
        rows, terms = listing("sushi", area="銀座", market="JP")
        self.assertEqual((rows, terms), ([], [("寿司", "www.opentable.jp")]))

    def test_another_cuisine_nearby_does_not_replace_the_asked_one_in_japan(self):
        with patch.object(opentable, "_within", side_effect=lambda rows, *_: rows):
            for asked, cuisine, kept in (("izakaya", "日本料理", 0), ("kaiseki", "日本料理", 1), ("italian", "イタリア料理", 1)):
                self.assertEqual(len(listing(asked, listed(1001, cuisine), listed(1002, "ステーキ"), area="銀座", market="JP")[0]), kept, asked)

    def test_places_far_from_a_japanese_district_are_left_out(self):
        def at(number, lat, count=5):
            shop = listed(number, "寿司")
            shop["statistics"]["reviews"]["allTimeTextReviewCount"] = count
            return {**shop, "coordinates": {"latitude": lat, "longitude": 139.764}}
        shops = [at(1001, 35.672), at(1002, 35.70), at(1003, 35.90), at(1004, 35.672, 0)]
        with patch.object(opentable.OpenTableCatalog, "_listing_payload",
                          return_value={"data": {"restaurantSearchV2": {"searchResults": {"restaurants": shops}}}}):
            catalog, query = opentable.create_catalog(), SearchQuery(area="銀座", genre="sushi")
            self.assertEqual([(r["id"], r["rating"]) for r in catalog.listing(query)], [("1001", 4.6)])
            self.assertEqual([(r["id"], r["rating"]) for r in catalog.search(query)], [("1001", 4.6), ("1002", 4.6), ("1004", None)])
            self.assertEqual([r["id"] for r in catalog.listing(SearchQuery(area="東京", genre="sushi"))], ["1001", "1002"])

    def test_the_shortlist_reads_the_page_and_reviews_and_leaves_the_photos(self):
        catalog = opentable.create_catalog()
        row = {"name": "Sample Grill", "url": "https://www.opentable.com/restaurant/profile/1001", "photo_urls": ["https://p.example/list"]}
        with (patch.object(opentable.browser_http, "get_session") as session,
              patch.object(catalog, "photo_gallery", return_value={"photos": [
                  {"url": "https://p.example/diner", "source": "Diner", "category": "food"},
                  {"url": "https://p.example/room", "source": "Restaurant", "category": "interior"},
                  {"url": "https://p.example/1", "source": "Restaurant", "category": "food"}]}) as gallery,
              patch.object(catalog, "reviews", return_value={"reviews": [
                  {"rating": 5, "text": "Good steak.", "dined_at": "2026-12-20T19:00:00-05:00"}, {"rating": 4, "text": ""}]})):
            session.return_value.fetch_text.return_value = 200, PAGE
            info = catalog.enrich_shortlist(row, "tw", on_photos=self.fail)
            gallery.assert_not_called()
            own = ["https://p.example/1", "https://p.example/room"]
            shown = with_own_photos(catalog, row, info, "tw")
            self.assertEqual((shown["hero_photo_url"], shown["hero_photo_urls"]), (own[0], own))
            self.assertEqual(catalog.enrich_for_ranking(row, "tw")["hero_photo_urls"], own)
            gallery.return_value = {}
            self.assertEqual(with_own_photos(catalog, row, info, "tw")["hero_photo_urls"], [])
            gallery.side_effect = opentable.HTTPError("https://p.example", 403, "refused", None, None)
            self.assertEqual(with_own_photos(catalog, row, info, "tw")["hero_photo_urls"], [])
        self.assertEqual((info["name"], info["rating"], info["reviews"], info["price_text"], info["telephone"]),
                         ("Sample Grill", 4.6, 900, "$31–50", "(212) 555-0100"))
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
