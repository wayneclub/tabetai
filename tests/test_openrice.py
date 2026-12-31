"""Offline tests for the signed-out OpenRice JSON provider."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import markets, registry
from tabetai.providers.clients import openrice
from tabetai.providers.adapters import openrice as adapter
from tabetai.providers.transport.cooldown import Cooldown

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "openrice"
SAMPLE_ID = "100001"
SAMPLE_URL = "https://www.openrice.com/en/hongkong/r-sample-sushi-r100001"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _fake_opener(capture=None):
    def opener(request, timeout):
        if capture is not None:
            capture.append((request, timeout))
        path = urlsplit(request.full_url).path
        if path == "/api/v2/search":
            return json.dumps(_load("search.json"), ensure_ascii=False).encode("utf-8")
        if path == "/api/v2/review":
            return json.dumps(_load("reviews.json"), ensure_ascii=False).encode("utf-8")
        raise AssertionError(path)

    return opener


class OpenRiceHelpersTest(unittest.TestCase):
    def test_every_cuisine_of_a_place_counts(self):
        from tabetai.domain.regional import FoodIntent
        from tabetai.presentation.muse.recommendation import asked_first
        from tabetai.providers.adapters.openrice import _normalize_row
        row = _normalize_row({"poiId": 1, "name": "Sample", "categories": [{"name": "潮州菜"}, {"name": "火鍋"}]}, "銅鑼灣")
        self.assertEqual((row["area_genre"], row["cuisine"]), ("銅鑼灣 / 潮州菜, 火鍋", "潮州菜"))
        # Alone 火鍋 also names the Japanese kind, which the food catalog files under another dish.
        intent = FoodIntent("hot_pot", {}, {"火鍋": "nabe"}, {})
        self.assertTrue(intent.matches(row))
        self.assertEqual(asked_first("潮州菜, 火鍋", "hot_pot"), "火鍋, 潮州菜")  # the header has room for one
        self.assertFalse(intent.matches({**row, "area_genre": "銅鑼灣 / 潮州菜"}))

    def test_restaurant_ids_from_urls(self):
        self.assertEqual(openrice.restaurant_id(SAMPLE_URL), SAMPLE_ID)
        self.assertEqual(openrice.restaurant_id(SAMPLE_ID), SAMPLE_ID)
        self.assertIsNone(openrice.restaurant_id("https://example.com/r-sample-sushi-r100001"))
        self.assertEqual(
            openrice.restaurant_url(SAMPLE_ID, "Sample Sushi", "en"),
            SAMPLE_URL,
        )

    def test_place_cuisine_and_locale_aliases(self):
        self.assertEqual(openrice.place_query("Hong Kong"), "Hong Kong")
        self.assertEqual(openrice.place_query("中環"), "中環")
        self.assertEqual(openrice.place_query("Causeway Bay"), "Causeway Bay")
        self.assertEqual(openrice.place_query("Central, Hong Kong"), "Central")
        self.assertEqual(openrice.place_query("Wan Chai, Hong Kong"), "Wan Chai")
        self.assertEqual(openrice.place_query("中環, 香港"), "中環")
        self.assertEqual(openrice.name_hint(SAMPLE_URL), "sample sushi")
        self.assertEqual(
            openrice.restaurant_url(SAMPLE_ID, "壽司郎", "tw"),
            "https://www.openrice.com/zh/hongkong/r-%E5%A3%BD%E5%8F%B8%E9%83%8E-r100001",
        )
        self.assertEqual(openrice.cuisine_query("點心"), "點心")
        self.assertEqual(openrice.search_queries("sushi"), ["sushi"])
        self.assertEqual(openrice.locale_code("tw"), "zh")
        self.assertEqual(openrice.sort_key("rating"), "ORScoreDesc")
        self.assertEqual(openrice.review_rating(46), 4.6)
        self.assertEqual(openrice.plain("Good [IMG:1] rice"), "Good rice")
        self.assertEqual(adapter._price({"priceRangeId": 4}), "HK$201-400")


class OpenRiceCatalogTest(unittest.TestCase):
    def test_request_is_signed_out_json(self):
        calls = []
        data = openrice.search(what="sushi", where="Hong Kong", locale="en", opener=_fake_opener(calls))
        self.assertEqual(data["restaurants"][0]["poiId"], 100001)
        request, _timeout = calls[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertTrue(request.full_url.startswith("https://www.openrice.com/api/v2/search?"))
        self.assertIsNone(request.get_header("Cookie"))
        query = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(query["uiCity"], ["hongkong"])
        self.assertEqual(query["what"], ["sushi"])

    def test_a_verification_page_is_a_refusal(self):
        with self.assertRaises(HTTPError) as refused:
            openrice.search(what="sushi", opener=lambda request, timeout: b"\n<html>checking</html>")
        self.assertEqual(refused.exception.code, 429)

    def test_a_verification_page_pauses_it_and_hk_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"TABETAI_PAUSE_DIR": tmp}):
            with patch.object(openrice, "_default_open", return_value=b"\n<html>checking</html>"):
                with self.assertRaises(HTTPError) as refused:
                    openrice.search(what="sushi")
            self.assertEqual(refused.exception.code, 429)
            self.assertTrue(Cooldown("openrice").remaining())
            self.assertEqual(markets.select_provider("HK", "Hong Kong", command="recommend"), ("HK", "google_maps"))
            self.assertEqual(
                markets.select_provider("HK", "Hong Kong", provider="openrice", command="recommend"),
                ("HK", "openrice"),
            )
            Cooldown("google_maps").refuse()
            self.assertEqual(markets.select_provider("HK", "Hong Kong", command="recommend"), ("HK", "eatigo"))

    def test_search_uses_openrice_rating_and_review_count(self):
        rows = adapter.OpenRiceCatalog(opener=_fake_opener()).search(
            SearchQuery(area="Hong Kong", genre="sushi", locale="en", min_rating=4.0, market="HK")
        )
        self.assertEqual(rows[0]["name"], "Sample Sushi")
        self.assertEqual(rows[0]["rating"], 4.6)
        self.assertEqual(rows[0]["reviews"], 88)
        self.assertEqual(rows[0]["provider"], "openrice")
        self.assertEqual(rows[0]["telephone"], "2000 0000")

    def test_menu_reuses_same_locale_shortlist_without_skipping_reviews(self):
        calls = []
        fixture = _fake_opener(calls)

        def partial(request, timeout):
            body = fixture(request, timeout)
            if urlsplit(request.full_url).path.endswith("/review"):
                page = json.loads(body)
                page["results"][0]["poi"].pop("poiHours")
                return json.dumps(page).encode()
            return body

        catalog = adapter.OpenRiceCatalog(opener=partial)
        row = catalog.search(SearchQuery(market="HK", area="Hong Kong", locale="en"))[0]
        calls.clear()
        menu = catalog.menus(row, "en")
        self.assertEqual(menu["menu"][0]["name"], "Salmon Set")
        self.assertEqual(menu["menu_status"], "partial")
        self.assertTrue(menu["menu_hints_only"])
        self.assertEqual(menu["menu_photos"], [])
        self.assertEqual(menu["menu"][0]["source"], "dish_hint")
        self.assertEqual([urlsplit(r.full_url).path for r, _ in calls], ["/api/v2/review"])
        calls.clear()
        catalog.menus(row, "tw")
        self.assertEqual([urlsplit(r.full_url).path for r, _ in calls], ["/api/v2/review", "/api/v2/search"])

    def test_detail_reads_reviews_menu_and_gallery(self):
        catalog = adapter.OpenRiceCatalog(opener=_fake_opener())
        info = catalog.detail(SAMPLE_URL, "en")
        self.assertEqual(info["rating"], 4.6)
        self.assertEqual(info["hours"], "Mon 12:00–15:00, 18:00–22:00")
        self.assertEqual(info["reviews_recent"][0]["excerpt"], "The salmon was fresh and the rice was warm.")
        self.assertEqual(info["reviews_recent"][0]["author"], "Sample Guest")
        self.assertEqual(info["reviews_recent"][0]["rating"], 4.6)
        self.assertEqual(info["menu"][0]["name"], "Salmon Set")
        gallery = catalog.gallery({"url": SAMPLE_URL}, "en")
        self.assertGreaterEqual(gallery["count"], 2)
        self.assertTrue(all(url.startswith("https://") for url in gallery["photos"]))

    def test_registry_resolves_openrice_urls(self):
        provider = registry.resolve(name="openrice")
        self.assertEqual(provider.name, "openrice")
        self.assertEqual(registry.resolve(url=SAMPLE_URL).name, "openrice")
        self.assertTrue(provider.supports("search"))
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("gallery"))
        self.assertTrue(provider.supports("recommend"))
        self.assertTrue(provider.supports("booking-check"))
        self.assertIn("openrice", registry.names("search"))

    def test_detail_without_reviews_uses_the_url_name(self):
        def opener(request, timeout):
            path = urlsplit(request.full_url).path
            if path == "/api/v2/review":
                return json.dumps(_load("reviews-empty.json"), ensure_ascii=False).encode("utf-8")
            if path == "/api/v2/search":
                return json.dumps(_load("search.json"), ensure_ascii=False).encode("utf-8")
            raise AssertionError(path)

        info = adapter.OpenRiceCatalog(opener=opener).detail(SAMPLE_URL, "en")
        self.assertEqual(info["name"], "Sample Sushi")
        self.assertEqual(info["rating"], 4.6)
        self.assertEqual(info["hours"], "Mon 12:00–15:00, 18:00–22:00")


class OpenRiceShortlistTest(unittest.TestCase):
    def test_the_host_can_choose_from_this_list(self):
        """Without these two the whole country ended in an error."""
        catalog = adapter.OpenRiceCatalog(opener=_fake_opener())
        self.assertTrue(catalog.area_scope("x"))
        self.assertIsNone(catalog.area_scope(""))
        seen = []
        with patch.object(catalog, "detail", return_value={"name": "A", "photo_url": "https://example.invalid/1.jpg"}) as read:
            info = catalog.enrich_shortlist({"url": "https://example.invalid/a"}, "en", on_photos=seen.extend)
        self.assertEqual(info["hero_photo_urls"], ["https://example.invalid/1.jpg"])
        self.assertEqual(seen, info["hero_photo_urls"])
        self.assertFalse(read.call_args.kwargs["include_menu"])
