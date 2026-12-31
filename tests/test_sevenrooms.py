"""Offline tests for the pure-HTTP SevenRooms client and read-only adapter."""

from __future__ import annotations

from argparse import Namespace
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

from tabetai.providers import registry
from tabetai.providers.adapters import sevenrooms as adapter
from tabetai.providers.clients import sevenrooms as client

FIXTURES = Path(__file__).parent / "fixtures" / "sevenrooms"


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _fake_opener(mapping: dict[str, bytes], calls: list[str] | None = None):
    def opener(request, timeout):
        url = request.full_url
        if calls is not None:
            calls.append(url)
        for part, payload in mapping.items():
            if part in url:
                return payload
        raise AssertionError(f"Unexpected URL: {url}")
    return opener


class SevenRoomsClientTest(TestCase):
    def test_url_key_parsing(self):
        self.assertEqual(client.url_key("samplebistro"), "samplebistro")
        self.assertEqual(
            client.url_key("https://www.sevenrooms.com/reservations/samplebistro"),
            "samplebistro",
        )
        self.assertEqual(
            client.url_key("https://www.sevenrooms.com/explore/samplebistro/reservations/create/search"),
            "samplebistro",
        )
        self.assertEqual(
            client.url_key("https://sevenrooms.com/reservations/sample-bistro_2?party_size=4"),
            "sample-bistro_2",
        )
        self.assertIsNone(client.url_key("https://evil.example/reservations/samplebistro"))
        self.assertIsNone(client.url_key("http://www.sevenrooms.com/reservations/samplebistro"))
        self.assertIsNone(client.url_key(""))

    def test_photo_url_and_place_id(self):
        self.assertEqual(
            client.photo_url("/.h/download/abc123"),
            "https://www.sevenrooms.com/.h/download/abc123",
        )
        self.assertEqual(
            client.photo_url("https://cdn.sevenrooms.com/img/a.jpg"),
            "https://cdn.sevenrooms.com/img/a.jpg",
        )
        self.assertIsNone(client.photo_url("https://evil.example/a.jpg"))
        self.assertEqual(
            client.place_id_from_gmaps_link(
                "https://www.google.com/maps/search/?api=1&query=Sample&query_place_id=ChIJ_SAMPLE"
            ),
            "ChIJ_SAMPLE",
        )

    def test_lang_code_and_time_normalization(self):
        self.assertEqual(client.lang_code("tw"), "zh_HK")
        self.assertEqual(client.lang_code("zh-CN"), "zh_CN")
        self.assertEqual(client.lang_code("ja"), "ja")
        self.assertEqual(client.lang_code("fr"), "fr")
        self.assertEqual(client.lang_code("nl"), "nl")
        self.assertEqual(client.lang_code("no"), "nb")
        self.assertEqual(client.lang_code("unknown"), "en")
        self.assertEqual(client.parse_time_24("5:00 PM"), "17:00")
        self.assertEqual(client.parse_time_24("12:30 PM"), "12:30")
        self.assertEqual(client.parse_time_24("12:00 AM"), "00:00")
        self.assertEqual(client.parse_time_24("2026-12-31 19:00:00"), "19:00")
        self.assertEqual(client.parse_time_24("19:30"), "19:30")

    def test_html_response_rejected_as_limit(self):
        opener = _fake_opener({"/dining/widget_info": b"<!doctype html><html>blocked</html>"})
        with patch("tabetai.providers.transport.web.limited") as mock_limited:
            with self.assertRaises(HTTPError) as ctx:
                client.widget_info("samplebistro", opener=opener)
        self.assertEqual(ctx.exception.code, 429)
        mock_limited.assert_called_once_with("sevenrooms")

    def test_http_error_propagates_status(self):
        def failing(request, timeout):
            raise HTTPError(request.full_url, 404, "Not Found", {}, None)

        with self.assertRaises(HTTPError) as ctx:
            client.widget_info("missing", opener=failing)
        self.assertEqual(ctx.exception.code, 404)


