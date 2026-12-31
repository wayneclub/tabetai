"""Offline unit tests for the Zomato client and adapter."""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import markets, registry
from tabetai.providers.adapters import zomato as adapter
from tabetai.providers.clients import zomato as client

FIXTURES = Path(__file__).parent / "fixtures" / "zomato"


def _load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class _FakeHeaders:
    def get_all(self, name: str):
        if name.lower() == "set-cookie":
            return ["csrf=tok123; Path=/", "PHPSESSID=abc; Path=/"]
        return []


class _FakeHTTPResponse:
    def __init__(self, body: str, status: int = 200):
        self._body = body.encode("utf-8")
        self.status = status
        self.headers = _FakeHeaders()

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class TestZomatoParsing(unittest.TestCase):
    def test_slug_of_accepts_venue_urls_and_rejects_bad_inputs(self):
        self.assertEqual(
            client.slug_of("https://www.zomato.com/dubai/jones-the-grocer-al-barsha/info"),
            "dubai/jones-the-grocer-al-barsha",
        )
        self.assertEqual(
            client.slug_of("https://www.zomato.com/es/dubai/jones-the-grocer-al-barsha/menu"),
            "dubai/jones-the-grocer-al-barsha",
        )
        self.assertEqual(
            client.slug_of("/dubai/fishermans-hub-al-barsha"),
            "dubai/fishermans-hub-al-barsha",
        )
        # Reject credentials, foreign hosts, and listing pages
        self.assertIsNone(client.slug_of("https://user:pass@www.zomato.com/dubai/foo/info"))
        self.assertIsNone(client.slug_of("https://evil.example/dubai/foo/info"))
        self.assertIsNone(client.slug_of("https://www.zomato.com/dubai/restaurants"))
        self.assertIsNone(client.slug_of("https://www.zomato.com/dubai/al-barsha-restaurants"))

    def test_city_resolution_multilingual(self):
        self.assertEqual(client.resolve_city_slug("Dubai"), "dubai")
        self.assertEqual(client.resolve_city_slug("杜拜"), "dubai")
        self.assertEqual(client.resolve_city_slug("ドバイ"), "dubai")
        self.assertEqual(client.resolve_city_slug("두바이"), "dubai")
        self.assertEqual(client.resolve_city_slug("Abu Dhabi"), "abudhabi")
        self.assertEqual(client.resolve_city_slug("阿布達比"), "abudhabi")
        self.assertEqual(client.resolve_city_slug("Sharjah"), "sharjah")
        self.assertIsNone(client.resolve_city_slug("Tokyo"))

    def test_locale_mapping(self):
        self.assertEqual(client.lang_prefix("es"), "es")
        self.assertEqual(client.lang_prefix("hi-IN"), "hi")
        self.assertEqual(client.lang_prefix("zh-TW"), "")
        self.assertEqual(client.lang_prefix("ja"), "")
        self.assertTrue(client.accept_language("zh-TW").startswith("zh-TW"))
        self.assertTrue(client.accept_language("ar").startswith("ar-AE"))
        self.assertEqual(client.restaurant_url("dubai/foo", "book", locale="es"), "https://www.zomato.com/es/dubai/foo/book")

    def test_parse_search_response(self):
        rows, meta = client.parse_search_response(_load("search_dubai.json"))
        self.assertEqual(len(rows), 3)
        self.assertGreater(meta["totalResults"], 0)
        first = rows[0]
        self.assertEqual(first["provider"], "zomato")
        self.assertEqual(first["name"], "Jones The Grocer")
        self.assertEqual(first["rating"], 4.5)
        self.assertEqual(first["reviews"], 105)
        self.assertEqual(first["currency"], "AED")
        self.assertEqual(first["price_min"], 110)
        self.assertEqual((first["price_text"], first["average_price_text"]), ("AED 110", "AED 110"))  # for one guest, as elsewhere
        self.assertEqual(first["price_for_two"], "AED 270 for two")
        self.assertEqual(first["area_genre"].split(" / ")[1], first["cuisine"])
        self.assertTrue(first["photo_url"].startswith("https://b.zmtcdn.com/"))
        self.assertNotIn("?", first["photo_url"])

    def test_filter_and_sort_rows(self):
        rows, _ = client.parse_search_response(_load("search_dubai.json"))
        rated = client.filter_and_sort_rows(rows, min_rating=4.5, sort="rating")
        self.assertEqual([r["name"] for r in rated], ["Fisherman's Hub", "Jones The Grocer"])
        limited = client.filter_and_sort_rows(rows, sort="reviews", limit=1)
        self.assertEqual(len(limited), 1)
        self.assertEqual(limited[0]["name"], "Fisherman's Hub")
        kw = client.filter_and_sort_rows(rows, keyword="jones")
        self.assertEqual([r["name"] for r in kw], ["Jones The Grocer"])

    def test_parse_detail_menu_photos_reviews_and_slots(self):
        detail = client.parse_detail(_load("detail_jones.json"), "dubai/jones-the-grocer-al-barsha")
        self.assertEqual(detail["name"], "Jones The Grocer")
        self.assertEqual(detail["res_id"], "20383335")
        self.assertEqual(detail["rating"], 4.5)
        self.assertEqual(detail["reviews"], 105)
        self.assertTrue(detail["bookable"])
        self.assertIsNotNone(detail["geo"])
        self.assertTrue(len(detail["hero_photo_urls"]) >= 1)
        self.assertEqual(detail["offers"][0]["title"], "Flat 15% OFF")

        menu = client.parse_menu(_load("menu_jones.json"))
        self.assertTrue(len(menu["menu_sections"]) >= 1)
        self.assertTrue(len(menu["menu_board_urls"]) >= 1)

        photos = client.parse_photos(_load("photos_jones.json"))
        self.assertTrue(len(photos) >= 1)
        self.assertTrue(all(u.startswith("https://b.zmtcdn.com/") for u in photos))

        revs = client.parse_reviews(_load("reviews_jones.json"))
        self.assertEqual(len(revs), 5)
        self.assertTrue(all(r["excerpt"] for r in revs))
        self.assertNotIn("phone", detail)
        self.assertEqual(detail["telephone"], "8006636255")
        self.assertIn("opening_hours", detail)
        self.assertIn("accepted_payments", detail)

    def test_menu_text_sections_price_notes_and_image_only_state(self):
        data={"page_data":{"sections":{"SECTION_TEXT_MENU":{"menuItems":[{"name":"Rice","items":[{"name":"Spicy bowl","display_price":"AED 42","notes":["spicy"],"options":[{"name":"large","price":"AED 50"}]}]}]},"SECTION_IMAGE_MENU":{"menuItems":[{"pages":[{"url":"https://b.zmtcdn.com/data/review/abc.jpg"}]}]}}}}
        result=client.parse_menu(data)
        self.assertEqual(result["menu"][0]["section"],"Rice")
        self.assertEqual(result["menu"][0]["price_text"],"AED 42")
        self.assertEqual(result["menu"][0]["notes"],["spicy"])
        self.assertEqual(result["menu_status"],"partial")
        del data["page_data"]["sections"]["SECTION_TEXT_MENU"]
        result=client.parse_menu(data)
        self.assertEqual(result["menu_status"],"image_only")
        self.assertEqual(result["menu_photos"],result["menu_board_urls"])

    def test_parse_search_response_reads_top_level_location(self):
        payload = _load("search_dubai.json")
        payload["location"] = {"cityId": 52, "entityId": 52, "cityName": "Abu Dhabi"}
        _rows, meta = client.parse_search_response(payload)
        self.assertEqual(meta["location"]["cityId"], 52)
        self.assertEqual(meta["location"]["cityName"], "Abu Dhabi")

    def test_parse_auto_suggest(self):
        sug = [{
            "entityType": "restaurant",
            "info": {
                "resId": 20165148,
                "name": "Sushi Library",
                "rating": {"aggregate_rating": "4.2", "votes": "86"},
                "locality": {"name": "Dubai Hills, Dubai", "address": "Dubai Hills Mall"},
                "image": {"url": "https://b.zmtcdn.com/data/pictures/8/20165148/sample.jpg?fit=around%7C108%3A108"},
            },
            "actionInfo": {"clickUrl": "/dubai/sushi-library-dubai-hills"},
        }]
        rows = client.parse_auto_suggest(sug)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Sushi Library")
        self.assertEqual(rows[0]["rating"], 4.2)
        self.assertEqual(rows[0]["reviews"], 86)
        self.assertNotIn("?", rows[0]["photo_url"])

        book = client.parse_booking_page(_load("book_jones.json"))
        self.assertEqual(book["min_party_size"], 1)
        self.assertEqual(book["max_party_size"], 15)

        raw_slots = _load("slots_jones.json")
        all_slots = client.parse_time_slots(raw_slots)
        self.assertEqual(all_slots[0], "08:00")
        breakfast = client.parse_time_slots(raw_slots, meal="breakfast")
        self.assertIn("08:00", breakfast)
        self.assertTrue(all(int(t[:2]) <= 11 for t in breakfast))


