"""Offline tests for the signed-out Catchtable provider."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.clients import catchtable
from tabetai.providers.adapters import catchtable as adapter

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "catchtable"
SAMPLE_ALIAS = "sample_ramen"
SAMPLE_URL = f"https://www.catchtable.net/shop/{SAMPLE_ALIAS}"
SAMPLE_REF = "SampleShopRef0001"


def _load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _fake_opener(capture=None):
    def opener(request, timeout):
        if capture is not None:
            capture.append((request, timeout))
        url = request.full_url
        if "/api/v6/search/keyword" in url:
            return json.dumps(_load("keyword.json"), ensure_ascii=False).encode("utf-8")
        if "/api/v5/shop/detail/menu" in url:
            return json.dumps(_load("menu.json"), ensure_ascii=False).encode("utf-8")
        if "/api/v5/shop/detail" in url:
            return json.dumps(_load("detail.json"), ensure_ascii=False).encode("utf-8")
        if "/api/v5/review/recommend" in url:
            return json.dumps(_load("reviews.json"), ensure_ascii=False).encode("utf-8")
        if "/api/v5/shop/photo" in url:
            return json.dumps(_load("photos.json"), ensure_ascii=False).encode("utf-8")
        if "/api/v5/shop/timeslot-enc" in url:
            return json.dumps(_load("timeslot.json"), ensure_ascii=False).encode("utf-8")
        raise AssertionError(url)

    return opener


class CatchtableHelpersTest(unittest.TestCase):
    def test_shop_ids_from_urls(self):
        app = "https://app.catchtable.co.kr/ct/shop/" + SAMPLE_ALIAS
        self.assertEqual(catchtable.restaurant_id(app), SAMPLE_ALIAS)
        self.assertEqual(registry.resolve(url=app).name, "catchtable")
        self.assertIsNone(catchtable.restaurant_id("https://app.catchtable.co.kr/ct/map/search-map"))
        self.assertEqual(catchtable.restaurant_id(SAMPLE_URL), SAMPLE_ALIAS)
        self.assertEqual(catchtable.restaurant_id("https://www.catchtable.net/zh-TW/shop/" + SAMPLE_ALIAS), SAMPLE_ALIAS)
        self.assertEqual(catchtable.restaurant_id(SAMPLE_ALIAS), SAMPLE_ALIAS)
        self.assertIsNone(catchtable.restaurant_id("https://example.com/shop/" + SAMPLE_ALIAS))
        self.assertEqual(catchtable.restaurant_url(SAMPLE_ALIAS), SAMPLE_URL)
        self.assertEqual(registry.resolve(url=SAMPLE_URL).name, "catchtable")
        self.assertEqual(catchtable.locale_code("tw"), "zh-TW")
        self.assertEqual(catchtable.locale_code("en"), "en-US")
        self.assertEqual(catchtable.search_queries("Seongsu", "ramen"), ["성수동 라멘", "라멘", "ramen"])
        self.assertEqual(catchtable.search_queries("Seongsu"), ["성수동 맛집", "성수동", "Seongsu"])

    def test_a_price_that_is_not_given_is_left_out(self):
        for item in ({"price": -1}, {"price": "-1"}, {"minPrice": -1, "maxPrice": -1}):
            self.assertIsNone(adapter._price_label(item), item)
        self.assertEqual(adapter._price_label({"price": 15000}), "15,000 KRW")

    def test_photos_and_payload_encoding(self):
        self.assertIsNone(catchtable.photo_url("https://evil.example/x.jpg"))
        self.assertEqual(
            catchtable.photo_url("http://ugc-images.catchtable.co.kr/shop/manager/images/sample.jpg"),
            "https://ugc-images.catchtable.co.kr/shop/manager/images/sample.jpg",
        )
        encoded = catchtable.encode_payload({"shopRef": SAMPLE_REF}, now_ms=1_700_000_000_000)
        self.assertIn("data", encoded)
        self.assertNotIn(SAMPLE_REF, encoded["data"])


class CatchtableCatalogTest(unittest.TestCase):
    def test_korean_road_requires_same_branch_building_and_floor(self):
        place = dict(name="샘플 라멘", address="서울 중구 명동길 11-2 2층")
        detail = dict(name_ko="샘플라멘", name="Example", address_ko="서울특별시 중구 명동길 11-2 2층")
        self.assertTrue(adapter._seoul_match(place, detail))
        for token in ("11", "11-3", "11-2 3층", "11-2 지하2층"):
            self.assertFalse(adapter._seoul_match(place, dict(detail, address_ko="서울 중구 명동길 "+token)))
        self.assertFalse(adapter._seoul_match(place, dict(detail, name_ko="샘플라멘 분점")))

    def test_verified_cross_listing_reuses_menu_and_unrelated_places_skip_it(self):
        from tabetai.application.integration.combined import completed
        calls = []
        catalog = adapter.CatchtableCatalog(opener=_fake_opener(calls))
        self.assertIsNone(catalog.counterpart({"name": "Sample Ramen", "geo": {"lat": 37, "lng": 128}}, "KR"))
        self.assertFalse(any("/shop/detail" in req.full_url for req, _ in calls))
        place = {"name": "Other", "geo": {"lat": 37.54, "lng": 127.05}}
        self.assertIsNone(catalog.counterpart(place, "KR"))
        self.assertFalse(any("/detail/menu" in req.full_url for req, _ in calls))
        place["name_ko"] = "샘플 라멘"
        self.assertIsNone(catalog.counterpart(place, "JP"))
        found = catalog.counterpart(place, "KR")
        self.assertEqual(found["shop_ref"], SAMPLE_REF)
        self.assertTrue(found["menu"])
        self.assertEqual(sum("/detail/menu" in req.full_url for req, _ in calls), 1)
        self.assertNotIn("menu", completed({}, [found]))
        proven = dict(found, proven=True)
        info = completed({"_menu_failed": True}, [proven])
        self.assertEqual(info["menu_provider"], "catchtable")
        self.assertNotIn("_menu_failed", info)
        self.assertEqual(completed({"menu": ["own"]}, [proven])["menu"], ["own"])

    def test_search_uses_catchtable_rating_and_count(self):
        rows = adapter.CatchtableCatalog(opener=_fake_opener()).search(
            SearchQuery(area="Seongsu", genre="ramen", locale="en", min_rating=4.0)
        )
        self.assertEqual(rows[0]["name"], "Sample Ramen")
        self.assertEqual(rows[0]["rating"], 4.6)
        self.assertEqual(rows[0]["reviews"], 88)
        self.assertEqual(rows[0]["provider"], "catchtable")
        self.assertEqual(rows[0]["telephone"], None)

    def test_cuisine_search_reads_the_area_list_when_keyword_pages_miss(self):
        ramen = _load("keyword.json")
        empty = {"data": {"q": "", "hasNext": False, "shopList": []}}
        bars = {"data": {"q": "성수", "hasNext": False, "shopList": [
            {**ramen["data"]["shopList"][0], "shopName": "Sample Bar", "shopNameKo": "샘플 바",
             "shopNameEn": "Sample Bar", "foodKind": "Dining bar",
             "alias": "sample_bar", "shopRef": "SampleShopRef0002"},
            ramen["data"]["shopList"][0],
        ]}}

        def opener(request, timeout):
            url = request.full_url
            if "/api/v6/search/keyword" not in url:
                raise AssertionError(url)
            query = parse_qs(urlsplit(url).query).get("q", [""])[0]
            if query in {"성수동 라멘", "라멘", "ramen"}:
                return json.dumps(empty).encode("utf-8")
            if query in {"성수동", "Seongsu", "성수"}:
                return json.dumps(bars, ensure_ascii=False).encode("utf-8")
            return json.dumps(empty).encode("utf-8")

        rows = adapter.CatchtableCatalog(opener=opener).search(
            SearchQuery(area="Seongsu", genre="ramen", locale="en")
        )
        self.assertEqual([row["name"] for row in rows], ["Sample Ramen"])

    def test_detail_reads_reviews_and_gallery_collects_photos(self):
        catalog = adapter.CatchtableCatalog(opener=_fake_opener())
        info = catalog.detail(SAMPLE_URL, "en")
        self.assertEqual(info["rating"], 4.6)
        self.assertEqual(info["telephone"], "02-0000-0001")
        self.assertEqual(info["reviews_recent"][0]["excerpt"], "The broth was clear and the noodles were firm.")
        self.assertEqual(info["hours"], "11:30–22:00")
        self.assertEqual([item["name"] for item in info["menu"]], ["Shoyu ramen", "Miso ramen", "Gyoza"])
        self.assertEqual(info["menu"][0]["section"], "Ramen")
        self.assertEqual(info["menu"][1]["name"], "Miso ramen")
        self.assertEqual(info["menu"][1]["desc"], "Rich miso")
        self.assertEqual(info["menu"][1]["price"], "13,000–15,000 KRW")
        self.assertEqual(info["dishes"], info["menu"])
        self.assertEqual(info["menu_status"], "loaded")
        gallery = catalog.gallery({"url": SAMPLE_URL}, "en")
        self.assertGreaterEqual(gallery["count"], 3)
        self.assertIn("https://ugc-images.catchtable.co.kr/shop/manager/images/sample-3.jpg", gallery["photos"])
        self.assertTrue(all(url.startswith("https://") for url in gallery["photos"]))

    def test_menus_keep_every_category_item_and_menu_photo(self):
        parsed = adapter.CatchtableCatalog(opener=_fake_opener()).menus({"url": SAMPLE_URL}, "en")
        self.assertEqual(parsed["menu_status"], "loaded")
        self.assertEqual([item["name"] for item in parsed["menu"]], ["Shoyu ramen", "Miso ramen", "Gyoza"])
        self.assertEqual(parsed["menu_photos"], ["https://ugc-images.catchtable.co.kr/shop/manager/images/menu-board.jpg"])
        self.assertEqual(parsed["dish_photos"], ["https://ugc-images.catchtable.co.kr/shop/manager/images/menu-item.jpg"])
        self.assertEqual(parsed["menu"][0]["source_item_id"],"11")
        self.assertEqual(parsed["menu_scope"],"provider_menu")

    def test_menu_range_and_invalid_price(self):
        parsed=adapter.parse_menu({"noCategoryMenuList":[{"menuName":"Test dish","minPrice":True,"maxPrice":float("inf")}],
                                   "menuImageList":[{"imageUrl":"https://ugc-images.catchtable.co.kr/shop/manager/images/board.jpg"}]})
        self.assertNotIn("price",parsed["menu"][0])
        self.assertEqual(adapter._menu_item({"menuName":"라면","price":"₩10,000"})["currency"],"KRW")
        self.assertEqual(adapter._menu_item({"menuName":"라면","price":"₩10,000"})["price_text"],"₩10,000")
        self.assertEqual(parsed["menu_photos"],["https://ugc-images.catchtable.co.kr/shop/manager/images/board.jpg"])
        board=adapter.parse_menu({"menuImageList":[{"imageUrl":"https://ugc-images.catchtable.co.kr/shop/manager/images/board.jpg"}]})
        self.assertEqual(board["menu_scope"],"menu_photos")

    def test_seats_keep_only_open_times(self):
        times = adapter.CatchtableCatalog(opener=_fake_opener()).seats(
            {"shop_ref": SAMPLE_REF}, "2026-12-30", 2, "19:00"
        )
        self.assertEqual(times, ["11:30", "19:00"])

    def test_search_get_sends_no_cookies(self):
        calls = []
        catchtable.keyword_search("ramen", locale="en", opener=_fake_opener(calls))
        request, timeout = calls[0]
        self.assertIn("api.catchtable.net/api/v6/search/keyword", request.full_url)
        self.assertIn("localeCode=en-US", request.full_url)
        self.assertIsNone(request.get_header("Cookie"))
        self.assertEqual(timeout, 20.0)

    def test_registry_resolves_catchtable_urls(self):
        provider = registry.resolve(name="catchtable")
        self.assertEqual(provider.name, "catchtable")
        self.assertTrue(provider.supports("search"))
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("gallery"))
        self.assertTrue(provider.supports("booking-check"))
        self.assertTrue(provider.supports("recommend"))
        self.assertIn("catchtable", registry.names("search"))
