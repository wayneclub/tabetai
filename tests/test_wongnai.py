"""Offline tests for the signed-out Wongnai HTML provider."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import markets, registry
from tabetai.providers.clients import wongnai
from tabetai.providers.adapters import wongnai as adapter
from tabetai.providers.transport.cooldown import Cooldown

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "wongnai"
SAMPLE_ID = "100001Aa"
SAMPLE_URL = f"https://www.wongnai.com/restaurants/{SAMPLE_ID}"


def _load(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _fake_opener(capture=None):
    def opener(request, timeout):
        if capture is not None:
            capture.append((request, timeout))
        path = urlsplit(request.full_url).path
        if path == "/restaurants":
            return _load("list.html")
        if path.endswith("/reviews"):
            return _load("reviews.html")
        if path.endswith("/photos"):
            return _load("photos.html")
        if path.startswith("/restaurants/"):
            return _load("detail.html")
        raise AssertionError(path)

    return opener


class WongnaiHelpersTest(unittest.TestCase):
    def test_restaurant_ids_from_urls(self):
        self.assertEqual(wongnai.restaurant_id(SAMPLE_URL), SAMPLE_ID)
        self.assertEqual(wongnai.restaurant_id(SAMPLE_ID), SAMPLE_ID)
        self.assertEqual(wongnai.restaurant_id("https://www.wongnai.com/restaurants/sample-sushi"), "sample-sushi")
        self.assertIsNone(wongnai.restaurant_id("https://example.com/restaurants/" + SAMPLE_ID))
        self.assertEqual(wongnai.restaurant_url(SAMPLE_ID), SAMPLE_URL)

    def test_place_cuisine_and_locale_aliases(self):
        self.assertEqual(wongnai.resolve_region("Bangkok"), 1)
        self.assertEqual(wongnai.resolve_region("曼谷"), 1)
        self.assertEqual(wongnai.resolve_region("Chiang Mai"), 373)
        self.assertEqual(wongnai.resolve_region("Phuket"), 843)
        self.assertEqual(wongnai.resolve_region("Sukhumvit"), 1)
        self.assertEqual(wongnai.resolve_region("Bangkok Sukhumvit"), 1)
        self.assertEqual(wongnai.area_query("Bangkok"), (1, None))
        self.assertEqual(wongnai.area_query("Sukhumvit"), (1, "Sukhumvit"))
        self.assertEqual(wongnai.area_query("Bangkok Sukhumvit"), (1, "Sukhumvit"))
        self.assertEqual(wongnai.cuisine_query("拉麵"), "ราเมน")
        self.assertEqual(wongnai.search_queries("sushi"), ["sushi"])
        self.assertEqual(wongnai.locale_code("en"), "en")
        self.assertEqual(wongnai.sort_key("rating"), "1")


class WongnaiCatalogTest(unittest.TestCase):
    def test_request_is_signed_out_html(self):
        calls = []
        data = wongnai.list_restaurants(area="Bangkok", query="sushi", locale="en", opener=_fake_opener(calls))
        self.assertEqual(data["restaurants"][0]["publicId"], SAMPLE_ID)
        request, _timeout = calls[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertTrue(request.full_url.startswith("https://www.wongnai.com/restaurants?"))
        self.assertIsNone(request.get_header("Cookie"))
        query = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(query["regions"], ["1"])
        self.assertEqual(query["q"], ["sushi"])

    def test_neighbourhood_stays_in_the_query(self):
        calls = []
        wongnai.list_restaurants(area="Sukhumvit", query="sushi", locale="en", opener=_fake_opener(calls))
        query = parse_qs(urlsplit(calls[0][0].full_url).query)
        self.assertEqual(query["regions"], ["1"])
        self.assertEqual(query["q"], ["Sukhumvit sushi"])
        calls.clear()
        wongnai.list_restaurants(area="Bangkok Sukhumvit", query="sushi", locale="en", opener=_fake_opener(calls))
        query = parse_qs(urlsplit(calls[0][0].full_url).query)
        self.assertEqual(query["q"], ["Sukhumvit sushi"])

    def test_search_uses_wongnai_rating_and_review_count(self):
        rows = adapter.WongnaiCatalog(opener=_fake_opener()).search(
            SearchQuery(area="Bangkok", genre="sushi", locale="en", min_rating=4.0, market="TH")
        )
        self.assertEqual(rows[0]["name"], "Sample Sushi")
        self.assertEqual(rows[0]["rating"], 4.4)
        self.assertEqual(rows[0]["reviews"], 88)
        self.assertEqual(rows[0]["provider"], "wongnai")
        self.assertEqual(rows[0]["telephone"], "02-000-0000")

    def test_detail_reads_reviews_menu_and_gallery(self):
        catalog = adapter.WongnaiCatalog(opener=_fake_opener())
        info = catalog.detail(SAMPLE_URL, "en")
        self.assertEqual(info["rating"], 4.4)
        self.assertEqual(info["hours"], "Sun 11:00–21:00")
        self.assertEqual(info["reviews_recent"][0]["excerpt"], "The salmon was fresh and the rice was warm.")
        self.assertEqual(info["reviews_recent"][0]["author"], "Sample Guest")
        self.assertEqual(info["menu"][0]["name"], "Salmon Set")
        self.assertEqual(info["menu"][0]["price"], 320)
        self.assertEqual(info["menu"][0]["source"], "dish_hint")
        self.assertEqual(info["menu_status"], "partial")
        self.assertTrue(info["menu_hints_only"])
        self.assertEqual(info["menu_photos"], ["https://img.wongnai.com/p/menu.jpg"])
        self.assertIn("https://img.wongnai.com/p/dish.jpg", info["food_photo_urls"])
        warm = catalog.menus({}, info=info)
        self.assertTrue(warm["menu_hints_only"])
        self.assertEqual(warm["menu_source"], "popular_dishes")
        gallery = catalog.gallery({"url": SAMPLE_URL}, "en")
        self.assertGreaterEqual(gallery["count"], 2)
        self.assertTrue(all(url.startswith("https://") for url in gallery["photos"]))

    def test_registry_resolves_wongnai_urls(self):
        provider = registry.resolve(name="wongnai")
        self.assertEqual(provider.name, "wongnai")
        self.assertEqual(registry.resolve(url=SAMPLE_URL).name, "wongnai")
        self.assertTrue(provider.supports("search"))
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("gallery"))
        self.assertTrue(provider.supports("recommend"))
        self.assertFalse(provider.supports("booking-check"))
        self.assertIn("wongnai", registry.names("search"))

    def test_verification_page_pauses_it_and_th_falls_back(self):
        body = b"<html><title>Just a moment...</title><body>Verify you are human</body></html>"
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"TABETAI_PAUSE_DIR": tmp}):
            with patch.object(wongnai, "_default_open", return_value=body):
                with self.assertRaises(HTTPError) as refused:
                    wongnai.list_restaurants(area="Bangkok", query="sushi")
            self.assertEqual(refused.exception.code, 429)
            self.assertTrue(Cooldown("wongnai").remaining())
            self.assertEqual(markets.select_provider("TH", "Bangkok", command="recommend"), ("TH", "google_maps"))
            self.assertEqual(
                markets.select_provider("TH", "Bangkok", provider="wongnai", command="recommend"),
                ("TH", "wongnai"),
            )
            Cooldown("google_maps").refuse()
            self.assertEqual(markets.select_provider("TH", "Bangkok", command="recommend"), ("TH", "eatigo"))

    def test_detail_reuses_first_review_page_when_fetching_more(self):
        calls = []
        catalog = adapter.WongnaiCatalog(opener=_fake_opener(calls))
        info = catalog.detail(SAMPLE_URL, "en", max_review_pages=2)
        review_pages = [
            parse_qs(urlsplit(req.full_url).query).get("page.number")
            for req, _ in calls
            if urlsplit(req.full_url).path.endswith("/reviews")
        ]
        self.assertEqual(review_pages, [["2"]])
        self.assertGreaterEqual(len(info["reviews_recent"]), 1)


class WongnaiShortlistTest(unittest.TestCase):
    def test_the_host_can_choose_from_this_list(self):
        """Without these two the whole country ended in an error."""
        catalog = adapter.WongnaiCatalog(opener=_fake_opener())
        self.assertTrue(catalog.area_scope("x"))
        self.assertIsNone(catalog.area_scope(""))
        seen = []
        with patch.object(catalog, "detail", return_value={"name": "A", "photo_url": "https://example.invalid/1.jpg"}) as read:
            info = catalog.enrich_shortlist({"url": "https://example.invalid/a"}, "en", on_photos=seen.extend)
        self.assertEqual(info["hero_photo_urls"], ["https://example.invalid/1.jpg"])
        self.assertEqual(seen, info["hero_photo_urls"])
        self.assertFalse(read.call_args.kwargs["include_menu"])
