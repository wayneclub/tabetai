"""Unit tests for the read-only Zenchef widget client and adapter."""

import json
import sys
from argparse import Namespace
from datetime import date, timedelta
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.integration.official_check import official_check
from tabetai.providers.adapters import official_site, zenchef as adapter
from tabetai.providers.clients import zenchef as client

DAY = (date.today() + timedelta(days=14)).isoformat()

SAMPLE_DAYS = [
    {
        "date": DAY,
        "shifts": [
            {
                "id": 1001,
                "name": "déjeuner",
                "closed": False,
                "marked_as_full": False,
                "shift_slots": [
                    {
                        "name": "12:00",
                        "slot_name": "12:00",
                        "closed": False,
                        "marked_as_full": False,
                        "possible_guests": [2, 3, 4],
                        "waitlist_possible_guests": [],
                        "capacity": {"min": 2, "max": 6},
                    },
                    {
                        "name": "12:30",
                        "slot_name": "12:30",
                        "closed": False,
                        "marked_as_full": True,
                        "possible_guests": [2, 3, 4],
                        "waitlist_possible_guests": [],
                        "capacity": {"min": 2, "max": 6},
                    },
                    {
                        "name": "13:00",
                        "slot_name": "13:00",
                        "closed": False,
                        "marked_as_full": False,
                        "possible_guests": [],
                        "waitlist_possible_guests": [2],
                        "capacity": {"min": 2, "max": 6},
                    },
                ],
            },
            {
                "id": 1002,
                "name": "Soir",
                "closed": False,
                "marked_as_full": False,
                "is_offer_required": True,
                "shift_slots": [
                    {
                        "name": "19:30",
                        "slot_name": "19:30",
                        "closed": False,
                        "marked_as_full": False,
                        "possible_guests": [2, 4],
                        "waitlist_possible_guests": [],
                        "capacity": {"min": 2, "max": 6},
                    },
                ],
            },
        ],
    }
]


class _FakeOpener:
    def __init__(self, payload):
        self.payload = payload
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        return json.dumps(self.payload).encode("utf-8")


class ZenchefClientTest(TestCase):
    def test_restaurant_id_and_url(self):
        self.assertEqual(client.restaurant_id("356608"), "356608")
        self.assertEqual(client.restaurant_id("https://bookings.zenchef.com/results?rid=356608&pid=1001"), "356608")
        self.assertEqual(client.restaurant_id("https://www.zenchef.com/widget?restaurantId=998877"), "998877")
        self.assertIsNone(client.restaurant_id("https://evil.example/results?rid=356608"))
        self.assertIsNone(client.restaurant_id("https://user@bookings.zenchef.com/results?rid=356608"))
        self.assertEqual(
            client.restaurant_url("356608", day=DAY, pax=2, lang="fr"),
            f"https://bookings.zenchef.com/results?rid=356608&day={DAY}&pax=2&lang=fr",
        )

    def test_get_availabilities_uses_expected_endpoint_and_headers(self):
        opener = _FakeOpener(SAMPLE_DAYS)
        rows = client.get_availabilities("356608", DAY, DAY, opener=opener)
        self.assertEqual(len(rows), 1)
        req = opener.requests[0]
        self.assertEqual(
            req.full_url,
            f"https://bookings-middleware.zenchef.com/getAvailabilities?restaurantId=356608&date_begin={DAY}&date_end={DAY}",
        )
        self.assertEqual(req.get_header("Origin"), "https://bookings.zenchef.com")


class ZenchefAdapterTest(TestCase):
    def test_booking_check_states_and_filters_full_slots(self):
        args = Namespace(url="https://bookings.zenchef.com/results?rid=356608", date=DAY, time="12:00", people=2, locale="fr")
        found = adapter.booking_check(args, get_days=lambda rid, d: SAMPLE_DAYS)
        self.assertEqual(found["state"], "exact_available")
        self.assertTrue(found["slot_available"])
        self.assertEqual([s["time"] for s in found["slots"]], ["12:00", "19:30"])
        self.assertTrue(found["course_required"])

        nearby = adapter.booking_check(
            Namespace(url="356608", date=DAY, time="12:30", people=2, locale="fr"),
            get_days=lambda rid, d: SAMPLE_DAYS,
        )
        self.assertEqual(nearby["state"], "nearby_available")
        self.assertFalse(nearby["slot_available"])

        unsupported = adapter.booking_check(
            Namespace(url="356608", date=DAY, time="19:30", people=10, locale="fr"),
            get_days=lambda rid, d: SAMPLE_DAYS,
        )
        self.assertEqual(unsupported["state"], "unsupported_party")
        self.assertEqual(unsupported["slots"], [])

    def test_closed_day_reports_not_bookable(self):
        closed_days = [{"date": DAY, "shifts": [{"id": 1, "closed": True, "shift_slots": []}]}]
        found = adapter.booking_check(
            Namespace(url="356608", date=DAY, time="19:30", people=2, locale="fr"),
            get_days=lambda rid, d: closed_days,
        )
        self.assertEqual(found["state"], "not_bookable_that_day")

    def test_full_shift_reports_unavailable_without_offering_slots(self):
        full_days = [{
            "date": DAY,
            "shifts": [{
                "id": 1,
                "closed": False,
                "marked_as_full": True,
                "shift_slots": [{
                    "name": "19:30",
                    "closed": False,
                    "marked_as_full": False,
                    "possible_guests": [2, 4],
                    "waitlist_possible_guests": [],
                }],
            }],
        }]
        found = adapter.booking_check(
            Namespace(url="356608", date=DAY, time="19:30", people=2, locale="fr"),
            get_days=lambda rid, d: full_days,
        )
        self.assertEqual(found["state"], "unavailable")
        self.assertEqual(found["slots"], [])

    def test_official_check_end_to_end_with_zenchef_widget(self):
        place = {"name": "Bistro Exemple", "official_url": "https://bistro-exemple.example/", "telephone": "+33 1 42 00 00 00"}
        html = '<div class="zc-widget-config" data-restaurant="356608" data-open="2000"></div>'
        args = Namespace(url=place["official_url"], date=DAY, time="19:30", people=2, locale="fr")
        found = official_check(
            args,
            place=place,
            find=lambda url, venue: official_site.booking_links(url, venue, fetch=lambda _: html),
            readers={"zenchef": lambda link, p, a: adapter.check(link, p, a, get_days=lambda rid, d: SAMPLE_DAYS)},
        )
        self.assertEqual((found["system"], found["state"], found["slot_available"]), ("zenchef", "exact_available", True))
        self.assertEqual(found["match"]["by"], "official_site")
        self.assertIn("rid=356608", found["form_url"])
