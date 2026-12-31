"""The country of a place decides which platforms are asked."""
import contextlib
import io
import json
import os
import tempfile
from datetime import datetime
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from tabetai import cli, entry
from tabetai.domain.destination import _LOCALITIES, destination, time_zone
from tabetai.commands.arguments import parse_args
from tabetai.providers import registry
from tabetai.providers.geography.places import PLACES
from tabetai.providers.geography.tabelog_areas import AREA_NAMES, area_path
from tabetai.providers.markets import choose, market_of, resolve_destination


class DestinationTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"TABETAI_PAUSE_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def test_places_abroad_in_several_languages(self):
        for country, names in {"US": ("New York", "East Village, New York, NY", "紐約東村", "ニューヨーク", "뉴욕", "LA", "洛杉磯"),
                               "TW": ("台北 大安區", "Taiwan", "西門町", "台中", "新北", "高雄", "屏東"), "KR": ("Seoul", "仁川", "釜山", "ソウル", "首爾", "성수동", "弘大"),
                               "TH": ("Bangkok", "曼谷", "Phuket", "清邁", "Sukhumvit", "Pattaya", "清萊"),
                               "HK": ("Hong Kong", "香港", "尖沙咀", "Causeway Bay", "銅鑼灣", "中環"), "GB": ("Soho London",)}.items():
            for name in names:
                self.assertEqual(market_of(name), country, name)

    def test_japanese_places_stay_in_japan(self):
        for name in ("銀座", "Ginza", "Little Korea", "Chinatown Yokohama", "京都 高雄", "宝塚 仁川", "台東", "江南", "大田", "中国地方", "ラ・パリ", "無名駅", "", None):
            self.assertEqual(market_of(name), "JP", name)
        known = {*PLACES, *(name for group in AREA_NAMES.values() for name in group)}
        self.assertEqual([name for name in known if destination(name)], [])

    def test_the_named_country_decides_for_a_city_that_two_countries_have(self):
        from tabetai.domain.destination import resolve

        for area, market, zone in (("San Jose, Costa Rica", "CR", "America/Costa_Rica"), ("San Jose", "US", "America/Los_Angeles"),
                                   ("Tbilisi, Georgia", "GE", "Asia/Tbilisi"), ("Atlanta, Georgia", "US", "America/New_York")):
            found = resolve(area)
            self.assertEqual((found["market"], found["timezone"]), (market, zone), area)
        with self.assertRaises(ValueError):
            resolve("San Jose, Mexico")

    def test_kaohsiung_alone_is_the_city_in_taiwan(self):
        from tabetai.providers.markets import resolve_destination
        found = resolve_destination("高雄")
        self.assertEqual((found["market"], found["timezone"]), ("TW", "Asia/Taipei"))
        with self.assertRaises(ValueError):
            resolve_destination("京都 高雄")

    def test_a_place_on_another_continent_is_not_an_answer(self):
        from tabetai.ports.catalog import SearchQuery
        from tabetai.providers.adapters.google_maps import GoogleMapsCatalog

        def place(name, lat, lng):
            return {"place_id": name, "name": name, "url": None, "rating": 4.5, "reviews": 50, "address": name, "telephone": None,
                    "lat": lat, "lng": lng, "kinds": ["Pizza restaurant"]}
        near, far = place("Djibouti", 11.59, 43.15), place("Midland, United States", 43.61, -84.24)
        other = place("Second in Djibouti", 11.6, 43.14)
        answers = {"Djibouti": [near], "pizza": [far, near], "pizza Djibouti": [near, other, far]}
        catalog = GoogleMapsCatalog(find=lambda words, *_, **__: answers[words])
        rows = catalog.search(SearchQuery(area="Djibouti", keyword="pizza", market="DJ", limit=5))
        self.assertEqual([row["name"] for row in rows], ["Djibouti", "Second in Djibouti"])

    def test_a_given_country_decides(self):
        self.assertEqual(market_of("Springfield", "US"), "US")
        self.assertEqual(market_of("Paris", "JP"), "JP")

    def test_each_country_gets_its_own_platform(self):
        self.assertEqual(choose("銀座"), ("JP", "tabelog"))
        self.assertEqual(choose("New York"), ("US", "google_maps"))
        self.assertEqual(choose("Seoul"), ("KR", "naver"))
        self.assertEqual(choose("Seoul", command="recommend"), ("KR", "naver"))
        self.assertEqual(choose("성수동", command="recommend"), ("KR", "naver"))
        self.assertEqual(choose("Bangkok"), ("TH", "wongnai"))
        self.assertEqual(choose("曼谷", command="recommend"), ("TH", "wongnai"))
        self.assertEqual(choose("Hong Kong"), ("HK", "openrice"))
        self.assertEqual(choose("Sukhumvit"), ("TH", "wongnai"))
        self.assertEqual(choose("Causeway Bay"), ("HK", "openrice"))
        self.assertEqual(choose("香港", command="recommend"), ("HK", "openrice"))
        self.assertEqual(choose("New York", provider="yelp"), ("US", "yelp"))
        self.assertEqual(choose("銀座", provider="tripadvisor"), ("JP", "tripadvisor"))
        self.assertEqual(choose("New York", provider="tripadvisor"), ("US", "tripadvisor"))
        self.assertEqual(choose("台北 大安區", provider="ifoodie"), ("TW", "ifoodie"))
        self.assertEqual(choose("西門町", provider="ifoodie"), ("TW", "ifoodie"))
        self.assertEqual(choose("Seoul", provider="naver"), ("KR", "naver"))
        self.assertEqual(choose("성수동", provider="naver"), ("KR", "naver"))
        self.assertEqual(choose("Seoul", provider="kakao"), ("KR", "kakao"))
        self.assertEqual(choose("성수동", provider="kakao"), ("KR", "kakao"))
        self.assertEqual(choose("Seoul", provider="catchtable"), ("KR", "catchtable"))
        self.assertEqual(choose("성수동", provider="catchtable"), ("KR", "catchtable"))
        self.assertEqual(choose("New York", provider="opentable"), ("US", "opentable"))
        self.assertEqual(choose("Bangkok", provider="wongnai"), ("TH", "wongnai"))
        self.assertEqual(choose("Hong Kong", provider="openrice"), ("HK", "openrice"))
        self.assertEqual(choose("Bangkok", provider="google_maps"), ("TH", "google_maps"))
        self.assertEqual(choose("Hong Kong", provider="google_maps"), ("HK", "google_maps"))
        self.assertEqual(choose("銀座", provider="google_maps"), ("JP", "google_maps"))

    def test_a_platform_that_is_wrong_for_the_country_is_refused_with_the_right_step(self):
        for area, provider, reason, step in (
            ("New York", "tabelog", "provider_not_in_country", "without --provider"),
            ("Seoul", "inline", "provider_not_in_country", "without --provider"),
            ("New York", "ifoodie", "provider_not_in_country", "without --provider"),
            ("New York", "naver", "provider_not_in_country", "without --provider"),
            ("New York", "kakao", "provider_not_in_country", "without --provider"),
            ("New York", "catchtable", "provider_not_in_country", "without --provider"),
            ("New York", "wongnai", "provider_not_in_country", "without --provider"),
            ("New York", "openrice", "provider_not_in_country", "without --provider"),
            ("Bangkok", "openrice", "provider_not_in_country", "without --provider"),
            ("Hong Kong", "wongnai", "provider_not_in_country", "without --provider"),
        ):
            with self.assertRaises(ValueError) as refused:
                choose(area, provider=provider)
            self.assertEqual(refused.exception.payload["reason"], reason)
            self.assertIn(step, refused.exception.payload["next_step"])

    def test_a_platform_without_ratings_abroad_does_not_rank_places(self):
        with self.assertRaises(ValueError) as refused:
            choose("New York", provider="tripadvisor", command="recommend")
        self.assertEqual(refused.exception.payload["reason"], "no_ratings")
        self.assertEqual(choose("New York", provider="google_maps", command="recommend"), ("US", "google_maps"))
        self.assertEqual(choose("New York", provider="yelp", command="recommend"), ("US", "yelp"))
        self.assertEqual(choose("Seoul", provider="naver", command="recommend"), ("KR", "naver"))
        self.assertEqual(choose("Seoul", provider="kakao", command="recommend"), ("KR", "kakao"))
        self.assertEqual(choose("Seoul", provider="catchtable", command="recommend"), ("KR", "catchtable"))
        self.assertEqual(choose("Seoul", provider="google_maps", command="recommend"), ("KR", "google_maps"))
        self.assertEqual(choose("Bangkok", provider="wongnai", command="recommend"), ("TH", "wongnai"))
        self.assertEqual(choose("Hong Kong", provider="openrice", command="recommend"), ("HK", "openrice"))
        self.assertEqual(choose("Bangkok", provider="google_maps", command="recommend"), ("TH", "google_maps"))
        self.assertEqual(choose("New York", provider="opentable", command="recommend"), ("US", "opentable"))
        self.assertEqual(choose("銀座", provider="opentable", command="recommend"), ("JP", "opentable"))

    def test_seats_abroad_are_never_called_full(self):
        for area, step in (("上海", "Never say that it is full"),):
            with self.assertRaises(ValueError) as refused:
                choose(area, command="vacancy")
            self.assertIn(step, refused.exception.payload["next_step"])


