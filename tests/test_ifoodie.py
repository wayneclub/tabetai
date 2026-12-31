"""Offline tests for the signed-out iFoodie JSON provider."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.clients import ifoodie
from tabetai.providers.adapters import ifoodie as adapter

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "ifoodie"
SAMPLE_ID = "aaaaaaaaaaaaaaaaaaaaaaaa"
SAMPLE_URL = f"https://ifoodie.tw/restaurant/{SAMPLE_ID}-Sample-Beef-Noodles"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _fake_opener(capture=None):
    routes = {
        "/api/restaurant/explore/": _load("explore.json"),
        f"/api/restaurant/{SAMPLE_ID}/": _load("detail.json"),
        "/api/checkin/": _load("checkin.json"),
        f"/api/restaurant/{SAMPLE_ID}/photos/": _load("photos.json"),
        f"/api/restaurant/{SAMPLE_ID}/dish/": _load("dish.json"),
        f"/api/restaurant/{SAMPLE_ID}/menu/": _load("menu.json"),
    }

    def opener(request, timeout):
        if capture is not None:
            capture.append((request, timeout))
        path = urlsplit(request.full_url).path
        payload = routes[path]
        if path.endswith(("/dish/", "/menu/")) and int(parse_qs(urlsplit(request.full_url).query).get("offset", ["0"])[0]):
            payload = {**payload, "response": []}
        return json.dumps(payload, ensure_ascii=False).encode("utf-8")

    return opener


class IFoodieHelpersTest(unittest.TestCase):
    def test_restaurant_ids_from_urls(self):
        self.assertEqual(ifoodie.restaurant_id(SAMPLE_URL), SAMPLE_ID)
        self.assertEqual(ifoodie.restaurant_id(SAMPLE_ID), SAMPLE_ID)
        self.assertIsNone(ifoodie.restaurant_id("https://example.com/restaurant/" + SAMPLE_ID))
        self.assertEqual(
            ifoodie.restaurant_url(SAMPLE_ID, "Sample Beef Noodles"),
            "https://ifoodie.tw/restaurant/aaaaaaaaaaaaaaaaaaaaaaaa-Sample%20Beef%20Noodles",
        )

    def test_place_cuisine_and_locale_aliases(self):
        self.assertEqual(ifoodie.resolve_place("Taipei"), ("台北市", None))
        self.assertEqual(ifoodie.resolve_place("台北 大安區"), ("台北市", "大安區"))
        self.assertEqual(ifoodie.resolve_place("西門町"), ("台北市", "萬華區"))
        self.assertEqual(ifoodie.cuisine_query("ramen"), "拉麵")
        self.assertEqual(ifoodie.cuisine_query("라면"), "拉麵")
        self.assertEqual(ifoodie.search_queries("sushi"), ["sushi", "壽司"])
        self.assertEqual(ifoodie.sort_key("rating"), "rating")
        self.assertEqual(ifoodie.api_sort("rating"), "popular")
        self.assertEqual(ifoodie.price_level(200), "2")


class IFoodieApiTest(unittest.TestCase):
    def test_request_is_signed_out_json(self):
        calls = []
        data = ifoodie.api_get("/restaurant/explore/", {"city_name": "台北市"}, opener=_fake_opener(calls))
        self.assertEqual(data["response"][0]["ifoodie_rating"], 4.4)
        request, _timeout = calls[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertTrue(request.full_url.startswith("https://ifoodie.tw/api/restaurant/explore/"))
        self.assertIsNone(request.get_header("Cookie"))
        self.assertEqual(parse_qs(urlsplit(request.full_url).query)["city_name"], ["台北市"])

    def test_taiwan_listing_reuses_public_card_data(self):
        calls = []
        catalog = adapter.IFoodieCatalog(opener=_fake_opener(calls))
        row = catalog.listing(SearchQuery(area="Taipei", market="TW"))[0]
        self.assertEqual(catalog.enrich_for_ranking(row)["reviews"], 88)
        self.assertTrue(row["area_genre"].startswith("Taipei / "))
        self.assertEqual(len(calls), 1)
        with self.assertRaises(ValueError):
            catalog.listing(SearchQuery(area="Taipei", market="JP"))

    def test_search_uses_ifoodie_rating_and_visit_count(self):
        rows = adapter.IFoodieCatalog(opener=_fake_opener()).search(
            SearchQuery(area="Taipei", genre="ramen", locale="en", min_rating=4.0)
        )
        self.assertEqual(rows[0]["name"], "Sample Beef Noodles")
        self.assertEqual(rows[0]["rating"], 4.4)
        self.assertEqual(rows[0]["reviews"], 88)
        self.assertEqual(rows[0]["provider"], "ifoodie")

    def test_search_keeps_paging_until_rated_rows_fill_the_limit(self):
        pages = {
            0: {
                "success": True,
                "response": [
                    {"id": f"{n:024x}", "name": f"Unrated Shop {n}", "ifoodie_rating": 0, "visit_cnt": 1}
                    for n in range(30)
                ],
                "info": {},
            },
            30: {
                "success": True,
                "response": [
                    {"id": "dddddddddddddddddddddddd", "name": "High Shop", "ifoodie_rating": 4.8, "visit_cnt": 20,
                     "cover_url": "https://lh3.googleusercontent.com/high=s600"},
                    {"id": "eeeeeeeeeeeeeeeeeeeeeeee", "name": "Mid Shop", "ifoodie_rating": 4.2, "visit_cnt": 40,
                     "cover_url": "https://lh3.googleusercontent.com/mid=s600"},
                ],
                "info": {},
            },
        }

        def opener(request, timeout):
            query = parse_qs(urlsplit(request.full_url).query)
            self.assertEqual(query.get("order_by"), ["popular"])
            offset = int((query.get("offset") or ["0"])[0])
            return json.dumps(pages[offset], ensure_ascii=False).encode("utf-8")

        rows = adapter.IFoodieCatalog(opener=opener).search(
            SearchQuery(area="Taipei", limit=2, min_rating=3.6, sort="rating")
        )
        self.assertEqual([row["name"] for row in rows], ["High Shop", "Mid Shop"])
        self.assertEqual(rows[0]["rating"], 4.8)

    def test_photos_of_blogs_and_visitors_never_reach_a_card(self):
        row = adapter._normalize_row({
            "id": SAMPLE_ID, "name": "Sample Beef Noodles", "ifoodie_rating": 4.4, "visit_cnt": 88,
            "cover_url": "https://lh3.googleusercontent.com/cover=s600", "ai_photos": [{"url": "https://lh6.ggpht.com/sample-ai=s600"}],
        })
        self.assertIsNone(row["photo_url"])

    def test_detail_reads_checkins_and_gallery_collects_photos(self):
        catalog = adapter.IFoodieCatalog(opener=_fake_opener())
        info = catalog.detail(SAMPLE_URL, "tw")
        self.assertEqual(info["rating"], 4.4)
        self.assertEqual(info["telephone"], "02-0000-0000")
        self.assertEqual(info["reviews_recent"][0]["excerpt"], "The broth was clear and the beef was tender.")
        self.assertEqual(info["reviews_recent"][0]["language"], "zh-TW")
        self.assertEqual([item["name"] for item in info["menu"]], ["清燉牛肉麵", "紅燒牛肉麵"])
        self.assertEqual(info["menu"][0]["price"], 220)
        self.assertEqual(info["menu"][0]["price_text"], "TWD 220")
        self.assertEqual(info["menu_photos"], [
            "https://lh3.googleusercontent.com/sample-menu=s600",
            "https://lh4.googleusercontent.com/sample-menu-2=s600",
        ])
        self.assertEqual(info["menu_status"], "partial")
        gallery = catalog.gallery({"url": SAMPLE_URL}, "en")
        self.assertGreaterEqual(gallery["count"], 2)
        self.assertTrue(all(url.startswith("https://") for url in gallery["photos"]))
        self.assertEqual(gallery["menu_photos"][0], "https://lh3.googleusercontent.com/sample-menu=s600")

    def test_menu_reads_overlap_and_a_failed_photo_does_not_erase_dishes(self):
        from threading import Barrier
        from unittest.mock import patch
        gate = Barrier(2, timeout=3)

        def photos(*args, **kwargs):
            gate.wait()
            raise OSError("unavailable")

        def dishes(*args, **kwargs):
            gate.wait()
            return [{"name": "Soup", "price": 100}]

        with patch.object(ifoodie, "menu_photos", photos), patch.object(ifoodie, "dishes", dishes):
            data = adapter.IFoodieCatalog()._menu_fields(SAMPLE_ID, {})
        self.assertEqual(data["menu"][0]["name"], "Soup")
        self.assertEqual(data["menu_status"], "partial")
        self.assertEqual(data["menu_scope"],"recommended_items")

    def test_quick_menu_marks_deferred_photos_and_link_only(self):
        from unittest.mock import patch
        with patch.object(ifoodie,"dishes",return_value=[]), patch.object(ifoodie,"menu_photos") as photos:
            result=adapter.IFoodieCatalog()._menu_fields(SAMPLE_ID,{"menu_url":"https://example.org/menu.pdf"},images=False)
        photos.assert_not_called()
        self.assertEqual(result["menu_status"],"partial")
        self.assertEqual(result["menu_scope"],"menu_link")
        self.assertTrue(result["_menus_deferred"])
        self.assertEqual(result["menu_url"],"https://example.org/menu.pdf")

    def test_menu_page_keeps_first_valid_rows_after_failed_followup(self):
        def opener(req,timeout):
            offset=int(parse_qs(urlsplit(req.full_url).query)["offset"][0])
            if offset:
                raise OSError("failed")
            return json.dumps({"success":True,"response":[{"id":"1","name":"Soup"}]}).encode()
        rows=ifoodie.dishes(SAMPLE_ID,opener=opener)
        self.assertEqual(len(rows),1)
        self.assertTrue(rows.partial)

    def test_menu_request_sends_the_public_web_token(self):
        calls = []
        ifoodie.menu_photos(SAMPLE_ID, opener=_fake_opener(calls))
        request, _timeout = calls[0]
        query = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(query["tok"], ["ifoodie"])
        self.assertIsNone(request.get_header("Cookie"))

    def test_menu_falls_back_to_published_dish_names(self):
        def opener(request, timeout):
            path = urlsplit(request.full_url).path
            if path.endswith("/dish/") or path.endswith("/menu/"):
                return json.dumps({"success": True, "response": [], "info": {}}, ensure_ascii=False).encode("utf-8")
            return _fake_opener()(request, timeout)

        info = adapter.IFoodieCatalog(opener=opener).detail(SAMPLE_URL, "tw")
        self.assertEqual(info["menu"], [{"name": "清燉牛肉麵"}])
        self.assertEqual(info["menu_status"], "partial")

    def test_registry_resolves_ifoodie_urls(self):
        provider = registry.resolve(name="ifoodie")
        self.assertEqual(provider.name, "ifoodie")
        self.assertEqual(registry.resolve(url=SAMPLE_URL).name, "ifoodie")
        self.assertTrue(provider.supports("search"))
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("gallery"))
        self.assertFalse(provider.supports("booking-check"))
        self.assertFalse(provider.supports("recommend"))
        self.assertIn("ifoodie", registry.names("search"))
