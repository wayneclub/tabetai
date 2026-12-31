"""Offline tests for the signed-out Tripadvisor GraphQL provider."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.clients import tripadvisor
from tabetai.providers.adapters import tripadvisor as adapter

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "tripadvisor"
SAMPLE_URL = "https://www.tripadvisor.com/Restaurant_Review-g1-d100001-Reviews-Sample_Sushi.html"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _fake_opener(routes, capture=None):
    def opener(request, timeout):
        if capture is not None:
            capture.append((request, timeout))
        if request.get_method() == "GET":
            key = "menus" if request.full_url.endswith("/menus") else "overview"
            return json.dumps(routes[key], ensure_ascii=False).encode("utf-8")
        body = json.loads(request.data.decode("utf-8"))
        payload = []
        for item in body:
            query_id = item["extensions"]["preRegisteredQueryId"]
            payload.append({"data": routes[query_id]})
        return json.dumps(payload, ensure_ascii=False).encode("utf-8")

    return opener


class TripadvisorHelpersTest(unittest.TestCase):
    def test_location_and_geo_ids_from_urls(self):
        self.assertEqual(tripadvisor.location_id(SAMPLE_URL), "100001")
        self.assertEqual(tripadvisor.geo_id(SAMPLE_URL), "1")
        self.assertEqual(tripadvisor.location_id("100001"), "100001")
        self.assertIsNone(tripadvisor.location_id("https://example.com/Restaurant_Review-g1-d100001-Reviews.html"))
        self.assertEqual(
            tripadvisor.restaurant_url("/Restaurant_Review-g1-d100001-Reviews-Sample_Sushi.html"),
            SAMPLE_URL,
        )

    def test_locale_and_aliases(self):
        self.assertEqual(tripadvisor.locale_code("tw"), "zh-TW")
        self.assertEqual(tripadvisor.area_query("銀座"), "Ginza")
        self.assertEqual(tripadvisor.area_query("西門町"), "Wanhua")
        self.assertEqual(tripadvisor.overview_base("tw"), "https://www.tripadvisor.com.tw")
        self.assertEqual(tripadvisor.overview_base("ja"), "https://www.tripadvisor.jp")
        self.assertEqual(tripadvisor.overview_base("en"), "https://www.tripadvisor.com")
        self.assertEqual(tripadvisor.overview_base("kr"), "https://www.tripadvisor.co.kr")
        self.assertEqual(tripadvisor.overview_base("th"), "https://th.tripadvisor.com")
        self.assertEqual(tripadvisor.area_query("กรุงเทพ"), "Bangkok")
        self.assertEqual(tripadvisor.cuisine_query("壽司"), "sushi")
        self.assertEqual(tripadvisor.cuisine_query("초밥"), "sushi")
        self.assertEqual(tripadvisor.cuisine_query("和食"), "japanese")
        self.assertEqual(tripadvisor.search_queries("壽司"), ["sushi", "壽司"])
        self.assertTrue(adapter._matches_meal({"meals": ["午餐"], "meal_ids": [10598]}, "lunch"))
        self.assertFalse(adapter._matches_meal({"meals": ["晚餐"], "meal_ids": [10599]}, "lunch"))
        self.assertTrue(adapter._accepts_card({"features": ["接受使用信用卡"], "feature_ids": [11780]}))
        self.assertEqual(
            tripadvisor.photo_url("https://dynamic-media-cdn.tripadvisor.com/media/photo.jpg?w={width}&h={height}"),
            "https://dynamic-media-cdn.tripadvisor.com/media/photo.jpg?w=800&h=500",
        )


class TripadvisorGraphQLTest(unittest.TestCase):
    def setUp(self):
        tripadvisor.reset_session()

    def test_request_sends_a_visitor_cookie_and_no_login(self):
        calls = []
        opener = _fake_opener({tripadvisor.QUERIES["ratings"]: _load("ratings.json")}, calls)
        data = tripadvisor.gql("ratings", {"locationId": 100001}, opener=opener)
        self.assertEqual(data["locationRatingsData"][0]["overallRating"], 4.4)
        request, _timeout = calls[0]
        cookie = request.get_header("Cookie")
        visitor = request.get_header("X-requested-by")
        self.assertTrue(cookie.startswith("TAUnique="))
        self.assertEqual(cookie.split("=", 1)[1], visitor)
        self.assertNotIn("datadome", cookie.lower())
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.full_url, "https://www.tripadvisor.com/data/graphql/ids")

    def test_list_and_search_use_the_persisted_hashes(self):
        calls = []
        opener = _fake_opener({
            tripadvisor.QUERIES["list"]: _load("list.json"),
            tripadvisor.QUERIES["search"]: _load("search.json"),
        }, calls)
        listed = tripadvisor.list_restaurants(1, locale="tw", opener=opener)
        hits = tripadvisor.search_eateries("sushi", 1, locale="tw", opener=opener)
        self.assertEqual(listed["restaurants"][0]["name"], "Sample Sushi")
        self.assertEqual(hits[0]["details"]["localizedName"], "Sample Sushi")
        hashes = [json.loads(request.data.decode("utf-8"))[0]["extensions"]["preRegisteredQueryId"] for request, _ in calls]
        self.assertEqual(hashes, [tripadvisor.QUERIES["list"], tripadvisor.QUERIES["search"]])
        search_vars = json.loads(calls[1][0].data.decode("utf-8"))[0]["variables"]["request"]
        self.assertEqual(search_vars["scope"], {"locationId": 1})
        self.assertEqual(search_vars["locale"], "zh-TW")

    def test_list_sends_a_meal_facet(self):
        calls = []
        opener = _fake_opener({tripadvisor.QUERIES["list"]: _load("list.json")}, calls)
        tripadvisor.list_restaurants(1, locale="en", meal="lunch", opener=opener)
        selections = json.loads(calls[0][0].data.decode("utf-8"))[0]["variables"]["additionalSelections"]
        self.assertIn({"facet": "MEAL_TYPES", "selections": ["10598"]}, selections)

    def test_detail_page_batches_four_queries(self):
        calls = []
        opener = _fake_opener({
            tripadvisor.QUERIES["content"]: _load("content.json"),
            tripadvisor.QUERIES["detail"]: _load("detail.json"),
            tripadvisor.QUERIES["ratings"]: _load("ratings.json"),
            tripadvisor.QUERIES["reviews"]: _load("reviews.json"),
        }, calls)
        content, detail, ratings, reviews = tripadvisor.restaurant_page(100001, 1, locale="tw", opener=opener)
        self.assertEqual(len(calls), 1)
        hashes = [item["extensions"]["preRegisteredQueryId"] for item in json.loads(calls[0][0].data.decode("utf-8"))]
        self.assertEqual(hashes, [
            tripadvisor.QUERIES["content"],
            tripadvisor.QUERIES["detail"],
            tripadvisor.QUERIES["ratings"],
            tripadvisor.QUERIES["reviews"],
        ])
        self.assertEqual(content["detail"]["info"]["localizedName"], "Sample Sushi")
        self.assertEqual(detail["telephone"], "+81 3-0000-0000")
        self.assertEqual(ratings["overallRating"], 4.4)
        self.assertEqual(reviews[0]["text"], "The fish was fresh.")

    def test_overview_uses_the_locale_host(self):
        calls = []
        opener = _fake_opener({"overview": _load("overview.json")}, calls)
        data = tripadvisor.restaurant_overview(100001, locale="tw", opener=opener)
        self.assertEqual(data["location"]["latitude"], 35.67)
        request, _timeout = calls[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(
            request.full_url,
            "https://www.tripadvisor.com.tw/data/1.0/restaurant/100001/overview",
        )

    def test_menus_use_the_locale_host(self):
        calls = []
        opener = _fake_opener({"menus": _load("menus.json")}, calls)
        data = tripadvisor.restaurant_menus(100001, locale="tw", opener=opener)
        self.assertEqual(data["externalMenuUrl"], "https://example.com/sample-sushi/menu")
        request, _timeout = calls[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(
            request.full_url,
            "https://www.tripadvisor.com.tw/data/1.0/restaurant/100001/menus",
        )


class TripadvisorAdapterTest(unittest.TestCase):
    def setUp(self):
        tripadvisor.reset_session()
        self.opener = _fake_opener({
            tripadvisor.QUERIES["refer"]: _load("refer.json"),
            tripadvisor.QUERIES["list"]: _load("list.json"),
            tripadvisor.QUERIES["search"]: _load("search.json"),
            tripadvisor.QUERIES["detail"]: _load("detail.json"),
            tripadvisor.QUERIES["content"]: _load("content.json"),
            tripadvisor.QUERIES["ratings"]: _load("ratings.json"),
            tripadvisor.QUERIES["reviews"]: _load("reviews.json"),
            tripadvisor.QUERIES["media"]: _load("media.json"),
            "overview": _load("overview.json"),
            "menus": _load("menus.json"),
        })
        self.catalog = adapter.TripadvisorCatalog(opener=self.opener)

    def test_discovery_uses_only_the_scoped_list(self):
        with mock.patch.object(tripadvisor, "restaurant_overview", side_effect=AssertionError):
            rows = self.catalog.listing(SearchQuery(area="銀座", market="JP"))
            self.assertEqual(rows[0]["area_genre"], "銀座 / Sushi")
            self.assertEqual(self.catalog.listing(SearchQuery(area="梅田", market="JP")), [])
            with self.assertRaises(ValueError):
                self.catalog.listing(SearchQuery(area="Paris", market="US"))

    def test_search_lists_an_area_and_filters_a_cuisine(self):
        rows = self.catalog.search(SearchQuery(area="Sample City", locale="tw", limit=5))
        self.assertEqual(rows[0]["name"], "Sample Sushi")
        self.assertEqual(rows[0]["rating"], 4.4)
        self.assertEqual(rows[0]["reviews"], 88)
        self.assertEqual(rows[0]["url"], SAMPLE_URL)
        cuisine = self.catalog.search(SearchQuery(area="Sample City", genre="sushi", locale="en"))
        self.assertEqual(cuisine[0]["categories"], ["Sushi"])

    def test_a_name_is_looked_up_without_a_page_for_each_hit(self):
        hit = {"locationId": 11, "details": {"localizedName": "Sample Bistro", "defaultUrl": "/Restaurant_Review-g187791-d11-Reviews-Sample.html"}}
        with mock.patch.object(tripadvisor, "resolve_geo", return_value=(187791, None)), \
                mock.patch.object(tripadvisor, "search_eateries", return_value=[hit, hit]) as asked:
            rows = adapter.TripadvisorCatalog(opener=lambda *_: self.fail("read a page")).by_name(SearchQuery(area="Rome", keyword="Sample Bistro", limit=5))
        self.assertEqual([(row["name"], row["locationId"]) for row in rows], [("Sample Bistro", 11)])
        self.assertEqual(asked.call_args.args, ("Sample Bistro", 187791))

    def test_keyword_search_stays_in_the_area(self):
        rows = self.catalog.search(SearchQuery(area="銀座", keyword="壽司", locale="tw"))
        self.assertEqual(rows[0]["name"], "Sample Sushi")
        self.assertEqual(rows[0]["reviews"], 88)
        self.assertEqual(rows[0]["telephone"], "+81 3-0000-0000")
        self.assertEqual(rows[0]["address"], "1 Sample St")
        self.assertEqual(rows[0]["geo"], {"lat": 35.67, "lng": 139.76})
        self.assertEqual(rows[0]["hours"], "Open")

    def test_an_english_locale_still_searches_a_chinese_cuisine_word(self):
        calls = []
        opener = _fake_opener({
            tripadvisor.QUERIES["refer"]: _load("refer.json"),
            tripadvisor.QUERIES["search"]: _load("search.json"),
            tripadvisor.QUERIES["list"]: _load("list.json"),
            tripadvisor.QUERIES["detail"]: _load("detail.json"),
            "overview": _load("overview.json"),
            "menus": _load("menus.json"),
        }, calls)
        rows = adapter.TripadvisorCatalog(opener=opener).search(
            SearchQuery(area="Ginza", keyword="壽司", locale="en")
        )
        queries = [
            json.loads(request.data.decode("utf-8"))[0]["variables"]["request"]["query"]
            for request, _ in calls
            if json.loads(request.data.decode("utf-8"))[0]["extensions"]["preRegisteredQueryId"] == tripadvisor.QUERIES["search"]
        ]
        self.assertEqual(queries, ["sushi", "壽司"])
        self.assertEqual(rows[0]["name"], "Sample Sushi")

    def test_detail_reads_reviews_in_the_asked_locale(self):
        info = self.catalog.detail(SAMPLE_URL, "tw")
        self.assertEqual(info["name"], "Sample Sushi")
        self.assertEqual(info["rating"], 4.4)
        self.assertEqual(info["telephone"], "+81 3-0000-0000")
        self.assertEqual(info["reviews_recent"][0]["excerpt"], "The fish was fresh.")
        self.assertEqual(info["reviews_recent"][0]["language"], "en")
        self.assertEqual(info["geo"], {"lat": 35.67, "lng": 139.76})
        self.assertEqual(info["hours"], "Open")
        self.assertEqual(info["name_en"], "Sample Sushi")
        self.assertEqual(info["menu_url"], "https://example.com/sample-sushi/menu")
        self.assertEqual([item["name"] for item in info["menu"]], ["Omakase", "Tuna"])
        self.assertEqual(info["menu"][1]["section"], "Sushi / Nigiri")
        self.assertEqual(info["menu"][1]["price"], "800-1200 JPY")
        self.assertEqual(info["menu"][0]["price_jpy"], 12000)
        self.assertIsNone(info["menu"][1]["price_jpy"])
        self.assertEqual(info["menu"][1]["desc"], "Akami.")
        self.assertEqual(info["menus"][0]["sections"][0]["sections"][0]["items"][0]["name"], "Tuna")

    def test_the_translated_city_of_the_overview_does_not_replace_the_street_address(self):
        plain = "1 Crossrail Place, London E14 5AR England"
        with mock.patch.object(tripadvisor, "restaurant_page", return_value=({}, {"localizedRealtimeAddress": plain}, {}, [])), \
                mock.patch.object(tripadvisor, "restaurant_overview", return_value={"contact": {"address": "1 Crossrail Place, 倫敦 英格蘭"}}):
            self.assertEqual(self.catalog.detail(SAMPLE_URL, "tw", include_menu=False)["address"], plain)

    def test_a_translated_name_can_still_be_proved_from_the_english_listing(self):
        evidence = self.catalog.identity({"url": SAMPLE_URL, "name": "樣本壽司"}, "tw")
        self.assertEqual(evidence["name"], "Sample Sushi")
        self.assertEqual(evidence["telephone"], "+81 3-0000-0000")

    def test_keyword_lunch_matches_a_localized_meal_tag(self):
        rows = self.catalog.search(SearchQuery(area="銀座", keyword="壽司", locale="tw", meal="lunch"))
        self.assertEqual(rows[0]["name"], "Sample Sushi")
        self.assertEqual(rows[0]["meal_ids"], [10598, 10599])

    def test_area_list_honors_a_lunch_filter(self):
        calls = []
        opener = _fake_opener({
            tripadvisor.QUERIES["refer"]: _load("refer.json"),
            tripadvisor.QUERIES["list"]: _load("list.json"),
        }, calls)
        adapter.TripadvisorCatalog(opener=opener).search(
            SearchQuery(area="Sample City", locale="en", meal="lunch")
        )
        selections = json.loads(calls[-1][0].data.decode("utf-8"))[0]["variables"]["additionalSelections"]
        self.assertIn({"facet": "MEAL_TYPES", "selections": ["10598"]}, selections)

    def test_sort_rating_reorders_every_fetched_row(self):
        rows = self.catalog.search(SearchQuery(area="Sample City", locale="tw", limit=1, sort="rating"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Sample Sushi")

    def test_card_accepted_reads_the_overview_feature(self):
        calls = []
        opener = _fake_opener({
            tripadvisor.QUERIES["refer"]: _load("refer.json"),
            tripadvisor.QUERIES["list"]: _load("list.json"),
        }, calls)
        rows = adapter.TripadvisorCatalog(opener=opener).search(
            SearchQuery(area="Sample City", locale="tw", card_accepted=True)
        )
        selections = json.loads(calls[-1][0].data.decode("utf-8"))[0]["variables"]["additionalSelections"]
        self.assertIn({"facet": "DINING_OPTIONS", "selections": ["11780"]}, selections)
        self.assertEqual(rows[0]["name"], "Sample Sushi")
        self.assertTrue(rows[0]["card_accepted"])

    def test_menus_keep_nested_sections_and_the_menu_url(self):
        parsed = self.catalog.menus({"url": SAMPLE_URL}, "tw")
        self.assertEqual(parsed["menu_status"], "loaded")
        self.assertEqual(parsed["official_menu_url"], "https://example.com/sample-sushi/menu")
        self.assertEqual(len(parsed["menu"]), 2)

    def test_gallery_collects_cdn_photos(self):
        gallery = self.catalog.gallery({"url": SAMPLE_URL}, "tw")
        self.assertGreaterEqual(gallery["count"], 2)
        self.assertTrue(all("tripadvisor.com" in url for url in gallery["photos"]))

    def test_registry_resolves_tripadvisor_urls(self):
        provider = registry.resolve(name="tripadvisor")
        self.assertEqual(provider.name, "tripadvisor")
        self.assertEqual(registry.resolve(url=SAMPLE_URL).name, "tripadvisor")
        self.assertEqual(
            registry.resolve(url="https://www.tripadvisor.com.tw/Restaurant_Review-g1-d100001-Reviews-Sample_Sushi.html").name,
            "tripadvisor",
        )
        self.assertTrue(provider.supports("search"))
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("gallery"))
        self.assertFalse(provider.supports("booking-check"))
        self.assertFalse(provider.supports("recommend"))
        self.assertIn("tripadvisor", registry.names("search"))

    def test_no_third_party_import_needed(self):
        with mock.patch.dict("sys.modules", {"curl_cffi": None}):
            self.assertEqual(tripadvisor.location_id(SAMPLE_URL), "100001")


class StructuredMenuScopeTests(unittest.TestCase):
    def test_native_range_retains_source_fields_without_scalar_price(self):
        from tabetai.providers.adapters import tripadvisor as adapter
        data = adapter.parse_menus(_load("menus.json"))
        row = data["menu"][1]
        self.assertEqual(row["price_text"], "800-1200 JPY")
        self.assertIsNone(row["price_jpy"])
        self.assertEqual(row["variations"][0]["price_max"], "1200.00")
        self.assertEqual(row["prices"][0]["price"], "800.00")
        self.assertEqual(data["menu"][0]["section_note"], "Counter selection.")
        link = adapter.parse_menus({"externalMenuUrl": "https://example.org/menu.pdf"})
        self.assertEqual(link["menu_status"], "partial")
        self.assertEqual(link["menu_scope"], "menu_link")
