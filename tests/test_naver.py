"""Offline tests for the signed-out Naver Place GraphQL provider."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from tabetai.localization.i18n import in_traditional_script
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.clients import naver
from tabetai.providers.adapters import naver as adapter

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "naver"
SAMPLE_ID = "1000000001"
SAMPLE_URL = f"https://m.place.naver.com/restaurant/{SAMPLE_ID}/home"


def _load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _fake_opener(capture=None):
    routes = {
        "getRestaurants": _load("list.json"),
        "getDetail": _load("detail.json"),
        "getVisitorReviews": _load("reviews.json"),
        "getVisitorReviewPhotosInVisitorReviewTab": _load("photos.json"),
    }

    def opener(request, timeout):
        if capture is not None:
            capture.append((request, timeout))
        payload = json.loads(request.data.decode("utf-8"))
        operation = payload[0]["operationName"]
        return json.dumps(routes[operation], ensure_ascii=False).encode("utf-8")

    return opener


class NaverHelpersTest(unittest.TestCase):
    def test_restaurant_ids_from_urls(self):
        self.assertEqual(naver.restaurant_id(SAMPLE_URL), SAMPLE_ID)
        self.assertEqual(naver.restaurant_id(SAMPLE_ID), SAMPLE_ID)
        self.assertEqual(
            naver.restaurant_id(f"https://pcmap.place.naver.com/restaurant/{SAMPLE_ID}/home"),
            SAMPLE_ID,
        )
        self.assertIsNone(naver.restaurant_id("https://example.com/restaurant/" + SAMPLE_ID))
        self.assertEqual(
            naver.restaurant_id(f"https://map.naver.com/p/entry/place/{SAMPLE_ID}"),
            SAMPLE_ID,
        )
        self.assertIsNone(naver.restaurant_id("https://map.naver.com/p/search/성수동"))
        self.assertIsNone(naver.restaurant_id("12345"))
        self.assertEqual(naver.restaurant_url(SAMPLE_ID), SAMPLE_URL)
        self.assertEqual(registry.resolve(url=f"https://map.naver.com/p/entry/place/{SAMPLE_ID}").name, "naver")
        self.assertIsNone(registry.owner("https://map.naver.com/p/search/성수동"))

    def test_search_aliases_prefer_korean_place_words(self):
        self.assertEqual(naver.place_query("Seoul"), "서울")
        self.assertEqual(naver.place_query("聖水洞"), "성수동")
        self.assertEqual(naver.place_query("弘大"), "홍대")
        self.assertEqual(naver.cuisine_query("ramen"), "라멘")
        self.assertEqual(naver.cuisine_query("라면"), "라면")
        self.assertEqual(naver.cuisine_query("壽司"), "초밥")
        self.assertEqual(naver.search_text("Seongsu", "ramen"), "성수동 라멘")
        self.assertEqual(naver.search_text("성수동"), "성수동 맛집")
        self.assertEqual(naver.place_query("서울숲"), "서울숲")
        self.assertEqual(naver.place_query("Seoul Forest"), "서울숲")
        self.assertEqual(naver.place_query("성수동 연무장길"), "성수동 연무장길")
        self.assertEqual(naver.place_query("Seongsu Yeonmujang"), "성수동 Yeonmujang")
        self.assertEqual(naver.cuisine_query("spicy ramen"), "spicy 라멘")
        self.assertIsNone(naver.photo_url("https://evil.example/x.jpg"))
        self.assertEqual(
            naver.photo_url("http://ldb-phinf.pstatic.net/sample/ramen.jpg"),
            "https://ldb-phinf.pstatic.net/sample/ramen.jpg",
        )
        self.assertEqual(naver.accept_language("tw"), "zh-TW,zh;q=0.9")
        self.assertEqual(naver.accept_language("en"), "en-US,en;q=0.9")
        self.assertEqual(naver.parse_count("1,740"), 1740)
        self.assertEqual(naver.parse_rating("4.93"), 4.93)

    def test_graphql_posts_json_without_cookies(self):
        calls = []
        data = naver.gql(
            "getRestaurants",
            naver.LIST_QUERY,
            {"input": {"query": "성수동 맛집"}},
            locale="en",
            opener=_fake_opener(calls),
        )
        self.assertEqual(data["restaurants"]["businesses"]["items"][0]["name"], "Sample Ramen")
        request, timeout = calls[0]
        self.assertEqual(request.full_url, "https://api.place.naver.com/graphql")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(request.get_header("Accept-language"), "en-US,en;q=0.9")
        self.assertIsNone(request.get_header("Cookie"))
        self.assertEqual(timeout, 20.0)


class NaverCatalogTest(unittest.TestCase):
    def test_search_uses_visitor_rating_and_count(self):
        rows = adapter.NaverCatalog(opener=_fake_opener()).search(
            SearchQuery(area="Seongsu", genre="ramen", locale="en", min_rating=4.0)
        )
        self.assertEqual(rows[0]["name"], "Sample Ramen")
        self.assertEqual(rows[0]["rating"], 4.8)
        self.assertEqual(rows[0]["reviews"], 88)
        self.assertEqual(rows[0]["provider"], "naver")
        self.assertEqual(rows[0]["telephone"], "02-0000-0001")
        self.assertEqual(len(rows), 1)

    def test_detail_reads_reviews_and_gallery_collects_photos(self):
        catalog = adapter.NaverCatalog(opener=_fake_opener())
        info = catalog.detail(SAMPLE_URL, "en")
        self.assertEqual(info["rating"], 4.8)
        self.assertEqual(info["telephone"], "02-0000-0001")
        self.assertEqual(info["reviews_recent"][0]["excerpt"], "The broth was clear and the noodles were firm.")
        self.assertEqual(info["reviews_recent"][0]["author"], "Sample Guest")
        self.assertNotIn("cursor", info["reviews_recent"][0])
        self.assertTrue(info.get("hours") is None or isinstance(info.get("hours"), str))
        gallery = catalog.gallery({"url": SAMPLE_URL}, "en")
        self.assertGreaterEqual(gallery["count"], 2)
        self.assertTrue(all(url.startswith("https://") for url in gallery["photos"]))

    def test_a_card_uses_the_smaller_copy_of_a_photo(self):
        self.assertEqual(naver.card_photo("https://ldb-phinf.pstatic.net/a/b.jpg"),
                         "https://search.pstatic.net/common/?type=w560_sharpen&src=https%3A%2F%2Fldb-phinf.pstatic.net%2Fa%2Fb.jpg")
        self.assertEqual(naver.card_photo("https://other.example/a.jpg"), "https://other.example/a.jpg")

    def test_a_candidate_brings_its_photos_reviews_and_menu(self):
        catalog, seen = adapter.NaverCatalog(opener=_fake_opener()), []
        info = catalog.enrich_shortlist({"url": SAMPLE_URL}, "en", on_photos=seen.extend)
        self.assertTrue(info["reviews_recent"] and info["hero_photo_urls"])
        self.assertEqual(seen, info["hero_photo_urls"])
        self.assertEqual(info["hero_photo_url"], seen[0])
        self.assertIn("menu", catalog.menus({"url": SAMPLE_URL}, "en", info))

    def test_simplified_text_is_shown_in_traditional_characters(self):
        shown = in_traditional_script({
            "name": "海洋生鱼片爱弘大店", "address": "首尔特别市 松坡区 西面里 1", "url": "https://x.example/鱼",
            "dishes": [{"name": "平壤冷面"}, {"name": "石锅拌饭"}], "note": "国産の魚", "rating": 4.5, "body": "맛있어요"})
        self.assertEqual(shown, {
            "name": "海洋生魚片愛弘大店", "address": "首爾特別市 松坡區 西面里 1", "url": "https://x.example/鱼",
            "dishes": [{"name": "平壤冷麵"}, {"name": "石鍋拌飯"}], "note": "国産の魚", "rating": 4.5, "body": "맛있어요"})

    def test_registry_resolves_naver_urls(self):
        provider = registry.resolve(name="naver")
        self.assertEqual(provider.name, "naver")
        self.assertEqual(registry.resolve(url=SAMPLE_URL).name, "naver")
        self.assertTrue(provider.supports("search"))
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("gallery"))
        self.assertFalse(provider.supports("booking-check"))
        self.assertTrue(provider.supports("recommend"))
        self.assertIn("naver", registry.names("search"))
        self.assertIn("naver", registry.names("recommend"))
