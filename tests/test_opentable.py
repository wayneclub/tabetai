"""Sanitized unit tests for the OpenTable provider adapter and registry wiring."""

import json
import sys
from argparse import Namespace
from pathlib import Path
from unittest import TestCase
from unittest.mock import create_autospec, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.adapters import opentable

MULTI_SEARCH_PAYLOAD = {
    "data": {
        "restaurantSearchV2": {
            "searchResults": {
                "restaurants": [
                    {
                        "restaurantId": 53258,
                        "name": "見本亭 銀座",
                        "neighborhood": {"name": "銀座"},
                        "primaryCuisine": {"name": "寿司"},
                        "priceBand": {"name": "$31 to $50"},
                        "statistics": {"reviews": {"allTimeTextReviewCount": 12, "ratings": {"overall": {"rating": 4.6}}}},
                        "coordinates": {"latitude": 35.6691, "longitude": 139.7599},
                        "address": {"line1": "1 Sample St", "city": "Chuo", "state": "Tokyo"},
                        "diningStyle": "Casual Elegant",
                        "features": {"counter": True, "bar": False, "outdoor": False},
                        "privateDining": {"hasPrivateDining": True},
                        "awards": [{"name": "MICHELIN", "year": 2025}],
                        "photos": {"gallery": {"photos": [{"thumbnails": [{"url": "https://resizer.otstatic.com/v4/photos/1?width=640&height=360"}]}]}},
                    },
                    {
                        "restaurantId": 53259,
                        "name": "見本亭 低い",
                        "neighborhood": {"name": "銀座"},
                        "primaryCuisine": {"name": "寿司"},
                        "priceBand": {"name": "$50 and over"},
                        "statistics": {"reviews": {"allTimeTextReviewCount": 3, "ratings": {"overall": {"rating": 3.2}}}},
                        "coordinates": {"latitude": 35.6700, "longitude": 139.7600},
                        "features": {"counter": False, "bar": True, "outdoor": False},
                        "privateDining": {"hasPrivateDining": False},
                    },
                ]
            }
        }
    }
}

AUTOCOMPLETE_PAYLOAD = {
    "data": {
        "autocomplete": {
            "autocompleteResults": [
                {
                    "id": "2025",
                    "type": "Location",
                    "name": "銀座",
                    "country": "日本",
                    "metroId": 201,
                    "latitude": 35.6713,
                    "longitude": 139.7637,
                },
                {
                    "id": "53258",
                    "type": "Restaurant",
                    "name": "見本亭 銀座",
                    "country": "日本",
                    "metroId": 201,
                    "neighborhoodName": "銀座",
                    "latitude": 35.6691,
                    "longitude": 139.7599,
                },
            ]
        }
    }
}

AVAILABILITY_PAYLOAD = {
    "data": {
        "availability": [
            {
                "restaurantId": 53258,
                "availabilityDays": [
                    {
                        "slots": [
                            {"dateTime": "2027-01-19T18:00:00", "isAvailable": True, "type": "Standard", "points": 100},
                            {"dateTime": "2027-01-19T18:30:00", "isAvailable": False, "type": "Standard"},
                        ]
                    }
                ],
            }
        ]
    }
}


class ListingAddressTest(TestCase):
    def test_the_name_and_a_repeated_city_are_left_out(self):
        from tabetai.providers.adapters.opentable import _listing_address
        self.assertEqual(_listing_address({"line1": "Sample Bistro", "line2": "6 Rue Sample", "city": "Paris"}, "Sample Bistro"),
                         "6 Rue Sample, Paris")
        self.assertEqual(_listing_address({"line1": "Calle Sample 34", "city": "Barcelona", "state": "Barcelona"}, "X"),
                         "Calle Sample 34, Barcelona")