class SevenRoomsAdapterTest(TestCase):
    def _catalog(self, calls: list[str] | None = None) -> adapter.SevenRoomsCatalog:
        return adapter.SevenRoomsCatalog(
            opener=_fake_opener(
                {
                    "/dining/widget_info": _fixture("widget_info.json"),
                    "/dining/venue_info": _fixture("venue_info.json"),
                    "/availability/ng/widget/range": _fixture("availability.json"),
                    "/availability/dates": json.dumps({"status": 200, "data": {"valid_dates": ["2026-12-31", "2027-01-01"]}}).encode(),
                },
                calls=calls,
            )
        )

    def test_registry_resolves_sevenrooms_profile(self):
        self.assertEqual(registry.owner("https://www.sevenrooms.com/reservations/samplebistro"), "sevenrooms")
        provider = registry.resolve("sevenrooms")
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("card"))
        self.assertTrue(provider.supports("gallery"))
        self.assertTrue(provider.supports("vacancy"))
        self.assertTrue(provider.supports("booking-check"))
        self.assertFalse(provider.supports("search"))
        self.assertFalse(provider.supports("recommend"))

    def test_detail_and_gallery_extract_metadata_photos_and_upgrades(self):
        cat = self._catalog()
        info = cat.detail("https://www.sevenrooms.com/reservations/samplebistro", locale="tw")
        self.assertEqual(info["provider"], "sevenrooms")
        self.assertEqual(info["id"], "samplebistro")
        self.assertEqual(info["name"], "Sample Bistro")
        self.assertEqual(info["google_place_id"], "ChIJ_SAMPLE_PLACE_ID")
        self.assertEqual(info["market"], "US")
        self.assertEqual(info["currency"], "USD")
        self.assertEqual(info["timezone"], "America/New_York")
        self.assertEqual(info["venue_languages"], ["en", "fr"])
        self.assertEqual(info["requested_lang_code"], "zh_HK")
        self.assertEqual(info["geo"], {"lat": 40.7235, "lng": -74.0005})
        self.assertIn("Window seats cannot be guaranteed.", info["description"])
        self.assertEqual(len(info["dishes"]), 1)
        self.assertEqual(info["dishes"][0]["name"], "Sommelier Wine Pairing")
        self.assertEqual(info["dishes"][0]["currency"], "USD")
        self.assertEqual(info["menu_status"], "partial")
        self.assertEqual(info["menu"], [])
        self.assertEqual(info["menu_scope"], "booking_upgrades")
        self.assertEqual(info["photos"][0], "https://www.sevenrooms.com/.h/download/sample_header_raw")
        self.assertEqual(len(info["photos"]), len(set(info["photos"])))
        self.assertNotIn("https://www.sevenrooms.com/.h/download/sample_logo_token", info["photos"])

        gallery = cat.gallery({"url": info["url"]}, locale="tw")
        self.assertEqual(gallery["photo_count"], len(info["photos"]))

    def test_same_upgrade_name_different_categories_and_zero_cost(self):
        items=adapter._extract_upgrades({"categories":[{"id":"a","name":"A"},{"id":"b","name":"B"}],"inventory":[{"name":"Pairing","category_id":"a","price":0,"cost":99},{"name":"Pairing","category_id":"b","price":25}]},currency="USD")
        self.assertEqual([i["price"] for i in items],[0,25]);self.assertEqual([i["section"] for i in items],["A","B"])
        self.assertTrue(all(i["source"]=="booking_upgrade" for i in items))

    def test_audit_fixes_name_upgrades_and_hidden_price(self):
        widget = json.loads(_fixture("widget_info.json").decode("utf-8"))
        widget["data"]["base_venue"]["name"] = "Rules\t"
        venue = {
            "status": 200,
            "data": {
                "venue_info": {"id": "v1", "name": "Rules\t"},
                "widget_settings": {
                    "header_img_photo_dict": {
                        "raw": "raw_tok",
                        "mega": "mega_tok",
                        "large": "large_tok",
                        "medium": "med_tok",
                    }
                },
                "upgrades": {
                    "categories": [
                        {"id": "c2", "name": "Second", "sort_order": 2},
                        {"id": "c1", "name": "First", "sort_order": 1},
                    ],
                    "inventory": [
                        {"name": "Deleted Item", "deleted": "2026-01-01", "category_id": "c1", "sort_order": 1},
                        {"name": "Hidden Price Item", "price": 99.0, "is_price_hidden": True, "category_id": "c2", "sort_order": 1, "preview_image_url_key": "encoded_gs_file:abc"},
                        {"name": "Priced Item", "price": 50.0, "is_price_hidden": False, "category_id": "c1", "sort_order": 2},
                    ],
                },
            },
        }
        cat = adapter.SevenRoomsCatalog(
            opener=_fake_opener({
                "/dining/widget_info": json.dumps(widget).encode("utf-8"),
                "/dining/venue_info": json.dumps(venue).encode("utf-8"),
            })
        )
        info = cat.detail("rules", locale="tw")
        self.assertEqual(info["name"], "Rules")
        self.assertEqual([d["name"] for d in info["dishes"]], ["Priced Item", "Hidden Price Item"])
        self.assertEqual(info["dishes"][0]["category"], "First")
        self.assertEqual(info["dishes"][0]["currency"], "USD")
        self.assertNotIn("price", info["dishes"][1])
        self.assertNotIn("photo_url", info["dishes"][1])
        self.assertNotIn("https://www.sevenrooms.com/.h/download/mega_tok", info["photos"])
        self.assertNotIn("https://www.sevenrooms.com/.h/download/large_tok", info["photos"])

    def test_address_and_city_strip_duplicate_commas(self):
        widget = json.loads(_fixture("widget_info.json").decode("utf-8"))
        widget["data"]["base_venue"]["address"] = "80 Duke St"
        widget["data"]["base_venue"]["city"] = "London,"
        widget["data"]["base_venue"]["state"] = "England"
        widget["data"]["base_venue"]["city_state"] = "London,, England"
        widget["data"]["base_venue"]["postal_code"] = "W1K 6JG"
        cat = adapter.SevenRoomsCatalog(
            opener=_fake_opener({
                "/dining/widget_info": json.dumps(widget).encode("utf-8"),
                "/dining/venue_info": _fixture("venue_info.json"),
            })
        )
        info = cat.detail("berenjakmayfair", locale="tw")
        self.assertEqual(info["city"], "London")
        self.assertEqual(info["address"], "80 Duke St, London, England, W1K 6JG")

    def test_vacancy_filters_meal_and_passes_lang_code(self):
        calls: list[str] = []
        cat = self._catalog(calls=calls)
        vac = cat.vacancy("samplebistro", date="2026-12-31", people=2, time="19:00", meal="dinner", locale="tw")
        self.assertEqual(vac["lang_code"], "zh_HK")
        self.assertTrue(any("selected_lang_code=zh_HK" in url for url in calls))
        self.assertEqual(len(vac["shifts"]), 1)
        self.assertEqual(vac["shifts"][0]["category"], "DINNER")
        self.assertEqual(len(vac["slots"]), 2)
        self.assertEqual(len(vac["bookable_slots"]), 1)
        slot = vac["bookable_slots"][0]
        self.assertEqual(slot["time"], "19:00")
        self.assertTrue(slot["require_credit_card"])
        self.assertEqual(slot["cost"], 195.0)
        self.assertEqual(slot["min_spend"], 100.0)
        self.assertEqual(slot["cancellation_policy"], "Cancel 48h prior for a full refund.")
        self.assertEqual(slot["photo_url"], "https://www.sevenrooms.com/.h/download/sample_slot_photo")

    def test_booking_check_contract(self):
        args = Namespace(
            url="https://www.sevenrooms.com/reservations/samplebistro",
            id=None,
            date="2026-12-31",
            time="19:00",
            people=2,
            meal="dinner",
            lang="tw",
        )
        result = adapter.booking_check(args, catalog=self._catalog())
        self.assertEqual(result["provider"], "sevenrooms")
        self.assertEqual(result["id"], "samplebistro")
        self.assertTrue(result["slot_available"])
        self.assertEqual(result["times_status"], "shown")
        self.assertEqual(result["times_source"], "sevenrooms_widget_range")
        self.assertTrue(result["form"]["requires_card"])
        self.assertTrue(result["form"]["has_prepayment"])
        self.assertFalse(result["form"]["login_required"])
        self.assertEqual(result["form"]["currency"], "USD")
        self.assertEqual(result["form"]["default_gratuity"], 20)

        # Request-only slot at 20:30 must not be reported as bookable.
        req_args = Namespace(**{**vars(args), "time": "20:30"})
        req_result = adapter.booking_check(req_args, catalog=self._catalog())
        self.assertFalse(req_result["slot_available"])

    def test_valid_dates(self):
        cat = self._catalog()
        self.assertEqual(cat.valid_dates("samplebistro", party_size=2), ["2026-12-31", "2027-01-01"])

    def test_availability_range_validates_num_days(self):
        with self.assertRaises(ValueError):
            client.availability_range("samplebistro", start_date="2026-12-31", num_days=2)

    def test_day_shift_kept_on_meal_filter_and_request_only_flag(self):
        payload = {
            "status": 200,
            "data": {
                "availability": {
                    "2027-01-05": [
                        {
                            "name": "All Day",
                            "shift_category": "DAY",
                            "is_closed": False,
                            "times": [
                                {"time": "7:00 PM", "time_iso": "2027-01-05 19:00:00", "type": "request", "is_held": False},
                            ],
                        }
                    ]
                }
            },
        }
        cat = adapter.SevenRoomsCatalog(
            opener=_fake_opener({
                "/dining/widget_info": _fixture("widget_info.json"),
                "/dining/venue_info": _fixture("venue_info.json"),
                "/availability/ng/widget/range": json.dumps(payload).encode("utf-8"),
            })
        )
        vac = cat.vacancy("samplebistro", date="2027-01-05", people=2, time="19:00", meal="dinner", locale="tw")
        self.assertEqual(len(vac["shifts"]), 1)
        self.assertEqual(vac["shifts"][0]["category"], "DAY")
        self.assertEqual(len(vac["bookable_slots"]), 0)
        args = Namespace(url="https://www.sevenrooms.com/reservations/samplebistro", id=None, date="2027-01-05", time="19:00", people=2, meal="dinner", lang="tw")
        bc = adapter.booking_check(args, catalog=cat)
        self.assertFalse(bc["slot_available"])
        self.assertTrue(bc["request_only"])
        self.assertEqual(bc["request_slot_count"], 1)

    def test_vacancy_workflow_uses_availability_slots_without_search(self):
        from tabetai.application.search.availability import vacancy

        cat = self._catalog()
        args = Namespace(
            url="https://www.sevenrooms.com/reservations/samplebistro",
            id=None,
            name=None,
            area=None,
            destination=None,
            date="2026-12-31",
            time="19:00",
            people=2,
            locale="tw",
            days=1,
        )
        result = vacancy(args, catalog=cat)
        self.assertEqual(result["name"], "Sample Bistro")
        self.assertEqual(result["id"], "samplebistro")
        self.assertTrue(result["available"])
        self.assertEqual(result["availability_status"], "available")
        self.assertEqual(result["booking_url"], "https://www.sevenrooms.com/reservations/samplebistro")
        self.assertEqual(result["matches"][0]["available_times"], ["12:30", "19:00"])

    def test_availability_slots_batches_three_days_into_one_request(self):
        calls: list[str] = []
        payload = {
            "status": 200,
            "data": {
                "availability": {
                    "2027-01-05": [{"name": "Dinner", "shift_category": "DINNER", "is_closed": False, "times": [{"time": "7:00 PM", "time_iso": "2027-01-05 19:00:00", "type": "book"}]}],
                    "2027-01-06": [{"name": "Dinner", "shift_category": "DINNER", "is_closed": False, "times": [{"time": "8:00 PM", "time_iso": "2027-01-06 20:00:00", "type": "book"}]}],
                    "2027-01-07": [],
                }
            },
        }
        cat = adapter.SevenRoomsCatalog(
            opener=_fake_opener({"/availability/ng/widget/range": json.dumps(payload).encode("utf-8")}, calls=calls)
        )
        venue = {"url": "https://www.sevenrooms.com/reservations/samplebistro"}
        self.assertEqual(cat.availability_slots(venue, "2027-01-05", 2, "tw"), ["19:00"])
        self.assertEqual(cat.availability_slots(venue, "2027-01-06", 2, "tw"), ["20:00"])
        self.assertEqual(cat.availability_slots(venue, "2027-01-07", 2, "tw"), [])
        self.assertEqual(len(calls), 1)
        self.assertIn("num_days=3", calls[0])
