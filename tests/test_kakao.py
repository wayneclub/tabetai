"""Offline tests for the signed-out Kakao Map provider."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.clients import kakao
from tabetai.providers.adapters import kakao as adapter

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "kakao"
SAMPLE_ID = "1000000001"
SAMPLE_URL = f"https://place.map.kakao.com/{SAMPLE_ID}"


def _load_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _load(name: str):
    return json.loads(_load_text(name))


def _fake_opener(capture=None):
    def opener(request, timeout):
        if capture is not None:
            capture.append((request, timeout))
        url = request.full_url
        if "search.daum.net" in url:
            return _load_text("list.html").encode("utf-8")
        if "/places/panel3/" in url:
            return json.dumps(_load("panel.json"), ensure_ascii=False).encode("utf-8")
        if "/places/tab/reviews/kakaomap/" in url:
            return json.dumps(_load("reviews.json"), ensure_ascii=False).encode("utf-8")
        if "/places/tab/photos/" in url:
            return json.dumps(_load("photos.json"), ensure_ascii=False).encode("utf-8")
        raise AssertionError(url)

    return opener


class KakaoHelpersTest(unittest.TestCase):
    def test_place_ids_from_urls(self):
        self.assertEqual(kakao.restaurant_id(SAMPLE_URL), SAMPLE_ID)
        self.assertEqual(kakao.restaurant_id(SAMPLE_ID), SAMPLE_ID)
        self.assertEqual(kakao.restaurant_id("https://map.kakao.com/?itemId=" + SAMPLE_ID), SAMPLE_ID)
        self.assertIsNone(kakao.restaurant_id("https://map.kakao.com/?q=성수동"))
        self.assertIsNone(kakao.restaurant_id("https://example.com/" + SAMPLE_ID))
        self.assertEqual(kakao.restaurant_url(SAMPLE_ID), SAMPLE_URL)
        self.assertEqual(registry.resolve(url=SAMPLE_URL).name, "kakao")
        self.assertIsNone(registry.owner("https://map.kakao.com/?q=성수동"))

    def test_a_price_that_is_not_given_is_left_out(self):
        self.assertEqual([adapter._price_label(x) for x in (-1, "-1", 3000, "3000", "시가")],
                         [None, None, "3,000 KRW", "3,000 KRW", "시가"])

    def test_search_aliases_and_photos(self):
        self.assertEqual(kakao.search_text("Seongsu", "ramen"), "성수동 라멘")
        self.assertIsNone(kakao.photo_url("https://evil.example/x.jpg"))
        self.assertEqual(
            kakao.photo_url("http://t1.kakaocdn.net/local/kakaomapPhoto/review/sample.jpg"),
            "https://t1.kakaocdn.net/local/kakaomapPhoto/review/sample.jpg",
        )

    def test_list_html_reads_rating_and_count(self):
        rows = kakao.parse_list(_load_text("list.html"))
        self.assertEqual(rows[0]["name"], "Sample Ramen")
        self.assertEqual(rows[0]["rating"], 4.6)
        self.assertEqual(rows[0]["reviews"], 88)
        self.assertEqual(rows[0]["photo_url"], "https://t1.kakaocdn.net/local/kakaomapPhoto/review/sample.jpg")


class KakaoCatalogTest(unittest.TestCase):
    def test_a_name_that_holds_the_searched_dish_is_kept(self):
        """Daum prints the searched words in bold, so the places named after the dish were the ones lost."""
        page = ('<ul class="list_place"><li> <div class="cont_info"><a href="http://place.map.kakao.com/1000000003?x=1" '
                'class="fn_tit" onclick="a"> 가상<b>돼지국밥</b> 본점 </a> <span class="f_nb">국밥</span>'
                '<span class="txt_addr">부산 가상구 1</span><a class="f_eb"><span class="ico_rwd star_on"></span>4.3 (464) </a>'
                '</div></li></ul>')
        [row] = kakao.parse_list(page)
        self.assertEqual((row["name"], row["rating"], row["reviews"]), ("가상돼지국밥 본점", 4.3, 464))

    def test_search_uses_kakao_rating_and_count(self):
        rows = adapter.KakaoCatalog(opener=_fake_opener()).search(
            SearchQuery(area="Seongsu", genre="ramen", locale="en", min_rating=4.0)
        )
        self.assertEqual(rows[0]["name"], "Sample Ramen")
        self.assertEqual(rows[0]["rating"], 4.6)
        self.assertEqual(rows[0]["reviews"], 88)
        self.assertEqual(rows[0]["provider"], "kakao")
        self.assertEqual(len(rows), 1)

    def test_detail_reads_reviews_and_gallery_collects_photos(self):
        catalog = adapter.KakaoCatalog(opener=_fake_opener())
        info = catalog.detail(SAMPLE_URL, "en")
        self.assertEqual(info["rating"], 4.6)
        self.assertEqual(info["telephone"], "02-0000-0001")
        self.assertEqual(info["reviews_recent"][0]["excerpt"], "The broth was clear and the noodles were firm.")
        self.assertIn("11:30 ~ 20:00", info["hours"])
        self.assertEqual([item["name"] for item in info["menu"]], ["Shoyu ramen", "Gyoza", "Shoyu ramen", "Karaage set", "Karaage set"])
        self.assertEqual([item["source"] for item in info["menu"]], ["official_menu", "official_menu", "delivery", "delivery", "pickup"])
        self.assertEqual(info["menu"][0]["desc"], "Clear broth")
        self.assertEqual(info["menu"][0]["price"], "12,000 KRW")
        self.assertEqual(info["dishes"], info["menu"])
        self.assertEqual(info["menu_status"], "loaded")
        gallery = catalog.gallery({"url": SAMPLE_URL}, "en")
        self.assertGreaterEqual(gallery["count"], 3)
        self.assertIn("https://t1.kakaocdn.net/local/kakaomapPhoto/review/sample-3.jpg", gallery["photos"])
        self.assertTrue(all(url.startswith("https://") for url in gallery["photos"]))

    def test_menus_keep_official_and_delivery_items(self):
        parsed = adapter.KakaoCatalog(opener=_fake_opener()).menus({"url": SAMPLE_URL}, "en")
        self.assertEqual(parsed["menu_status"], "loaded")
        self.assertEqual([item["name"] for item in parsed["menu"]], ["Shoyu ramen", "Gyoza", "Shoyu ramen", "Karaage set", "Karaage set"])
        self.assertEqual(parsed["menu_photos"], ["https://t1.kakaocdn.net/local/kakaomapPhoto/review/menu-board.jpg"])
        self.assertIn("https://t1.kakaocdn.net/local/kakaomapPhoto/review/menu-item.jpg", parsed["dish_photos"])
        self.assertIn("https://t1.kakaocdn.net/place/sample-set.jpg", parsed["dish_photos"])
        self.assertEqual(parsed["menu_scope"], "provider_menu")

    def test_menu_boards_only_and_invalid_numeric_values(self):
        parsed=adapter.parse_menus({"menu":{"menus":{"photos":[{"url":"https://t1.kakaocdn.net/place/board.jpg"}]}}})
        self.assertEqual(parsed["menu_scope"],"menu_photos")
        self.assertFalse(parsed["menu"])
        self.assertIsNone(adapter._price_label(True))
        self.assertIsNone(adapter._price_label(float("inf")))
        self.assertEqual(adapter._menu_item({"name":"국수","price":"10,000원"})["currency"],"KRW")
        self.assertEqual(adapter._menu_item({"name":"국수","price":"10,000원"})["price_text"],"10,000원")

    def test_search_get_sends_no_cookies(self):
        calls = []
        kakao.list_restaurants("성수동 라멘", opener=_fake_opener(calls))
        request, timeout = calls[0]
        self.assertIn("search.daum.net/search", request.full_url)
        self.assertIsNone(request.get_header("Cookie"))
        self.assertEqual(timeout, 20.0)

    def test_a_card_uses_the_smaller_copy_of_a_photo(self):
        self.assertEqual(kakao.card_photo("https://t1.kakaocdn.net/mystore/A1"),
                         "https://img1.kakaocdn.net/cthumb/local/R736x0.q50/?fname=https%3A%2F%2Ft1.kakaocdn.net%2Fmystore%2FA1")
        self.assertIn("/R400x0.q50/", kakao.card_photo("https://t1.kakaocdn.net/local/kakaomapPhoto/review/A1"))
        self.assertEqual(kakao.card_photo("https://other.example/a.jpg"), "https://other.example/a.jpg")

    def test_a_candidate_brings_its_photos_reviews_and_menu(self):
        catalog, seen = adapter.KakaoCatalog(opener=_fake_opener()), []
        info = catalog.enrich_shortlist({"url": SAMPLE_URL}, "en", on_photos=seen.extend)
        self.assertTrue(info["reviews_recent"] and info["hero_photo_urls"])
        self.assertEqual(seen, info["hero_photo_urls"])
        self.assertEqual(info["hero_photo_url"], seen[0])
        self.assertIn("menu", catalog.menus({"url": SAMPLE_URL}, "en", info))

    def test_registry_resolves_kakao_urls(self):
        provider = registry.resolve(name="kakao")
        self.assertEqual(provider.name, "kakao")
        self.assertTrue(provider.supports("search"))
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("gallery"))
        self.assertFalse(provider.supports("booking-check"))
        self.assertTrue(provider.supports("recommend"))
        self.assertIn("kakao", registry.names("search"))
        self.assertIn("kakao", registry.names("recommend"))