class OpenTableTest(TestCase):
    def test_registry_resolves_opentable_urls_and_commands(self):
        provider = registry.resolve(url="https://www.opentable.jp/r/sample-ginza")
        self.assertEqual(provider.name, "opentable")
        self.assertEqual(registry.resolve(url="https://www.opentable.com/r/sample-ginza").name, "opentable")
        self.assertEqual(registry.resolve(url="https://www.opentable.com.tw/r/sample-taipei").name, "opentable")
        self.assertTrue(provider.supports("search"))
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("booking-check"))
        self.assertTrue(provider.supports("session-sync"))

    def test_restaurant_id_and_booking_link(self):
        self.assertEqual(opentable.restaurant_id("https://www.opentable.jp/r/sample-ginza"), "sample-ginza")
        self.assertEqual(opentable.restaurant_id("https://www.opentable.jp/restaurant/profile?rid=53258"), "53258")
        self.assertEqual(opentable.restaurant_id("53258"), "53258")
        self.assertIsNone(opentable.restaurant_id("https://evil.example/r/sample-ginza"))
        self.assertEqual(opentable.booking_link("53258"), "https://www.opentable.jp/restaurant/profile/53258")
        self.assertEqual(opentable.booking_link("sample-ginza"), "https://www.opentable.jp/r/sample-ginza")
        self.assertEqual(
            opentable.booking_link("https://www.opentable.com/restaurant/profile/9001"),
            "https://www.opentable.com/restaurant/profile/9001",
        )
        self.assertEqual(
            opentable.booking_link("https://www.opentable.com.tw/r/sample-taipei"),
            "https://www.opentable.com.tw/r/sample-taipei",
        )
        self.assertEqual(opentable._region_and_lang("https://www.opentable.com/r/x", "en"), ("www.opentable.com", "NA", "en-US"))
        self.assertEqual(opentable._region_and_lang("https://www.opentable.com.tw/r/x", "tw"), ("www.opentable.com.tw", "AP", "zh-TW"))
        self.assertEqual(opentable._region_and_lang("https://www.opentable.jp/r/x", "ja"), ("www.opentable.jp", "AP", "ja-JP"))

    def test_reviews_detail_and_gallery_use_pure_http(self):
        payload = {
            "data": {
                "restaurant": {
                    "reviewSearchResults": {
                        "totalCount": 42,
                        "totalPages": 5,
                        "page": 1,
                        "reviews": [
                            {
                                "reviewId": "OT-53258-1",
                                "text": "Great sushi.",
                                "language": "en",
                                "translation": None,
                                "dinedDateTime": "2026-12-01T19:00:00",
                                "submittedDateTime": "2026-12-02T10:00:00",
                                "rating": {"overall": 5, "food": 5, "service": 5, "ambience": 4, "value": 4},
                                "user": {"nickname": "Alex", "numOfApprovedReviews": 3},
                                "photos": [
                                    {"photoBySize": {"large": {"url": "https://resizer.otstatic.com/v4/photos/1.jpg"}}}
                                ],
                            }
                        ],
                    }
                }
            }
        }
        calls = []

        def opener(req, timeout):
            calls.append(req)
            return json.dumps(payload).encode("utf-8")

        catalog = opentable.OpenTableCatalog(opener=opener)
        fake_session = create_autospec(opentable.browser_http.BrowserSession, instance=True)
        fake_session.fetch_text.return_value = (200, "<html></html>")
        with patch.object(opentable.browser_http, "get_session", return_value=fake_session):
            detail = catalog.detail("https://www.opentable.com/restaurant/profile/53258", locale="en")
            gal = catalog.gallery({"url": "https://www.opentable.com/restaurant/profile/53258"}, locale="en")
        self.assertEqual(detail["review_count"], 42)
        self.assertEqual(detail["reviews"][0]["author"], "Alex")
        self.assertEqual(detail["reviews"][0]["rating"], 5)
        self.assertEqual(calls[0].get_header("X-csrf-token"), "")
        self.assertEqual(calls[0].get_header("Accept-language"), "en-US")
        self.assertIn("www.opentable.com", calls[0].full_url)

        self.assertEqual(gal["count"], 1)
        self.assertEqual(gal["photos"][0], "https://resizer.otstatic.com/v4/photos/1.jpg")

    def test_listing_photo_uses_the_largest_declared_width(self):
        from tabetai.providers.adapters.opentable import _listing_photos
        options = [{"width": 120, "url": "https://example.org/tiny"},
                   {"width": "640", "url": "https://example.org/full"},
                   {"width": 1200, "url": None}]
        self.assertEqual(_listing_photos({"gallery": {"photos": [{"thumbnails": options}]}}),
                         ["https://example.org/full"])

    def test_photo_gallery_menu_and_food_pure_http(self):
        payload = {
            "data": {
                "restaurant": {
                    "photos": {
                        "galleryV3": {
                            "photos": [
                                {
                                    "pid": 9001,
                                    "url": "//resizer.otstatic.com/v3/photos/9001-1",
                                    "category": "menu",
                                    "source": "Diner",
                                    "width": 3072,
                                    "height": 4096,
                                    "timestamp": "2026-01-01T00:00:00Z",
                                    "title": None,
                                }
                            ]
                        }
                    }
                }
            }
        }
        calls = []

        def opener(req, timeout):
            calls.append(req)
            return json.dumps(payload).encode("utf-8")

        catalog = opentable.OpenTableCatalog(opener=opener)
        res = catalog.photo_gallery("https://www.opentable.com/restaurant/profile/10918", categories=["menu"], locale="en")
        self.assertEqual(len(res["photos"]), 1)
        self.assertEqual(res["photos"][0]["url"], "https://resizer.otstatic.com/v4/photos/9001-1?width=640&height=360")
        self.assertEqual(res["photos"][0]["category"], "menu")
        sent = json.loads(calls[0].data.decode("utf-8"))
        self.assertEqual(sent["operationName"], "photoGallery")
        self.assertEqual(sent["variables"]["categories"], ["menu"])

        gal = catalog.gallery({"url": "https://www.opentable.com/restaurant/profile/10918"}, categories=("menu",), locale="en")
        self.assertEqual(gal["count"], 1)
        self.assertEqual(gal["items"][0]["category"], "menu")

    def test_parse_profile_html_and_gallery_fallback(self):
        html = (
            '<script type="application/ld+json">'
            '{"@type":"Restaurant","name":"Sample Steak","servesCuisine":"Steakhouse",'
            '"priceRange":"$$$$","telephone":"212-555-0100",'
            '"aggregateRating":{"ratingValue":4.8,"reviewCount":500},'
            '"hasMenu":{"url":"https://example.com/menu","hasMenuSection":[{"name":"Dinner"}]},'
            '"image":["https://resizer.otstatic.com/v4/photos/100-1.jpg"]}'
            '</script>'
            '<img src="https://resizer.otstatic.com/v4/photos/101-1?width=640" />'
        )
        parsed = opentable.parse_profile_html(html)
        self.assertEqual(parsed["name"], "Sample Steak")
        self.assertEqual(parsed["rating"], 4.8)
        self.assertEqual(parsed["menu_url"], "https://example.com/menu")
        self.assertEqual(parsed["menus"], ["Dinner"])
        self.assertEqual(len(parsed["photos"]), 2)

        empty_reviews = {"data": {"restaurant": {"reviewSearchResults": {"totalCount": 0, "totalPages": 0, "page": 1, "reviews": []}}}}
        fake_session = create_autospec(opentable.browser_http.BrowserSession, instance=True)
        fake_session.fetch_text.return_value = (200, html)
        catalog = opentable.OpenTableCatalog(opener=lambda req, timeout: json.dumps(empty_reviews).encode("utf-8"))
        with patch.object(opentable.browser_http, "get_session", return_value=fake_session):
            gal = catalog.gallery({"url": "https://www.opentable.com/restaurant/profile/53258"}, locale="en")
        self.assertEqual(gal["count"], 2)
        self.assertEqual(gal["menu_url"], "https://example.com/menu")

    def test_restaurant_page_keeps_every_menu_item_and_variation(self):
        html = (ROOT / "tests" / "fixtures" / "opentable" / "profile.html").read_text(encoding="utf-8")
        parsed = opentable.parse_menus(html)
        self.assertEqual(parsed["menu_status"], "loaded")
        self.assertEqual(parsed["official_menu_url"], "https://example.com/sample-sushi/menu")
        self.assertEqual([book["title"] for book in parsed["menus"]], ["Dinner", "Lunch"])
        self.assertEqual(parsed["menus"][0]["sections"][0]["items"][0]["variations"][1]["price_jpy"], 15000)
        self.assertEqual(parsed["menus"][0]["sections"][0]["sections"][0]["items"][0]["name"], "Salmon")
        names = [item["name"] for item in parsed["menu"]]
        self.assertEqual(names, ["Omakase", "Omakase / Counter", "Tuna", "Salmon", "Lunch set"])
        self.assertIsNone(parsed["menu"][0]["price_jpy"])
        self.assertEqual(parsed["menu"][0]["price_min"], 12000)
        self.assertEqual(parsed["menu"][0]["price_qualifier_original"], "から")
        self.assertEqual(parsed["menu"][2]["price"], "800.00 JPY")
        self.assertEqual(parsed["menu"][3]["section"], "Sushi / Nigiri")
        self.assertEqual([item["name"] for item in parsed["lunch_menu"]], ["Lunch set"])

        fake_session = create_autospec(opentable.browser_http.BrowserSession, instance=True)
        fake_session.fetch_text.return_value = (200, html)
        catalog = opentable.OpenTableCatalog(opener=lambda req, timeout: json.dumps({
            "data": {"restaurant": {"reviewSearchResults": {"totalCount": 0, "totalPages": 0, "page": 1, "reviews": []}}}
        }).encode("utf-8"))
        with patch.object(opentable.browser_http, "get_session", return_value=fake_session):
            detail = catalog.detail("https://www.opentable.jp/restaurant/profile/53258", locale="ja")
            menus = catalog.menus({"url": "https://www.opentable.jp/restaurant/profile/53258"}, "ja")
        self.assertEqual(detail["name"], "Sample Sushi")
        self.assertEqual(len(detail["menu"]), 5)
        self.assertEqual(menus["menu"][1]["name"], "Omakase / Counter")

    def test_search_falls_back_to_autocomplete_when_listing_http_fails(self):
        fake_session = create_autospec(opentable.browser_http.BrowserSession, instance=True)
        fake_session.fetch_text.return_value = 200, json.dumps(AUTOCOMPLETE_PAYLOAD)
        with (
            patch.object(opentable, "_gql_http", side_effect=OSError("offline")),
            patch.object(opentable.browser_http, "get_session", return_value=fake_session),
        ):
            rows = opentable.create_catalog().search(SearchQuery(area="tokyo", keyword="銀座", limit=5))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["provider"], "opentable")
        self.assertEqual(rows[0]["id"], "53258")
        self.assertEqual(rows[0]["name"], "見本亭 銀座")
        self.assertEqual(rows[0]["area"], "銀座")
        sent_headers = fake_session.fetch_text.call_args.kwargs["headers"]
        self.assertEqual(sent_headers["x-csrf-token"], "")
        self.assertEqual(sent_headers["ot-page-group"], "seo-landing")
        self.assertEqual(sent_headers["ot-page-type"], "location-landing")
        self.assertEqual(sent_headers["x-query-timeout"], "1500")

    def test_search_prefers_pure_http_listing_with_rating_and_price(self):
        calls = []

        def opener(req, timeout):
            calls.append(req)
            return json.dumps(MULTI_SEARCH_PAYLOAD).encode("utf-8")

        with patch.object(opentable.browser_http, "get_session") as session:
            rows = opentable.OpenTableCatalog(opener=opener).search(SearchQuery(area="tokyo", keyword="銀座", limit=5))
        session.assert_not_called()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["id"], "53258")
        self.assertEqual(rows[0]["rating"], 4.6)
        self.assertEqual(rows[0]["reviews"], 12)
        self.assertEqual(rows[0]["price_text"], "$31–50")
        self.assertEqual(rows[0]["address"], "1 Sample St, Chuo, Tokyo")
        self.assertEqual(rows[0]["photo_urls"], ["https://resizer.otstatic.com/v4/photos/1?width=640&height=360"])
        self.assertTrue(rows[0]["private_room"])
        self.assertTrue(rows[0]["counter"])
        self.assertEqual(rows[0]["awards"], [{"name": "MICHELIN", "year": 2025}])
        self.assertEqual(calls[0].get_header("X-csrf-token"), "")
        self.assertIn("opname=MultiSearchResults", calls[0].full_url)
        sent = json.loads(calls[0].data.decode("utf-8"))
        self.assertEqual(sent["extensions"]["persistedQuery"]["sha256Hash"], opentable.HASH_MULTI_SEARCH_RESULTS)
        self.assertEqual(sent["variables"]["countryCode"], "JP")
        self.assertIs(sent["variables"]["withFacets"], False)

    def test_search_filters_by_rating_and_can_sort_by_rating(self):
        def opener(req, timeout):
            return json.dumps(MULTI_SEARCH_PAYLOAD).encode("utf-8")

        catalog = opentable.OpenTableCatalog(opener=opener)
        rated = catalog.search(SearchQuery(area="tokyo", keyword="寿司", min_rating=4.0, limit=5))
        self.assertEqual([row["id"] for row in rated], ["53258"])
        ranked = catalog.search(SearchQuery(area="tokyo", keyword="寿司", sort="rating", limit=5))
        self.assertEqual([row["rating"] for row in ranked], [4.6, 3.2])
        cheap = catalog.search(SearchQuery(area="tokyo", keyword="寿司", budget_max=40, limit=5))
        self.assertEqual([row["id"] for row in cheap], ["53258"])
        calls = []

        def counter_opener(req, timeout):
            calls.append(req)
            return json.dumps(MULTI_SEARCH_PAYLOAD).encode("utf-8")

        counter = opentable.OpenTableCatalog(opener=counter_opener).search(
            SearchQuery(area="tokyo", keyword="寿司", counter=True, limit=5))
        self.assertEqual([row["id"] for row in counter], ["53258"])
        self.assertEqual(json.loads(calls[0].data.decode("utf-8"))["variables"]["tableCategories"], ["counter"])
        rooms = catalog.search(SearchQuery(area="tokyo", keyword="寿司", private_room=True, limit=5))
        self.assertEqual([row["id"] for row in rooms], ["53258"])
        priced = catalog.search(SearchQuery(area="tokyo", keyword="寿司", sort="low_price", limit=5))
        self.assertEqual([row["id"] for row in priced], ["53258", "53259"])

    def test_an_unknown_area_is_an_error_and_not_tokyo(self):
        with patch.object(opentable.browser_http, "get_session") as session:
            for area in ("Nowhere", None):
                with self.assertRaisesRegex(ValueError, "no position"):
                    opentable.create_catalog().search(SearchQuery(area=area, keyword="sushi"))
        session.assert_not_called()

    def test_a_us_search_stays_near_the_city_and_links_the_us_site(self):
        def place(rid, lat, lng):
            return {"id": rid, "type": "Restaurant", "name": f"Sample {rid}", "latitude": lat, "longitude": lng}
        answer = {"data": {"autocomplete": {"autocompleteResults": [place("1001", 40.71, -74.0), place("1002", 34.05, -118.24)]}}}
        fake_session = create_autospec(opentable.browser_http.BrowserSession, instance=True)
        fake_session.fetch_text.return_value = 200, json.dumps(answer)
        with (
            patch.object(opentable, "_gql_http", side_effect=OSError("offline")),
            patch.object(opentable.browser_http, "get_session", return_value=fake_session),
            patch.object(opentable, "_area_center", return_value={"lat": 40.73, "lng": -73.98}),
        ):
            rows = opentable.create_catalog().search(SearchQuery(area="New York", keyword="sushi", market="US"))
        self.assertEqual([row["url"] for row in rows], ["https://www.opentable.com/restaurant/profile/1001"])
        self.assertIn("https://www.opentable.com/", fake_session.fetch_text.call_args.args[1])

    def test_a_city_abroad_is_placed_by_google(self):
        def locate(area, **asked):
            self.assertEqual((area, asked), ("Chicago", {"lang": "en", "country": "us"}))
            return [{"lat": 41.88, "lng": -87.63, "name": "Chicago"}]
        self.assertEqual(opentable._area_center("Chicago", "US", locate), {"lat": 41.88, "lng": -87.63})
        with self.assertRaisesRegex(ValueError, "no position"):
            opentable._area_center("Nowhere", "US", lambda *_, **__: [])

    def test_a_us_page_keeps_its_site_when_seats_are_asked(self):
        with patch.object(opentable.OpenTableCatalog, "day_times", return_value=([], None)):
            checked = opentable.booking_check(Namespace(url="https://www.opentable.com/restaurant/profile/4528", date="2027-01-19"))
        self.assertEqual(checked["booking_url"], "https://www.opentable.com/restaurant/profile/4528")
        self.assertEqual(checked["availability_status"], "connector_recommended")

    def test_refused_seats_leave_the_search_open(self):
        def ask(status):
            args = Namespace(url="https://www.opentable.com/restaurant/profile/4528", date="2027-01-19")
            with patch.object(opentable.OpenTableCatalog, "day_times", side_effect=opentable.status_error("", status, "no", None)):
                return opentable.booking_check(args)
        self.assertEqual(ask(403)["availability_status"], "connector_recommended")
        with self.assertRaises(OSError):
            ask(429)

    def test_booking_check_parses_availability_slots(self):
        fake_session = create_autospec(opentable.browser_http.BrowserSession, instance=True)
        fake_session.fetch_text.return_value = 200, json.dumps(AVAILABILITY_PAYLOAD)
        args = Namespace(url="https://www.opentable.jp/restaurant/profile?rid=53258", date="2027-01-19", time="18:00", people=2, locale="tw")
        with (
            patch.object(opentable, "_gql_http", side_effect=OSError("offline")),
            patch.object(opentable.browser_http, "get_session", return_value=fake_session),
        ):
            checked = opentable.booking_check(args)
        self.assertEqual(checked["status"], "ok")
        self.assertEqual(checked["availability_status"], "checked")
        self.assertEqual(len(checked["slots"]), 1)
        self.assertEqual(checked["slots"][0]["time"], "18:00")

    def test_availability_parses_time_offset_minutes_over_pure_http(self):
        payload = {
            "data": {
                "availability": [
                    {
                        "restaurantId": 10918,
                        "availabilityDays": [
                            {
                                "slots": [
                                    {"isAvailable": True, "timeOffsetMinutes": -60, "type": "Standard", "pointsValue": 100},
                                    {"isAvailable": True, "timeOffsetMinutes": 0, "type": "Standard", "pointsValue": 100},
                                    {"isAvailable": False, "timeOffsetMinutes": 30, "type": "Standard", "pointsValue": 100},
                                ]
                            }
                        ],
                    }
                ]
            }
        }
        calls = []

        def opener(req, timeout):
            calls.append(req)
            return json.dumps(payload).encode("utf-8")

        catalog = opentable.OpenTableCatalog(opener=opener)
        slots = catalog.availability_slots(
            "https://www.opentable.com/restaurant/profile/10918",
            "2027-01-15",
            people=2,
            locale="en",
            time="19:00",
        )
        self.assertEqual(slots, [{"time": "18:00", "type": "Standard", "points": 100}, {"time": "19:00", "type": "Standard", "points": 100}])
        self.assertIn("www.opentable.com.tw", calls[0].full_url)
        sent = json.loads(calls[0].data.decode("utf-8"))
        self.assertEqual(sent["variables"]["databaseRegion"], "NA")


