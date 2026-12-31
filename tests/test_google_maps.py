"""Reservation menus are hints, never authorization to book or identity on their own."""

import sys
from argparse import Namespace
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.integration.booking_compare import compare_booking
from tabetai.domain.venue import same_place
from tabetai.providers.clients import google_booking_menu as maps
from tabetai.providers import registry
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import google_maps
from tabetai.providers.adapters.ikyu import parse_detail

PRIMARY = "https://tabelog.com/tokyo/A1301/A130101/13000001/"
OTHER = "https://restaurant.ikyu.com/123456/"
PLACE = {
    "name": "Example",
    "venue_alias": "架空亭",
    "address": "東京都中央区銀座7-5-5",
    "geo": {"lat": 35.67, "lng": 139.76},
}


class MapsLinksTest(TestCase):
    def setUp(self):
        self.providers = registry.booking_sources()

    def links(self, *urls):
        return maps.seller_links(urls, self.providers, "tabelog", PRIMARY, resolve=registry.resolve)

    def test_seller_heading_and_phone_support_a_shorter_name(self):
        page = """<h1 itemProp="name" class="shop">架空亭</h1>
        <script type="application/ld+json">{"@type":"Restaurant","name":"架空亭 カクウテイ",
        "telephone":"+81 3-1234-5678"}</script>"""
        info = parse_detail(page, OTHER)
        self.assertEqual(info["name_ja"], "架空亭")
        target = dict(PLACE, venue_alias="焼鳥 架空亭", telephone="0312345678")
        self.assertTrue(same_place(target, dict(info, geo=PLACE["geo"])))
        self.assertIsNot(same_place(target, dict(info, geo=PLACE["geo"], telephone=None)), True)

    def test_clean_and_canonical_links(self):
        status, links = self.links(
            PRIMARY,
            OTHER + "?tracking=test#ignored",
            "https://www.tablecheck.com/example/reserve?tracking=test",
            "https://unknown.example/1234/",
        )
        self.assertEqual(status, "links")
        self.assertEqual(
            links, {"ikyu": OTHER, "tablecheck": "https://www.tablecheck.com/zh-TW/shops/example"}
        )

    def test_untrusted_links_and_branches(self):
        for url in (
            "https://restaurant.ikyu.com.example.org/123456/",
            "http://restaurant.ikyu.com/123456/",
            "https://someone@restaurant.ikyu.com/123456/",
            "https://restaurant.ikyu.com:443/123456/",
            "https://restaurant.ikyu.com/123456/../654321",
            "https://restaurant.ikyu.com/%2e%2e/123456",
        ):
            self.assertEqual(self.links(url)[1], {})
        self.assertEqual(self.links(OTHER, OTHER.replace("123456", "654321")), ("ambiguous", {}))
        self.assertEqual(self.links(OTHER, PRIMARY.replace("13000001", "13000002")), ("primary_conflict", {}))

    def test_no_cross_seller_evidence(self):
        self.assertEqual(self.links(PRIMARY), ("primary_only", {}))
        self.assertEqual(self.links("https://unknown.example/1234/"), ("unsupported_links", {}))

    @patch.object(maps.time, "sleep")
    @patch.object(maps, "BrowserSession")
    def test_open_only_the_verified_places_menu(self, cls, sleep):
        session = cls.return_value
        place = dict(name="架空亭", address=PLACE["address"], path="!3d35.67!4d139.76", menu=True)

        def call(method, params):
            if method == "Runtime.evaluate":
                value = {maps._PLACE: place, maps._LINKS: [OTHER]}.get(params["expression"])
                return {"result": {"value": value}}

        session._call.side_effect = call
        self.assertEqual(maps.query_for(PLACE, "銀座"), "架空亭 銀座")
        self.assertEqual(maps.lookup(PLACE, "銀座"), ("links", [OTHER]))
        session.close.assert_called_once()
        session.reset_mock()
        place["path"] = "!3d34.67!4d139.76"
        self.assertEqual(maps.lookup(PLACE, "銀座"), ("unverified", []))
        self.assertFalse(any(c.args[1].get("expression") == maps._OPEN for c in session._call.call_args_list))
        session.close.assert_called_once()

    @patch.object(maps, "Cooldown")
    @patch.object(maps, "lookup", return_value=("blocked", []))
    def test_block_pauses_following_reads(self, lookup, cooldown):
        cooldown.return_value.remaining.side_effect = [0, 120]
        for state in ("blocked", "paused"):
            self.assertEqual(
                maps.booking_links(PLACE, "銀座", self.providers, "tabelog", PRIMARY, resolve=registry.resolve), (state, {})
            )
        cooldown.return_value.start.assert_called_once()
        lookup.assert_called_once()

    def test_extract_booking_links_and_lookup_http(self):
        sample_raw = (
            '["https://tabelog.com/tokyo/A1301/A130101/13000001/%3Fcid%3Dgoogle_yoyaku",'
            '"https://restaurant.ikyu.com/123456/%3Fikgo%3D2",'
            '"https://www.opentable.com/restaurant/profile/10918%3Fref%3D1068",'
            '"https://resy.com/cities/new-york-ny/venues/sample%3Frwg_token%3Dabc",'
            '"https://evil.example/tablecheck.com/x"]'
        )
        links = maps.extract_booking_links(sample_raw)
        self.assertEqual(
            links,
            [
                "https://tabelog.com/tokyo/A1301/A130101/13000001/",
                "https://restaurant.ikyu.com/123456/",
                "https://www.opentable.com/restaurant/profile/10918",
                "https://resy.com/cities/new-york-ny/venues/sample",
            ],
        )
        hit = dict(PLACE, name="架空亭", place_id="ChIJ00000000000000000000001", feature="0x60188be744be92a9:0x6f85a5f5be24ca36")
        with patch.object(maps.google_places, "search", return_value=[hit]):
            status, found = maps.lookup_http(PLACE, "銀座", fetch=lambda url, **kw: sample_raw)
        self.assertEqual(status, "links")
        self.assertIn("https://restaurant.ikyu.com/123456/", found)
        self.assertIn("https://tabelog.com/tokyo/A1301/A130101/13000001/", found)