class BigCityTest(TestCase):
    def test_cities_people_travel_to_need_no_country(self):
        for area, market in {"澳門": "MO", "吉隆坡": "MY", "胡志明市": "VN", "河內": "VN", "峇里島": "ID", "宿霧": "PH", "大邱": "KR",
                             "里斯本": "PT", "布拉格": "CZ", "伊斯坦堡": "TR", "Kuta, Bali": "ID", "Vienna": "AT"}.items():
            found = resolve_destination(area)
            self.assertEqual(found["market"], market, area)
            self.assertTrue(found["timezone"] and found["city"], area)

    def test_no_new_name_takes_over_a_place_in_japan(self):
        for name in _LOCALITIES:
            self.assertFalse(area_path(name) or name in PLACES, name)
        self.assertEqual(resolve_destination("Vienna, VA")["market"], "US")
        for own, market, zone in (("Roma", "IT", "Europe/Rome"), ("Lisboa", "PT", "Europe/Lisbon"), ("København", "DK", "Europe/Copenhagen"),
                                  ("Roma Norte, Mexico City", "MX", "America/Mexico_City")):  # as the city calls itself
            found = resolve_destination(own)
            self.assertEqual((found["market"], found["timezone"]), (market, zone))

    def test_an_unknown_name_says_how_to_go_on(self):
        with self.assertRaises(ValueError) as caught:
            resolve_destination("Gotham")
        self.assertIn("--market", caught.exception.payload["next_step"])