class SelectedMenuCoverageTests(TestCase):
    def test_price_marker_and_non_scalar_yen(self):
        self.assertEqual(opentable._menu_price_text("1,200 JPY", "JPY"), "1,200 JPY")
        self.assertEqual(opentable._menu_price_text("Market price", "USD"), "Market price")
        self.assertEqual(opentable._menu_price_jpy("1200.00", "JPY"), 1200)
        for invalid in ("1200–1500", "1200.50", "NaN", "Infinity", "-1"):
            self.assertIsNone(opentable._menu_price_jpy(invalid, "JPY"))

    def test_selected_menu_uses_original_restaurant_owned_images_without_guest(self):
        chosen = {"url": "https://www.opentable.com/restaurant/profile/10918"}
        catalog = opentable.OpenTableCatalog()
        rows = [
            opentable._parse_gallery_photo({"pid": "1", "url": "//resizer.otstatic.com/v3/photos/1-2",
                                            "category": "menu", "source": "Restaurant"}),
            opentable._parse_gallery_photo({"pid": "2", "url": "//resizer.otstatic.com/v3/photos/2-3",
                                            "category": "menu", "source": "Diner"}),
            opentable._parse_gallery_photo({"pid": "3", "url": "//resizer.otstatic.com/v3/photos/3-4",
                                            "category": "food", "source": "Restaurant"}),
        ]
        with patch.object(catalog, "menus", return_value={"menu": [], "menu_status": "unavailable"}), \
             patch.object(catalog, "photo_gallery", return_value={"photos": rows, "total_count": 3}) as gallery:
            data = catalog.selected_menu(chosen, "en", {})
        self.assertEqual(data["menu_photos"], ["https://resizer.otstatic.com/v3/photos/1-2"])
        self.assertEqual(data["menu_scope"], "menu_photos")
        self.assertEqual(data["menu_status"], "partial")
        self.assertFalse(gallery.call_args.kwargs["include_google_photos"])
        self.assertEqual(gallery.call_args.kwargs["categories"], ["menu"])