class ListingTest(TestCase):
    def test_a_shop_without_meals_is_left_out(self):
        def place(ident, *kinds):
            return {"place_id": ident, "name": ident, "url": "https://maps.google.com/?cid=" + ident, "rating": 4.5, "reviews": 90,
                    "address": None, "telephone": None, "lat": 22.29, "lng": 114.17, "kinds": list(kinds)}
        found = [place("tea", "茶葉店"), place("hall", "酒樓"), place("both", "茶葉店", "餐廳")]
        catalog = google_maps.create_catalog()
        with patch.object(catalog, "_find", side_effect=lambda words, *_, **__: found):
            rows = catalog.search(SearchQuery(area="尖沙咀", keyword="飲茶", market="HK", limit=5))
        self.assertEqual({row["name"] for row in rows}, {"hall", "both"})


class FallbackTest(TestCase):
    def setUp(self):
        self.main = Mock()
        self.main.detail.return_value = dict(PLACE, id="13000001", url=PRIMARY)
        self.side = Mock()
        self.side.venue_candidates.return_value = []
        self.side.restaurant_id.return_value = "123456"
        self.side.identity.return_value = dict(PLACE, id="123456", url=OTHER)
        self.lookup = Mock(return_value=("links", {"ikyu": OTHER}))
        self.check = Mock(return_value={"slots": ["19:00"], "slot_available": True})
        self.providers = {
            "tabelog": (self.main, lambda args: {"slots": [], "slot_available": False}),
            "ikyu": (self.side, self.check),
        }

    def compare(self):
        args = Namespace(
            url=PRIMARY,
            area="銀座",
            people=2,
            date="2027-01-15",
            time="19:00",
            plan_id="main-only",
            cookie_file="local",
        )
        return compare_booking(args, providers=self.providers, link_lookup=self.lookup)

    def test_confirm_seller_and_reuse_existing_check(self):
        result = self.compare()
        self.assertEqual(result["link_fallback"]["matched"], ["ikyu"])
        self.assertEqual(result["available_providers"], ["ikyu"])
        args = self.check.call_args.args[0]
        self.assertIsNone(args.plan_id)
        self.assertFalse(hasattr(args, "cookie_file"))
        self.assertEqual(args.url, OTHER)
        self.assertEqual(set(result["venue"]["sources"]), {"tabelog", "ikyu"})

    def test_skip_after_direct_match_or_refusal(self):
        self.side.venue_candidates.return_value = [dict(PLACE, url=OTHER, id="123456")]
        self.assertNotIn("link_fallback", self.compare())
        error = OSError("unavailable")
        error.code = 429
        self.side.venue_candidates.side_effect = error
        self.assertEqual(self.compare()["providers"]["ikyu"]["state"], "paused")
        self.lookup.assert_not_called()

    def test_conflicting_seller_never_checked(self):
        for override in (dict(geo={"lat": 34, "lng": 139}), dict(id="654321")):
            self.side.identity.return_value = {**PLACE, **override}
            result = self.compare()
            self.assertEqual(result["link_fallback"]["matched"], [])
            self.check.assert_not_called()

    def test_maps_failure_keeps_primary(self):
        self.lookup.side_effect = TimeoutError()
        result = self.compare()
        self.assertEqual(result["link_fallback"]["status"], "failed")
        self.assertEqual(result["providers"]["tabelog"]["status"], "ok")
        self.check.assert_not_called()


class MenuSelectionScopeTests(TestCase):
    def test_native_maps_empty_but_selected_branch_official_source_is_preserved(self):
        catalog = google_maps.GoogleMapsCatalog()
        self.assertEqual(catalog.menus({})["menu_status"], "unavailable")
        row = {"provider": "google_maps", "market": "TW", "name": "Sample", "id": "1"}
        result = {"menu": [{"name": "Dish"}], "menu_status": "partial"}
        with patch.object(catalog, "branch_menu", return_value=result) as read:
            self.assertEqual(catalog.selected_menu(row, "tw", {"official_url": "https://example.org"}), result)
        self.assertEqual(read.call_args.args[1], "TW")
