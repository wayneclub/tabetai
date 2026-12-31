"""Every country a platform declares is routed, or its absence has a recorded reason."""
from argparse import Namespace
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.search.availability import vacancy
from tabetai.providers import markets, registry
from tabetai.providers.adapters.chope import ChopeCatalog
from tabetai.providers.adapters.resy import ResyCatalog
from tabetai.providers.adapters.thefork import TheForkCatalog
from tabetai.providers.adapters.tripadvisor import TripadvisorCatalog
from tabetai.providers.adapters.yelp import YelpCatalog
from tabetai.providers.clients import eatigo, thefork
from tabetai.providers.markets import route, select_provider
from tabetai.providers.profiles import PROFILES
from tabetai.providers.transport.cooldown import Cooldown
from tabetai.ports.catalog import SearchQuery

# Declared for explicit use only. Remove a line when its market joins a route.
NOT_ROUTED = {
    ("inline", "JP"): "Japan's route has no Google place id for an exact match",
    ("chope", "CN"): "listing rows carry no rating or address to rank or match by",
    ("opentable", "KR"): "Seoul returned a distant namesake only",
}


class CityScopeTest(TestCase):
    def test_thefork_never_substitutes_another_city(self):
        self.assertEqual(thefork.resolve_city_point("Venice, Italy"), thefork.CITY_POINTS["venice"])
        for market, area in (("FR", "Paris"), ("FR", "Nice, France"), ("IT", "威尼斯"), ("PT", "Lisbon")):
            self.assertTrue(TheForkCatalog().supports_area(market, area), area)
        for market, area in (("FR", "Reims"), ("GB", "Rome"), ("GB", "Soho, London"), ("US", "Paris")):
            self.assertFalse(TheForkCatalog().supports_area(market, area), area)
            self.assertEqual(TheForkCatalog().listing(SearchQuery(area=area, market=market)), [])


class OtherCityTest(TestCase):
    """A platform without the asked city stays out. It never answers with the main city of the country."""

    def supports(self, name, market, area):
        return registry.resolve(name).module.create_catalog().supports_area(market, area)

    def test_thefork_rows_carry_the_facts_that_match_a_place_across_platforms(self):
        from tabetai.providers.adapters.thefork import normalize_seo_row
        self.assertIn("geolocation", thefork.QUERY_SEO_LIST)
        row = normalize_seo_row({"legacyId": 1, "name": "Demo", "servesCuisine": "Tuscan",
                                 "geolocation": {"latitude": 43.7, "longitude": 11.2},
                                 "address": {"street": "Via Demo, 5r", "zipCode": "50122", "locality": "Firenze", "country": "Italy"}})
        self.assertEqual(row["geo"], {"lat": 43.7, "lng": 11.2})
        self.assertEqual(row["address"], "Via Demo, 5r, 50122, Firenze, Italy")


class WiderListTest(TestCase):
    def test_thefork_reads_on_past_the_nearest_twenty(self):
        catalog = TheForkCatalog()
        asked = []

        def seo(*_, exclude_uuids=None, **__):
            asked.append(list(exclude_uuids or []))
            start = len(exclude_uuids or [])
            rows = [{"restaurant": {"id": f"u{i}", "legacyId": i + 1, "name": f"Demo {i}", "servesCuisine": "Italian"}}
                    for i in range(start, min(start + 20, 45))]
            return {"SeoCrossSellRestaurants": {"seoCrossSellRestaurants": {"list": rows}}}

        query = SearchQuery(area="Florence", market="IT")
        with patch.object(catalog._client, "fetch_seo_list", side_effect=seo):
            pages = [catalog.listing_page(query, page) for page in (1, 2, 3)]
        self.assertEqual([len(rows) for rows, _ in pages], [20, 20, 5])
        self.assertEqual([last for _, last in pages], [2, 3, 3])
        self.assertEqual(len({row["name"] for rows, _ in pages for row in rows}), 45)
        self.assertEqual(len(asked[-1]), 40)

    def test_thefork_covers_the_measured_cities(self):
        for market, area in (("BE", "Antwerp"), ("BE", "安特衛普"), ("PL", "Krakow"), ("ES", "Málaga"), ("DE", "漢堡"), ("SE", "Göteborg"),
                             ("GB", "Edinburgh, Scotland"), ("IT", "波隆那"), ("NL", "鹿特丹")):
            self.assertTrue(TheForkCatalog().supports_area(market, area), area)