class TestZomatoAdapter(unittest.TestCase):
    def _make_opener(self, calls: list[str]):
        search_json = json.dumps(_load("search_dubai.json"))
        detail_json = json.dumps(_load("detail_jones.json"))
        menu_json = json.dumps(_load("menu_jones.json"))
        photos_json = json.dumps(_load("photos_jones.json"))
        reviews_json = json.dumps(_load("reviews_jones.json"))
        book_json = json.dumps(_load("book_jones.json"))
        slots_json = json.dumps(_load("slots_jones.json"))

        def opener(url: str, *, method: str = "GET", headers=None, body=None, timeout=15.0):
            calls.append(f"{method} {url}")
            if "/webroutes/auth/csrf" in url:
                return 200, json.dumps({"csrf": "tok123"}), _FakeHeaders()
            if "/webroutes/search/home" in url:
                return 200, search_json, _FakeHeaders()
            if "/webroutes/book/getTimeSlots" in url:
                return 200, slots_json, _FakeHeaders()
            if "/info" in url:
                return 200, detail_json, _FakeHeaders()
            if "/menu" in url:
                return 200, menu_json, _FakeHeaders()
            if "/photos" in url:
                return 200, photos_json, _FakeHeaders()
            if "/reviews" in url:
                return 200, reviews_json, _FakeHeaders()
            if "/book" in url:
                return 200, book_json, _FakeHeaders()
            return 200, search_json, _FakeHeaders()

        return opener

    def test_detail_reuses_photos_for_gallery_without_extra_request(self):
        calls: list[str] = []
        cat = adapter.ZomatoCatalog(client.ZomatoClient(opener=self._make_opener(calls)))
        with patch.object(client._DISK, "read", return_value=None), patch.object(client._DISK, "write"):
            info = cat.detail("https://www.zomato.com/dubai/jones-the-grocer-al-barsha/info")
            self.assertEqual(info["name"], "Jones The Grocer")
            before = len(calls)
            gal = cat.gallery("https://www.zomato.com/dubai/jones-the-grocer-al-barsha/info")
            self.assertEqual(len(calls), before)
            self.assertEqual(gal, info["hero_photo_urls"])

    def test_the_shortlist_reads_only_the_page_that_identifies_the_place(self):
        calls: list[str] = []
        cat = adapter.ZomatoCatalog(client.ZomatoClient(opener=self._make_opener(calls)))
        row = {"provider": "zomato", "url": "https://www.zomato.com/dubai/jones-the-grocer-al-barsha/info", "name": "Jones", "rating": 4.4, "reviews": 90,
               "price_text": "AED 110"}
        with patch.object(client._DISK, "read", return_value=None), patch.object(client._DISK, "write"):
            info = cat.enrich_shortlist(row, "en")
            self.assertEqual(len(calls), 1)
            self.assertEqual(info["price_text"], "AED 110")
            self.assertTrue(info["geo"] and info["telephone"] and info["hours"] and info["_detail_deferred"])
            self.assertEqual((info["rating"], info["reviews"]), (4.4, 90))  # the list's own, which ranked it
            pages = []
            whole = cat.enrich(row, "en", on_details=pages.append)
        self.assertEqual([("reviews_recent" in page, "menu" in page) for page in pages], [(False, False), (True, False)])
        self.assertTrue(whole["menu_sections"])

    def test_a_shortlisted_place_without_its_page_keeps_the_list_row(self):
        cat = adapter.ZomatoCatalog(client.ZomatoClient())
        row = {"provider": "zomato", "url": "https://www.zomato.com/dubai/jones-the-grocer-al-barsha/info", "name": "Jones", "rating": 4.4, "reviews": 90}
        with patch.object(cat._client, "get_page", side_effect=TimeoutError()):
            info = cat.enrich_shortlist(row, "en")
        self.assertEqual((info["name"], info["rating"], info["_detail_deferred"]), ("Jones", 4.4, True))

    def test_listing_uses_search_home_when_sorted_and_booking_check_is_live(self):
        calls: list[str] = []
        cat = adapter.ZomatoCatalog(client.ZomatoClient(opener=self._make_opener(calls)))
        with patch.object(client._DISK, "read", return_value=None), patch.object(client._DISK, "write"):
            rows = cat.listing(SearchQuery(area="Dubai", market="AE", sort="rating", budget_max=150, going_now=True, limit=2))
            self.assertEqual(len(rows), 2)
            self.assertTrue(any("/webroutes/search/home" in c for c in calls))

            menus = cat.menus({"url": "https://www.zomato.com/dubai/jones-the-grocer-al-barsha/info"}, "en", {})
            self.assertTrue(len(menus["menu_sections"]) >= 1)

            bc = cat.booking_check(
                "https://www.zomato.com/dubai/jones-the-grocer-al-barsha/info",
                date="2027-01-02",
                people=2,
                meal="breakfast",
            )
            self.assertTrue(bc["available"])
            self.assertIn("08:00", bc["slots"])
            self.assertTrue(any("/webroutes/book/getTimeSlots" in c for c in calls))

    def test_a_day_without_times_says_why(self):
        cat = adapter.ZomatoCatalog(client.ZomatoClient(opener=self._make_opener([])))

        def check(date="2027-01-05", people=2, two=()):
            with patch.object(client._DISK, "read", return_value=None), patch.object(client._DISK, "write"), \
                    patch.object(client, "parse_time_slots", side_effect=[[], list(two)]):
                found = cat.booking_check("https://www.zomato.com/dubai/jones-the-grocer-al-barsha/info", date=date, people=people, time="19:00")
            return found["slot_available"], found["availability_status"], found.get("availability_reason"), found.get("open_until")

        self.assertEqual(check(), (None, "unknown", "slots_not_listed", None))
        self.assertEqual(check("2027-03-01"), (None, "not_open_yet", "after_the_last_day_on_sale", "2027-01-13"))
        self.assertEqual(check(people=20), (False, "unavailable", "party_too_large", None))
        self.assertEqual(check(people=8, two=["19:00"]), (False, "unavailable", "no_table_for_this_party", None))

    def test_search_home_preserves_applied_cuisine_filter(self):
        captured: list[dict] = []

        def opener(url: str, *, method: str = "GET", headers=None, body=None, timeout=15.0):
            if "/webroutes/auth/csrf" in url:
                return 200, json.dumps({"csrf": "tok123"}), _FakeHeaders()
            if "/webroutes/search/home" in url and body:
                captured.append(json.loads(body.decode("utf-8")))
                return 200, json.dumps(_load("search_dubai.json")), _FakeHeaders()
            return 200, json.dumps(_load("search_dubai.json")), _FakeHeaders()

        zclient = client.ZomatoClient(opener=opener)
        meta = {
            "previousSearchParams": "{}",
            "postbackParams": "{}",
            "totalResults": 425,
            "hasMore": True,
            "filterInfo": {
                "railFilters": [
                    {
                        "filterType": "cuisine_id",
                        "filterValue": "55",
                        "isApplied": True,
                        "postKey": '{"cuisine_id":[55]}',
                    }
                ],
                "modalFilters": {"verticalTabsValue": {}},
            },
        }
        zclient.search_home({"cityId": 51, "entityId": 51, "cityName": "Dubai"}, meta, sort="price_asc")
        self.assertEqual(len(captured), 1)
        filters = json.loads(captured[0]["filters"])["appliedFilter"]
        self.assertTrue(any(f.get("filterType") == "cuisine_id" and f.get("filterValue") == "55" for f in filters))
        self.assertTrue(any(f.get("filterType") == "sort" and f.get("filterValue") == "cost_asc" for f in filters))

    def test_listing_page_2_retains_cuisine_filter_when_response_omits_it(self):
        captured: list[dict] = []
        base_search = _load("search_dubai.json")
        # Page 1 getPage carries cuisine_id=55 in filterInfo
        page1_data = json.loads(json.dumps(base_search))
        page1_data["page_data"]["sections"]["SECTION_SEARCH_META_INFO"]["searchMetaData"]["filterInfo"]["railFilters"].append({
            "filterType": "cuisine_id",
            "filterValue": "55",
            "isApplied": True,
            "postKey": '{"cuisine_id":[55]}',
        })
        # search/home omits filterInfo
        home_data = json.loads(json.dumps(base_search))
        home_data["page_data"]["sections"]["SECTION_SEARCH_META_INFO"]["searchMetaData"]["filterInfo"] = {}

        def opener(url: str, *, method: str = "GET", headers=None, body=None, timeout=15.0):
            if "/webroutes/auth/csrf" in url:
                return 200, json.dumps({"csrf": "tok123"}), _FakeHeaders()
            if "/webroutes/search/home" in url and body:
                captured.append(json.loads(body.decode("utf-8")))
                return 200, json.dumps(home_data), _FakeHeaders()
            return 200, json.dumps(page1_data), _FakeHeaders()

        cat = adapter.ZomatoCatalog(client.ZomatoClient(opener=opener))
        q = SearchQuery(area="Dubai", market="AE", genre="Italian", sort="rating", limit=10)
        with patch.object(client._DISK, "read", return_value=None), patch.object(client._DISK, "write"):
            cat.search_page(q)
            cat.search_page(replace(q, start_page=2))

        self.assertEqual(len(captured), 2)
        for req in captured:
            filters = json.loads(req["filters"])["appliedFilter"]
            self.assertTrue(any(f.get("filterType") == "cuisine_id" and f.get("filterValue") == "55" for f in filters))

    def test_default_transport_uses_web_urlopen(self):
        zclient = client.ZomatoClient()
        payload = json.dumps({"csrf": "abc"})
        with patch("tabetai.providers.transport.web.urlopen", return_value=_FakeHTTPResponse(payload)) as mock_open:
            token, cookie = zclient.get_csrf()
        self.assertEqual(token, "abc")
        self.assertIn("csrf=tok123", cookie)
        mock_open.assert_called_once()
        self.assertEqual(mock_open.call_args.kwargs["provider"], "zomato")

    def test_html_challenge_triggers_rate_limit_without_writing_cooldown(self):
        def opener(url: str, **_kwargs):
            return 200, "<html><body>Just a moment</body></html>", _FakeHeaders()

        zclient = client.ZomatoClient(opener=opener)
        with patch("tabetai.providers.transport.web.limited") as mock_limited, \
             patch.object(client._DISK, "read", return_value=None):
            with self.assertRaises(Exception) as ctx:
                zclient.get_page("/dubai/restaurants", cache_s=0)
        self.assertEqual(getattr(ctx.exception, "code", None), 429)
        mock_limited.assert_called_once()

    def test_registry_and_market_routing(self):
        prov = registry.resolve("zomato", None)
        self.assertEqual(prov.name, "zomato")
        self.assertEqual(registry.resolve(None, "https://www.zomato.com/dubai/foo/info").name, "zomato")
        self.assertIn("zomato", markets.route("AE", "discover").direct)
        self.assertIn("zomato", markets.route("AE", "seats").direct)


if __name__ == "__main__":
    unittest.main()
