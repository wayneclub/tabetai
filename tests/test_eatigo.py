"""Offline unit tests for the Eatigo pure v2 JSON client and adapter (SG, HK, TH)."""

from pathlib import Path
from unittest import TestCase
from urllib.parse import parse_qs, urlsplit

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.adapters.eatigo import EatigoCatalog, booking_link, restaurant_id
from tabetai.providers.clients import eatigo as client

FIXTURES = Path(__file__).parent / "fixtures" / "eatigo"


class EatigoClientTest(TestCase):
    def test_region_resolution_covers_sg_hk_and_th_cities(self):
        self.assertEqual(client.resolve_region("SG", "Singapore"), 27)
        self.assertEqual(client.resolve_region("HK", "Hong Kong"), 22)
        self.assertEqual(client.resolve_region("TH", "Bangkok"), 28)
        self.assertEqual(client.resolve_region("TH", "曼谷"), 28)
        self.assertEqual(client.resolve_region("TH", "Pattaya"), 29)
        self.assertEqual(client.resolve_region("TH", "芭達雅"), 29)
        self.assertEqual(client.resolve_region("TH", "Chiang Mai"), 30)
        self.assertEqual(client.resolve_region("TH", "清邁"), 30)
        self.assertEqual(client.resolve_region("TH", "Phuket"), 31)
        self.assertIsNone(client.resolve_region("JP", "Tokyo"))
        self.assertIsNone(client.resolve_region("US", "New York"))

    def test_restaurant_id_and_url_validation(self):
        self.assertEqual(restaurant_id("3371000000001"), "3371000000001")
        self.assertEqual(
            restaurant_id("https://eatigo.com/en/branches/3371000000001?slot=2026-12-30+19:00"),
            "3371000000001",
        )
        self.assertEqual(
            restaurant_id("https://www.eatigo.com/zh-tw/branches/3371000000001"),
            "3371000000001",
        )
        self.assertIsNone(restaurant_id("https://user:pass@eatigo.com/en/branches/3371000000001"))
        self.assertIsNone(restaurant_id("https://evil.example/en/branches/3371000000001"))
        self.assertEqual(
            booking_link("3371000000001", locale="tw"),
            "https://eatigo.com/zh-tw/branches/3371000000001",
        )

    def test_parse_rating_handles_new_and_invalid_values(self):
        self.assertEqual(client.parse_rating("4.5"), 4.5)
        self.assertEqual(client.parse_rating(3.9), 3.9)
        self.assertIsNone(client.parse_rating("NEW"))
        self.assertIsNone(client.parse_rating("0"))
        self.assertIsNone(client.parse_rating(0))
        self.assertIsNone(client.parse_rating(""))
        self.assertIsNone(client.parse_rating(None))

    def test_photo_url_resolves_cdn_and_skips_proxy_borders(self):
        self.assertEqual(
            client.photo_url("/imgs/branch/cover/sample_a.jpg"),
            "https://cdn.myfunnow.com/imgs/branch/cover/sample_a.jpg",
        )
        self.assertIsNone(client.photo_url("/image-proxy/eyJpbWFnZSI6Ii8ifQ=="))
        self.assertIsNone(client.photo_url("https://evil.example/photo.jpg"))

    def test_sort_keys_map_to_v2_api_values(self):
        self.assertEqual(client.sort_key("rating"), "score")
        self.assertEqual(client.sort_key("popular"), "popular")
        self.assertEqual(client.sort_key("reviews"), "popular")
        self.assertEqual(client.sort_key("price_low"), "price_low")
        self.assertEqual(client.sort_key("price_high"), "price_high")
        self.assertIsNone(client.sort_key("unknown"))

    def test_district_query_extracts_sub_districts_only(self):
        self.assertEqual(client.district_query("HK", "香港 銅鑼灣"), "Causeway Bay")
        self.assertEqual(client.district_query("HK", "Wan Chai"), "Wan Chai")
        self.assertIsNone(client.district_query("HK", "Hong Kong"))
        self.assertEqual(client.district_query("TH", "曼谷 Thonglo"), "Thonglor")
        self.assertIsNone(client.district_query("TH", "Bangkok"))
        self.assertIsNone(client.district_query("SG", "Singapore"))

    def test_registry_resolves_eatigo_url(self):
        provider = registry.resolve(url="https://eatigo.com/en/branches/3371000000001")
        self.assertEqual(provider.name, "eatigo")
        self.assertEqual(provider.profile.markets, ("SG", "HK", "TH", "MY", "PH"))


