"""What a search needs in every country: a direction for the host, a local time, labels it can read, and a pause at a check page."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.providers.markets import market_of, resolve_destination
from tabetai.application.search import regional
from tabetai.domain.destination import resolve
from tabetai.domain.market_directory import MARKET_DIRECTORY, TIME_ZONES
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.clients import openrice
from tabetai.providers.markets import _ROUTES
from tabetai.providers.transport.cooldown import Cooldown


class EveryCountryTest(TestCase):
    def test_the_host_can_choose_on_the_first_platform_of_every_country(self):
        plan = SimpleNamespace(menu_required=False, shortlist=10, output_count=5, page_limit=1)
        args = SimpleNamespace(muse_once=True, regional_alternatives=True, limit=5, skip_urls=["x"])
        areas = {"JP": "Tokyo"}
        for market, route in _ROUTES.items():
            catalog = registry.resolve(route["discover"].direct[0]).catalog()
            with patch.object(regional, "discover_pages", return_value=([], [])), patch.object(catalog, "search", return_value=[], create=True):
                found = regional.discover_with_region(
                    catalog, SearchQuery(area=areas.get(market, "Central"), genre="sushi", market=market), plan, None, 0, args, "any")
            self.assertIsNotNone(found[2], (market, catalog))

    def test_a_place_from_the_list_of_another_cuisine_is_not_taken_for_the_asked_one(self):
        def row(name, label):
            return {"name": name, "url": f"https://example.com/{name}", "id": name, "area_genre": f"Singapore / {label}",
                    "genre_listed": True, "word_listed": True}

        class Catalog:
            def search(self, query):
                return [row("sushi-shop", "Sushi takeaway"), row("grill", "Seafood")] if query.genre == "sushi" else []

        plan = SimpleNamespace(menu_required=False, shortlist=10, output_count=5, page_limit=1)
        args = SimpleNamespace(muse_once=True, regional_alternatives=True, limit=5, skip_urls=["x"])
        with patch.object(regional, "discover_pages", return_value=([row("asked", "Fish and seafood")], [])), \
                patch.object(regional, "_other_lists", return_value=(
                    regional._other_lists(SearchQuery(genre="seafood"), "x/y")[0], [{"genre": "sushi"}])):
            rows, _, _, local, _ = regional.discover_with_region(
                Catalog(), SearchQuery(area="Singapore", genre="seafood", market="SG"), plan, None, 0, args, "any")
        self.assertEqual([r["name"] for r in rows], ["asked", "grill"])
        self.assertTrue(rows[0]["word_listed"])
        self.assertEqual([r["name"] for r in local], ["sushi-shop", "grill"])

    def test_a_country_with_one_local_time_can_be_searched_for_a_date(self):
        self.assertLessEqual(set(TIME_ZONES), set(MARKET_DIRECTORY))
        for zone in TIME_ZONES.values():
            ZoneInfo(zone)
        self.assertEqual({country for country in MARKET_DIRECTORY if country not in TIME_ZONES},
                         {"AU", "BR", "CA", "ID", "MX", "PT", "US"})
        for area, market, zone in (("澳門", None, "Asia/Macau"), ("吉隆坡", None, "Asia/Kuala_Lumpur"), ("胡志明市", None, "Asia/Ho_Chi_Minh"),
                                   ("峇里島", None, "Asia/Makassar"), ("里斯本", None, "Europe/Lisbon"), ("曼哈頓", None, "America/New_York"),
                                   ("邁阿密", "US", "America/New_York"), ("Wien", "AT", "Europe/Vienna"), ("澳門氹仔", None, "Asia/Macau")):
            self.assertEqual(resolve(area, market)["timezone"], zone, area)
        self.assertIsNone(resolve("Springfield Center", "US")["timezone"])

    def test_a_sushi_bar_under_a_wide_label_comes_before_another_kitchen(self):
        intent = regional._other_lists(SearchQuery(genre="sushi"), "openrice/中環")[0]

        def near(name, label, **row):
            return intent.nearness({"name": name, "area_genre": f"中環 / {label}", **row})

        self.assertEqual([near(name, "日本菜") for name in ("鮨．齋藤", "寿し雲隠", "燒烤堂")], [0, 0, 1])
        self.assertEqual(near("Zuma", "Japanese"), 1)
        for label in ("泰國菜", "閩菜 (福建)", "粵菜 (廣東)", "意大利菜", "韓國菜"):
            self.assertEqual(near("範例", label, genre_listed=True), 3, label)
        curry = regional._other_lists(SearchQuery(genre="curry"), "Manchester")[0]
        kinds = {"Indian": 1, "British": 2}  # a text search for curry gives both
        self.assertEqual({kind: curry.nearness({"name": "A", "area_genre": f"Manchester / {kind}", "genre_listed": True}) for kind in kinds}, kinds)

    def test_a_check_page_in_place_of_data_pauses_the_platform(self):
        class Page:
            headers = {}

            def __init__(self, body):
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self, _):
                return self.body

        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"TABETAI_PAUSE_DIR": tmp}), \
                patch("tabetai.providers.transport.keepalive.warm_host"):
            with patch("urllib.request.urlopen", return_value=Page(json.dumps({"paginationResult": {"results": []}}).encode())):
                self.assertEqual(openrice.search(what="sushi")["restaurants"], [])
            with patch("urllib.request.urlopen", return_value=Page(b"<html>\n<head></head></html>")) as sent:
                for _ in range(2):
                    with self.assertRaises(HTTPError) as refused:
                        openrice.search(what="sushi")
                    self.assertEqual(refused.exception.code, 429)
            self.assertEqual(sent.call_count, 1)
            self.assertGreater(Cooldown("openrice").remaining(), 0)


class BigCitiesTest(TestCase):
    def test_big_cities_are_known_by_name(self):
        for market, names in {"AT": "Vienna|維也納|维也纳", "CZ": "Prague|布拉格", "ES": "馬德里|Seville", "CH": "Zurich|蘇黎世",
                              "TR": "Istanbul|伊斯坦堡", "IN": "Mumbai|孟買|Mumbai, IN", "NZ": "Queenstown|皇后鎮",
                              "BR": "Rio de Janeiro|聖保羅", "US": "Hawaii|奧蘭多|聖地牙哥|華盛頓", "GU": "關島",
                              "DE": "Berlin, DE", "GE": "Tbilisi, Georgia"}.items():
            for name in names.split("|"):
                found = resolve_destination(name)
                self.assertEqual(found["market"], market, name)
                self.assertTrue(found["timezone"], name)

    def test_a_state_after_the_city_means_the_united_states(self):
        for name in ("Vienna, Virginia", "Vienna, VA", "Athens, Georgia", "Athens, GA", "Lima, Ohio", "Geneva, NY",
                     "Rome, New York", "Vancouver, Washington"):
            self.assertEqual(resolve_destination(name)["market"], "US", name)
            self.assertEqual(market_of(name), "US", name)

    def test_a_name_that_two_places_share_is_still_asked_about(self):
        for name in ("Portland", "Springfield", "普吉", "漢堡"):
            with self.assertRaises(ValueError, msg=name):
                resolve_destination(name)