class TenPointRatingTest(TestCase):
    def test_a_score_out_of_ten_is_read_and_shown_as_one(self):
        from tabetai.domain.platforms import five_point, meets
        from tabetai.domain.signals import _quality_tags
        from tabetai.presentation.muse.ratings import Rating
        self.assertEqual(five_point("thefork", 9.4), 4.7)
        self.assertEqual(five_point("yelp", 4.5), 4.5)
        self.assertNotIn("excellent", _quality_tags({"provider": "thefork", "rating": 6.0}))
        self.assertIn("excellent", _quality_tags({"provider": "thefork", "rating": 9.0}))
        self.assertTrue(meets("thefork", 9.0, 4.5))
        self.assertFalse(meets("thefork", 8.0, 4.5))
        self.assertFalse(meets("thefork", 8.0, 9))
        self.assertEqual(Rating("TheFork", 9.4, 10, "thefork").text, "9.4/10")
        self.assertEqual(Rating("Yelp", 4.5, 10, "yelp").text, "4.50")

    def test_the_average_price_of_thefork_is_the_price_of_the_place(self):
        from tabetai.domain.spend import normalize_price
        from tabetai.providers.adapters.thefork import normalize_seo_row
        money = {"value": 5000, "currency": {"isoCurrency": "EUR", "decimalPosition": 2}}
        row = normalize_seo_row({"legacyId": 1, "name": "Demo", "avgPrice": money})
        spend = normalize_price({**row, "market": "FR"}, "FR", "dinner", "thefork")
        self.assertEqual((spend.kind, spend.low, spend.high, row["price_text"]), ("amount", 50, 50, "€50"))


class CombinedSearchTest(TestCase):
    def test_thefork_rows_reach_the_combined_list(self):
        from tabetai.application.integration.combined import OtherSources
        listed = {"legacyId": 1, "name": "Demo", "slug": "demo", "servesCuisine": "German",
                  "aggregateRatings": {"thefork": {"ratingValue": 9.1, "reviewCount": 300}}}
        answer = {"SeoCrossSellRestaurants": {"seoCrossSellRestaurants": {"list": [{"restaurant": listed}]}}}
        catalog = TheForkCatalog()
        with patch.object(catalog._client, "fetch_seo_list", return_value=answer):
            sources = OtherSources({"thefork": catalog}, SearchQuery(area="Berlin", market="DE"))
            self.assertTrue(sources.wait_pages(5))
        self.assertEqual(sources.report()["thefork"], "ok")
        self.assertEqual([row["name"] for row in sources._rows["thefork"]], ["Demo"])

    def test_a_thefork_page_gives_the_card_its_menu(self):
        from tabetai.providers.adapters import thefork as adapter
        dish = {"name": "Ribollita", "price": 12.0, "currency": "EUR", "price_text": "€12"}
        with patch.object(adapter, "_extract_menu", return_value=([{"name": "Primi", "items": [dish]}], [], [])):
            info = adapter.normalize_detail_bundle("1", {"RestaurantDetail": {"restaurant": {"legacyId": 1, "name": "Demo"}}})
        self.assertEqual([item["name"] for item in info["menu"]], ["Ribollita"])
        self.assertEqual(info["menu_status"], "loaded")


class SeatsAbroadTest(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict("os.environ", TABETAI_PAUSE_DIR=folder))

    def test_thefork_rows_name_their_cuisine(self):
        from tabetai.providers.adapters.thefork import normalize_seo_row
        row = normalize_seo_row({"legacyId": 1, "name": "Demo", "servesCuisine": "French",
                                 "attributes": {"formattedShortAddress": "75004, Paris"}})
        self.assertEqual((row["cuisine"], row["area_genre"]), ("French", "75004, Paris / French"))
