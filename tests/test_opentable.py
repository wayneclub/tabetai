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

    def test_search_uses_autocomplete_persisted_query_and_filters_locations(self):
        fake_session = create_autospec(opentable.browser_http.BrowserSession, instance=True)
        fake_session.fetch_text.return_value = 200, json.dumps(AUTOCOMPLETE_PAYLOAD)
        with patch.object(opentable.browser_http, "get_session", return_value=fake_session):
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

    def test_an_unknown_area_is_an_error_and_not_tokyo(self):
        with patch.object(opentable.browser_http, "get_session") as session:
            for area in ("New York", "Nowhere", None):
                with self.assertRaisesRegex(ValueError, "no position"):
                    opentable.create_catalog().search(SearchQuery(area=area, keyword="sushi"))
        session.assert_not_called()

    def test_booking_check_parses_availability_slots(self):
        fake_session = create_autospec(opentable.browser_http.BrowserSession, instance=True)
        fake_session.fetch_text.return_value = 200, json.dumps(AVAILABILITY_PAYLOAD)
        args = Namespace(url="https://www.opentable.jp/restaurant/profile?rid=53258", date="2027-01-19", time="18:00", people=2, locale="tw")
        with patch.object(opentable.browser_http, "get_session", return_value=fake_session):
            checked = opentable.booking_check(args)
        self.assertEqual(checked["status"], "ok")
        self.assertEqual(checked["availability_status"], "checked")
        self.assertEqual(len(checked["slots"]), 1)
        self.assertEqual(checked["slots"][0]["time"], "18:00")