class LocalTimeTest(TestCase):
    def test_zones_follow_the_city(self):
        for area, country, zone in (("銀座", "JP", "Asia/Tokyo"), ("East Village, New York", "US", "America/New_York"),
                                    ("洛杉磯", "US", "America/Los_Angeles"), ("Springfield", "US", None), ("Seoul", "KR", "Asia/Seoul")):
            self.assertEqual(time_zone(area, country), zone, area)

    def test_tonight_abroad_is_not_in_the_past_because_japan_is_a_day_ahead(self):
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2027, 1, 15, 2, 0, tzinfo=ZoneInfo("UTC")).astimezone(tz)  # the 14th, 21:00 in New York

        with patch("datetime.datetime", Clock):
            wanted = ["--genre", "sushi", "--date", "2027-01-14", "--time", "22:00"]
            for area in ("New York", "Springfield"):
                self.assertEqual(parse_args(["recommend", "--market", "US", "--area", area, *wanted]).date, "2027-01-14")
            with contextlib.redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit):
                parse_args(["recommend", "--area", "銀座", *wanted])
            self.assertIn("in the past in Japan", said.getvalue())

    def test_budget_is_local_and_unknown_clock_is_refused(self):
        for market, city, amount in (("US", "New York", 50), ("TH", "Bangkok", 500),
                                     ("JP", "銀座", 5000), ("TW", "Taipei", 800)):
            args = parse_args(["recommend", "--market", market, "--area", city, "--budget", str(amount)])
            self.assertEqual((args.resolved_market, args.budget), (market, amount))
        with contextlib.redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit):
            parse_args(["recommend", "--area", "Springfield", "--market", "US", "--now"])
        self.assertIn("--date and --time", said.getvalue())


class CommandTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"TABETAI_PAUSE_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)
    def test_a_search_abroad_asks_google_only(self):
        asked, out = [], io.StringIO()

        class Catalog:
            def search(self, query):
                asked.append((query.area, query.market))
                return []

        def catalog(provider):
            self.assertEqual(provider.name, "google_maps")
            return Catalog()

        with patch.object(registry.Provider, "catalog", catalog), contextlib.redirect_stdout(out):
            cli.main(["search", "--area", "New York", "--genre", "sushi"])
            cli.main(["search", "--area", "Taipei", "--name", "Sample", "--live"])
        self.assertEqual(asked, [("New York", "US"), ("Taipei", "TW")])

    @patch("tabetai.providers.registry.Cooldown.remaining", return_value=0)
    def test_a_search_in_korea_asks_naver(self, _ready):
        asked, out = [], io.StringIO()

        class Catalog:
            def search(self, query):
                asked.append((query.area, query.market))
                return []

        def catalog(provider):
            self.assertEqual(provider.name, "naver")
            return Catalog()

        with patch.object(registry.Provider, "catalog", catalog), contextlib.redirect_stdout(out):
            cli.main(["search", "--area", "Seoul", "--genre", "sushi"])
            cli.main(["search", "--area", "성수동", "--name", "Sample", "--live"])
        self.assertEqual(asked, [("Seoul", "KR"), ("성수동", "KR")])

    @patch("tabetai.providers.registry.Cooldown.remaining", return_value=0)
    def test_a_search_in_thailand_asks_wongnai(self, _ready):
        asked, out = [], io.StringIO()

        class Catalog:
            def search(self, query):
                asked.append((query.area, query.market))
                return []

        def catalog(provider):
            self.assertEqual(provider.name, "wongnai")
            return Catalog()

        with patch.object(registry.Provider, "catalog", catalog), contextlib.redirect_stdout(out):
            cli.main(["search", "--area", "Bangkok", "--genre", "sushi"])
            cli.main(["search", "--area", "曼谷", "--name", "Sample", "--live"])
        self.assertEqual(asked, [("Bangkok", "TH"), ("曼谷", "TH")])

    @patch("tabetai.providers.registry.Cooldown.remaining", return_value=0)
    def test_a_search_in_hong_kong_asks_openrice(self, _ready):
        asked, out = [], io.StringIO()

        class Catalog:
            def search(self, query):
                asked.append((query.area, query.market))
                return []

        def catalog(provider):
            self.assertEqual(provider.name, "openrice")
            return Catalog()

        with patch.object(registry.Provider, "catalog", catalog), contextlib.redirect_stdout(out):
            cli.main(["search", "--area", "Hong Kong", "--genre", "sushi"])
            cli.main(["search", "--area", "香港", "--name", "Sample", "--live"])
        self.assertEqual(asked, [("Hong Kong", "HK"), ("香港", "HK")])

    def test_a_wrong_platform_is_answered_before_any_connection(self):
        out = io.StringIO()
        with patch.object(registry.Provider, "catalog", side_effect=AssertionError("asked")), \
             contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["search", "--provider", "tabelog", "--area", "New York"])
        self.assertEqual(json.loads(out.getvalue())["reason"], "provider_not_in_country")

    def test_warming_opens_only_the_platforms_of_the_country(self):
        with patch("tabetai.providers.transport.http.client.warm") as tabelog, \
             patch("tabetai.providers.transport.keepalive.warm_provider") as main, \
             patch("tabetai.providers.transport.keepalive.warm_sellers") as others:
            self.assertEqual(entry.warm(["recommend", "--area", "New York", "--also", "all"]), "US")
            main.assert_called_once_with("google_maps")
            others.assert_called_once_with("google_maps", market="US")
            self.assertIsNone(entry.warm(["recommend", "--area", "New York", "--provider", "tabelog"]))
        tabelog.assert_not_called()

    def test_prewarm_abroad_reads_no_japanese_list(self):
        with patch("tabetai.providers.adapters.tabelog.create_catalog") as tabelog:
            self.assertFalse(entry._handoff(["prewarm", "--area", "New York"])()["prewarmed"])
        tabelog.assert_not_called()

    def test_a_wrong_platform_starts_no_background_run(self):
        with patch("tabetai.application.host.host_exchange.detach") as detach, self.assertRaises(ValueError):
            entry._handoff(["recommend", "--detach", "--muse-assist", "auto", "--area", "New York", "--provider", "tabelog"])
        detach.assert_not_called()
