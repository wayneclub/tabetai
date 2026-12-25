"""OMAKASE takes part when the wish is for counter dining or an expensive meal, and only then."""

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from tabetai.application.integration.combined import OtherSources, Routed
from tabetai.domain.cuisines import cuisine_id
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.adapters import omakase
from tabetai.providers.adapters.tabelog import _search_filters
from test_mixed_search import Search, listed
from test_omakase import DETAIL_HTML


def card(slug, name, label):
    return (f"<div class='c-restaurant_item'><a href=\"/r/{slug}\"><h3 class='c-restaurant_item_title'>{name}</h3>"
            f"<span>{label}</span></a></div>")


LIST = card("aa100001", "鮨 見本", "寿司 / 東京都") + card("bb200002", "鮨 横浜見本", "寿司 / 神奈川県")
PLACE = {"name": "鮨 見本(銀座)", "address": "東京都中央区銀座1-2-3 見本ビル 2F", "geo": {"lat": 35.67, "lng": 139.77}}


class HighEndTest(TestCase):
    def setUp(self):
        self.asked = []

        def fetch(url, **_):
            self.asked.append(url)
            return LIST if "/r?" in url else DETAIL_HTML
        for target in (patch.object(omakase.browser_http, "fetch_plain", side_effect=fetch),
                       patch.dict("os.environ", {"OMAKASE_API_TOKEN": ""})):
            target.start()
            self.addCleanup(target.stop)
        self.catalog = omakase.create_catalog()

    def state(self, **query):
        try:
            self.catalog.listing(SearchQuery(**query))
        except ValueError as error:
            return error.payload["reason"]
        return "ok"

    def test_it_is_searched_beside_tabelog(self):
        self.assertIn("omakase", registry.names("search"))
        self.assertTrue(registry.resolve("omakase").profile.joins)

    def test_the_wish_decides_whether_it_is_asked(self):
        for wish in ({"genre": "sushi"}, {"genre": "kaiseki"}, {"genre": "omakase"}, {"genre": "french", "spend": 20000},
                     {"spend": 30000}, {"keyword": "高級"}):
            self.assertEqual(self.state(area="東京", **wish), "ok", wish)
        self.asked.clear()
        for wish in ({"genre": "ramen"}, {"genre": "ramen", "spend": 30000}, {"genre": "sushi", "spend": 4000},
                     {"genre": "french"}, {"genre": "cafe", "spend": 20000}, {}):
            self.assertEqual(self.state(area="東京", **wish), "no_cuisine", wish)
        self.assertEqual(self.state(area="どこか", genre="sushi"), "no_area")
        self.assertEqual(self.asked, [])

    def test_a_district_is_searched_in_its_own_region(self):
        for area, code in (("銀座", "kanto"), ("祇園", "kansai"), ("金沢", "chubu"), ("仙台", "tohoku"), ("福岡", "kyushu")):
            self.catalog.listing(SearchQuery(area=area, genre="sushi"))
            self.assertIn(f"area={code}", self.asked[-1], area)

    def test_the_list_only_names_the_prefecture_so_a_district_offers_none_by_itself(self):
        rows = self.catalog.listing(SearchQuery(area="東京", genre="sushi"))
        self.assertEqual([(r["name"], r["area_genre"]) for r in rows], [("鮨 見本", "東京都 / 寿司")])
        rows = self.catalog.listing(SearchQuery(area="銀座", genre="sushi"))
        self.assertEqual([(r["name"], r["area_genre"]) for r in rows], [("鮨 見本", None)])

    def test_a_tabelog_place_gets_its_proven_booking_page(self):
        others = OtherSources({"omakase": self.catalog}, SearchQuery(area="銀座", genre="sushi"))
        self.assertTrue(others.arrived(5))
        row = {"provider": "tabelog", "url": "https://tabelog.com/1", **PLACE}
        self.assertEqual(others.also_on(row, {}, "tw"), [{"provider": "omakase", "url": "https://omakase.in/r/aa100001"}])
        self.assertEqual(others.new_places([]), [])
        far = {**row, "address": "大阪府大阪市北区梅田1-2-3", "geo": {"lat": 34.7, "lng": 135.5}}
        self.assertEqual(others.also_on(far, {}, "tw"), [])

    def test_unknown_seats_are_never_full(self):
        others = OtherSources({"omakase": self.catalog}, SearchQuery(area="東京", genre="sushi"))
        self.assertFalse(others.lists_times("omakase"))
        with self.assertRaises(ValueError):
            Routed(self.catalog, {"omakase": self.catalog}).availability_slots({"provider": "omakase", "url": "x"}, "2027-01-19")

    def test_the_words_people_use_are_known(self):
        for word in ("omakase", "無菜單料理", "おまかせ", "오마카세"):
            self.assertEqual(cuisine_id(word), "omakase", word)
        self.assertEqual(cuisine_id("板前壽司"), "sushi")
        self.assertEqual(_search_filters(SimpleNamespace(area="銀座", genre="omakase"))[1]["genre_name"], "sushi")


class OnMeritTest(Search):
    def test_an_expensive_place_can_be_a_card(self):
        catalog = omakase.create_catalog()
        catalog.name, own = "omakase", catalog.listing
        with patch.object(omakase.browser_http, "fetch_plain", side_effect=lambda url, **_: LIST if "/r?" in url else DETAIL_HTML), \
                patch.object(catalog, "listing", side_effect=lambda _: own(SearchQuery(area="東京", genre="sushi"))):
            found = self.search([listed(1, 3.2, 60)], catalog, area="東京", genre="sushi", budget=30000)
        mine = next(r for r in found if r["provider"] == "omakase")
        self.assertEqual((mine["name"], mine["url"]), ("鮨 見本", "https://omakase.in/r/aa100001"))
