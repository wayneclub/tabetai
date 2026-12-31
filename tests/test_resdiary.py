"""Unit tests for the read-only ResDiary widget client and adapter."""

import json
import sys
from argparse import Namespace
from datetime import date, timedelta
from pathlib import Path
from unittest import TestCase
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.integration.official_check import official_check
from tabetai.providers.adapters import official_site, resdiary as adapter
from tabetai.providers.clients import resdiary as client

DAY = (date.today() + timedelta(days=14)).isoformat()

SAMPLE_PAYLOAD = {
    "TimeSlots": [
        {
            "TimeSlot": f"{DAY}T12:00:00",
            "IsLeaveTimeRequired": False,
            "LeaveTime": "14:00:00",
            "HasStandardAvailability": True,
            "AvailablePromotions": [],
            "StandardAvailabilityFeeAmount": 0.0,
        },
        {
            "TimeSlot": f"{DAY}T12:30:00",
            "IsLeaveTimeRequired": True,
            "LeaveTime": "14:30:00",
            "HasStandardAvailability": False,
            "AvailablePromotions": [],
            "StandardAvailabilityFeeAmount": 0.0,
        },
        {
            "TimeSlot": f"{DAY}T19:30:00",
            "IsLeaveTimeRequired": False,
            "LeaveTime": "21:30:00",
            "HasStandardAvailability": False,
            "AvailablePromotions": [{"Id": 1, "Name": "Tasting"}],
            "StandardAvailabilityFeeAmount": 10.0,
        },
    ]
}


class _FakeOpener:
    def __init__(self, payload):
        self.payload = payload
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        return json.dumps(self.payload).encode("utf-8")


class ResDiaryClientTest(TestCase):
    def test_microsite_and_url(self):
        self.assertEqual(client.microsite_name("DinnioRestaurant"), "DinnioRestaurant")
        self.assertEqual(
            client.microsite_name("https://booking.resdiary.com/widget/Standard/DinnioRestaurant/9605?"),
            "DinnioRestaurant",
        )
        self.assertEqual(client.microsite_name("https://www.resdiary.com/restaurant/DinnioRestaurant"), "DinnioRestaurant")
        self.assertIsNone(client.microsite_name("https://evil.example/widget/Standard/DinnioRestaurant/9605"))
        self.assertIsNone(client.microsite_name("https://user@booking.resdiary.com/widget/Standard/DinnioRestaurant/9605"))
        self.assertEqual(client.restaurant_url("DinnioRestaurant"), "https://booking.resdiary.com/widget/Standard/DinnioRestaurant")

    def test_availability_search_uses_expected_endpoint(self):
        opener = _FakeOpener(SAMPLE_PAYLOAD)
        data = client.availability_search("DinnioRestaurant", DAY, 2, opener=opener)
        self.assertIn("TimeSlots", data)
        req = opener.requests[0]
        self.assertEqual(
            req.full_url,
            f"https://booking.resdiary.com/api/Restaurant/DinnioRestaurant/AvailabilitySearch"
            f"?date={DAY}&covers=2&channelCode=ONLINE&areaId=0&availabilityType=Reservation",
        )
        self.assertEqual(req.get_method(), "GET")


class ResDiaryAdapterTest(TestCase):
    def test_booking_check_states_and_filters_unavailable(self):
        found = adapter.booking_check(
            Namespace(url="https://booking.resdiary.com/widget/Standard/DinnioRestaurant/9605",
                      date=DAY, time="12:00", people=2),
            get_payload=lambda m, d, p: SAMPLE_PAYLOAD,
        )
        self.assertEqual(found["state"], "exact_available")
        self.assertTrue(found["slot_available"])
        self.assertEqual([s["time"] for s in found["slots"]], ["12:00", "19:30"])
        self.assertEqual(found["slots"][1]["fee"], 10.0)
        self.assertTrue(found["slots"][1]["course_required"])

        nearby = adapter.booking_check(
            Namespace(url="DinnioRestaurant", date=DAY, time="12:30", people=2),
            get_payload=lambda m, d, p: SAMPLE_PAYLOAD,
        )
        self.assertEqual(nearby["state"], "nearby_available")
        self.assertFalse(nearby["slot_available"])

        full = adapter.booking_check(
            Namespace(url="DinnioRestaurant", date=DAY, time="12:00", people=2),
            get_payload=lambda m, d, p: {"TimeSlots": []},
        )
        self.assertEqual(full["state"], "unavailable")

    def test_official_check_end_to_end_with_resdiary_widget(self):
        place = {"name": "Dinnio Restaurant", "official_url": "https://dinnio.example/", "telephone": "+44 1992 000000"}
        html = '<iframe src="https://booking.resdiary.com/widget/Standard/DinnioRestaurant/9605?"></iframe>'
        args = Namespace(url=place["official_url"], date=DAY, time="19:30", people=2, locale="en")
        found = official_check(
            args,
            place=place,
            find=lambda url, venue: official_site.booking_links(url, venue, fetch=lambda _: html),
            readers={"resdiary": lambda link, p, a: adapter.check(link, p, a, get_payload=lambda m, d, pax: SAMPLE_PAYLOAD)},
        )
        self.assertEqual((found["system"], found["state"], found["slot_available"]), ("resdiary", "exact_available", True))
        self.assertEqual(found["match"]["by"], "official_site")

    def test_a_refused_program_still_gives_the_booking_page(self):
        def refused(*_):
            raise HTTPError("https://booking.resdiary.com/", 403, "Forbidden", {}, None)

        link = "https://booking.resdiary.com/widget/Standard/DinnioRestaurant/9605"
        args = Namespace(date=DAY, time="12:00", people=2)
        found = adapter.check({"url": link}, {"name": "Dinnio"}, args, get_payload=refused)
        self.assertEqual((found["state"], found["form_url"]),
                         ("seats_not_read", "https://booking.resdiary.com/widget/Standard/DinnioRestaurant"))
        with self.assertRaises(TimeoutError):  # no answer at all is still an error
            adapter.check({"url": link}, {"name": "Dinnio"}, args, get_payload=lambda *_: (_ for _ in ()).throw(TimeoutError()))