class EatigoAdapterTest(TestCase):
    def _router(self):
        routes = {
            "/v2/eatigo/restaurant": (FIXTURES / "search.json").read_bytes(),
            "/v2/eatigo/restaurant/3371000000001": (FIXTURES / "detail.json").read_bytes(),
            "/v2/eatigo/restaurant/3371000000001/menu-items": (FIXTURES / "menu.json").read_bytes(),
            "/v2/eatigo/product/3640000000001/comments": (FIXTURES / "comments.json").read_bytes(),
        }
        calls = []

        def open_req(request, timeout):
            calls.append(request.full_url)
            path = urlsplit(request.full_url).path
            if path not in routes:
                raise AssertionError(f"Unexpected Eatigo URL: {request.full_url}")
            return routes[path]

        return open_req, calls

    def test_search_sends_server_side_sort_and_rating_filter(self):
        opener, calls = self._router()
        catalog = EatigoCatalog(opener=opener)
        rows = catalog.search(
            SearchQuery(area="Singapore", market="SG", keyword="buffet", limit=5, sort="rating", min_rating=4.0)
        )
        self.assertTrue(calls)
        qs = parse_qs(urlsplit(calls[0]).query)
        self.assertEqual(qs["filter_regionid"], ["27"])
        self.assertEqual(qs["filter_keyword"], ["buffet"])
        self.assertEqual(qs["sortby"], ["score"])
        self.assertEqual(qs["min_branch_rating"], ["4.0"])
        self.assertEqual(len(rows), 1)
        first = rows[0]
        self.assertEqual(first["provider"], "eatigo")
        self.assertEqual(first["id"], "3371000000001")
        self.assertEqual(first["rating"], 4.5)
        self.assertEqual(first["price_range"], "$$$$$")
        self.assertEqual(first["max_discount_percent"], 50)
        self.assertEqual(first["categories"], ["Buffet"])
        self.assertEqual(first["geo"], {"lat": 1.2896, "lng": 103.8501})
        self.assertEqual(first["photo_url"], "https://cdn.myfunnow.com/imgs/branch/cover/sample_a.jpg")

    def test_search_handles_new_rating_without_floor(self):
        opener, _ = self._router()
        catalog = EatigoCatalog(opener=opener)
        rows = catalog.search(SearchQuery(area="Singapore", market="SG", keyword="buffet", limit=5))
        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[1]["rating"])

    def test_search_sends_district_with_keyword(self):
        opener, calls = self._router()
        catalog = EatigoCatalog(opener=opener)
        catalog.search(SearchQuery(area="銅鑼灣", market="HK", keyword="sushi", limit=5))
        qs = parse_qs(urlsplit(calls[0]).query)
        self.assertEqual(qs["filter_regionid"], ["22"])
        self.assertEqual(qs["filter_keyword"], ["Causeway Bay sushi"])

    def test_search_skips_unsupported_market(self):
        opener, calls = self._router()
        catalog = EatigoCatalog(opener=opener)
        self.assertEqual(catalog.search(SearchQuery(area="Tokyo", market="JP", keyword="sushi")), [])
        self.assertEqual(calls, [])

    def test_detail_menu_comments_and_gallery(self):
        opener, calls = self._router()
        catalog = EatigoCatalog(opener=opener)
        detail = catalog.detail("https://eatigo.com/en/branches/3371000000001", locale="en")
        self.assertEqual(detail["id"], "3371000000001")
        self.assertEqual(detail["rating"], 4.5)
        self.assertEqual(detail["reviews"], 42)
        self.assertEqual(detail["address"], "1 Sample Road, Singapore")
        self.assertEqual(detail["hours"], "Mon 12:00 - 14:30 / Tue 12:00 - 14:30")
        self.assertEqual(detail["google_place_id"], "ChIJsamplePlaceId")
        self.assertEqual(detail["reviews_recent"][0]["excerpt"], "Great seafood and calm seating")
        self.assertEqual(detail["menu_status"], "partial")
        self.assertEqual(len(detail["dishes"]), 1)
        self.assertEqual(detail["dishes"][0]["price_text"], "HKD 258.00")
        self.assertEqual(detail["dishes"][0]["discount_price_text"], "HKD 129.00")
        self.assertEqual(detail["dishes"][0]["discount_percent"], 50)
        self.assertEqual(detail["menu_scope"], "discount_menu")
        self.assertEqual(detail["dishes"][0]["currency"], "HKD")
        self.assertEqual([o["price_text"] for o in detail["dishes"][0]["variations"]],
                         ["HKD 129.00", "HKD 232.20"])
        comments_url = next(u for u in calls if "/comments" in u)
        self.assertEqual(parse_qs(urlsplit(comments_url).query), {"start": ["0"], "size": ["10"]})

        gallery = catalog.gallery({"id": "3371000000001"}, locale="en")
        self.assertEqual(gallery["photos"], [
            "https://cdn.myfunnow.com/imgs/branch/cover/sample_a.jpg",
            "https://cdn.myfunnow.com/imgs/product/album/sample_1.jpg",
        ])
        self.assertEqual(gallery["count"], 2)

    def test_enrich_fetches_branch_detail_once_with_photos(self):
        opener, calls = self._router()
        catalog = EatigoCatalog(opener=opener)
        enriched = catalog.enrich({"id": "3371000000001"}, locale="en", include_gallery=True)
        detail_calls = [u for u in calls if urlsplit(u).path == "/v2/eatigo/restaurant/3371000000001"]
        self.assertEqual(len(detail_calls), 1)
        self.assertEqual(len(enriched["photos"]), 2)

    def test_categories_filters_non_cuisine_tags_and_api_rejects_error_code(self):
        from tabetai.providers.adapters.eatigo import _categories, _normalize_review

        self.assertEqual(
            _categories({
                "main_cuisine": [{"id": 1, "name": "Korean Cuisine"}],
                "tags": [
                    {"id": 1, "name": "Korean Cuisine", "group_type_id": 9},
                    {"id": 2, "name": "English", "group_type_id": 10},
                    {"id": 3, "name": "Kids Friendly", "group_type_id": 97},
                ],
            }),
            ["Korean Cuisine"],
        )
        self.assertEqual(_normalize_review({"id": 1, "rating": 5, "rated_by": "a*** ", "description": "ok"})["author"], "a***")
        with self.assertRaisesRegex(ValueError, "Data Not Found"):
            client.api_get("/restaurant/999", opener=lambda req, timeout: b'{"code":16,"message":"Data Not Found"}')

    def test_singapore_search_filters_out_malaysia_cross_border_rows(self):
        from tabetai.providers.adapters.eatigo import _in_market

        self.assertTrue(_in_market({"area": "Singapore"}, "SG"))
        self.assertTrue(_in_market({"area": "SingaporeTanjong Pagar"}, "SG"))
        self.assertTrue(_in_market({"area": "新加坡"}, "SG"))
        self.assertTrue(_in_market({}, "SG"))
        self.assertFalse(_in_market({"area": "Johor Bahru"}, "SG"))
        self.assertFalse(_in_market({"area": "Iskandar Puteri"}, "SG"))
        self.assertFalse(_in_market({"area": "Kuala Lumpur"}, "SG"))
        self.assertFalse(_in_market({"country_code": "MY", "area": "Singapore"}, "SG"))

    def test_address_and_hours_normalization(self):
        from tabetai.providers.adapters.eatigo import _clean_address, _hours

        self.assertEqual(
            _clean_address("13 Canton Rd, Tsim Sha Tsui, Hong Kong, Hong Kong"),
            "13 Canton Rd, Tsim Sha Tsui, Hong Kong",
        )
        self.assertEqual(
            _clean_address("Hong Kong3/F, Carnarvon Plaza, 20 Carnarvon Road"),
            "Hong Kong, 3/F, Carnarvon Plaza, 20 Carnarvon Road",
        )
        self.assertEqual(
            _hours({"opening_hours": "Monday: 12:00 - 22:00\nTuesday: 12:00 - 22:00"}),
            "Mon 12:00 - 22:00 / Tue 12:00 - 22:00",
        )

    def test_multilanguage_headers_aliases_and_localized_address(self):
        from tabetai.providers.adapters.eatigo import _normalize_row

        self.assertEqual(client.accept_language("tw"), "zh-HK")
        self.assertEqual(client.accept_language("zh-TW"), "zh-HK")
        self.assertEqual(client.accept_language("hk"), "zh-HK")
        self.assertEqual(client.accept_language("th"), "th-TH")
        self.assertEqual(client.accept_language("ms"), "ms-MY")
        self.assertEqual(client.accept_language("en"), "en")
        self.assertEqual(client.cuisine_query("초밥"), "sushi")
        self.assertEqual(client.cuisine_query("ซูชิ"), "sushi")
        self.assertEqual(client.cuisine_query("บุฟเฟต์"), "buffet")
        self.assertEqual(client.cuisine_query("ラーメン"), "ramen")
        self.assertEqual(client.cuisine_query("火锅"), "hot pot")
        self.assertEqual(client.cuisine_query("딤섬"), "dim sum")
        row = _normalize_row({
            "bid": 3371000000001,
            "name": "CHEF ZONE @ 尖沙咀",
            "address": "香港尖沙咀加拿芬道20號加拿芬廣場3樓 ",
            "locale_address": "3/F, Carnarvon Plaza, 20 Carnarvon Road, Tsim Sha Tsui, Hong Kong",
        }, locale="tw")
        self.assertEqual(row["address"], "香港尖沙咀加拿芬道20號加拿芬廣場3樓")

    def test_recommendation_card_shows_eatigo_logo_and_enriched_review_count(self):
        from argparse import Namespace
        import re
        from tabetai.presentation.muse.assets import platform_icon_data_uri
        from tabetai.presentation.muse.recommendation import _render_card

        uri = platform_icon_data_uri("eatigo")
        self.assertTrue(uri and uri.startswith("data:image/webp;base64,"))
        row = {
            "rank": 1,
            "provider": "eatigo",
            "market": "HK",
            "name": "Sample Buffet",
            "url": "https://eatigo.com/en/branches/3371000000001",
            "rating": 4.4,
            "reviews": None,
            "price_range": "$$$",
            "categories": ["Buffet"],
            "hero_photo_url": "https://cdn.myfunnow.com/imgs/branch/cover/sample_a.jpg",
        }
        info = {
            "reviews": 337,
            "_detail_deferred": True,
            "booking_url": row["url"],
            "max_discount_percent": 30,
            "menu_url": "https://example.org/demo.pdf",
            "hours": "Mon 12:00 - 14:30",
            "address": "1 Sample Road, Hong Kong",
            "reviews_recent": [{"rating": 5.0, "excerpt": "Delicious seafood buffet"}],
        }
        args = Namespace(lang="zh-TW", date=None, time=None, people=None, budget=None, market="HK", area="Hong Kong")
        html = _render_card(1, row, info, None, args, "", provider_names=registry.card_labels())
        visible = " ".join(re.sub(r"<[^>]+>", " ", re.sub(r"<style>.*?</style>|<svg.*?</svg>|<script>.*?</script>", "", html, flags=re.S)).split())
        self.assertIn("Eatigo", visible)
        self.assertIn("最高折抵 30%", visible)
        self.assertNotIn("查看訂位頁", visible)  # booking rows wait until after a pick
        self.assertIn('href="https://example.org/demo.pdf"', html)
        stale = _render_card(1, dict(row, link_status="stale"), info, None, args, "", provider_names=registry.card_labels())
        self.assertNotIn("查看訂位頁", stale)
        self.assertIn("4.40", visible)
        self.assertIn("300+", visible)
        self.assertNotIn("Tabelog", visible)
        self.assertIn("data:image/webp;base64,", html)
