"""Unit tests for the read-only DISH Reservation widget client and adapter."""

import json
import sys
from argparse import Namespace
from datetime import date, timedelta
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.integration.official_check import official_check
from tabetai.providers.adapters import dish as adapter, official_site
from tabetai.providers.clients import dish as client

DAY = (date.today() + timedelta(days=14)).isoformat()

SAMPLE_PAYLOAD = {
    "status": "OK",
    "hash": "abc123",
    "slots": [
        {"startDate": f"{DAY}T19:00:00.000+01:00", "endDate": f"{DAY}T20:00:00.000+01:00"},
        {"startDate": f"{DAY}T19:30:00.000+01:00", "endDate": f"{DAY}T20:30:00.000+01:00"},
        {"startDate": f"{DAY}T21:00:00.000+01:00", "endDate": f"{DAY}T22:00:00.000+01:00"},
    ],
}


class _FakeOpener:
    def __init__(self, payload):
        self.payload = payload
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        return json.dumps(self.payload).encode("utf-8")


class DishClientTest(TestCase):
    def test_establishment_id_and_url(self):
        self.assertEqual(client.establishment_id("298742"), "298742")
        self.assertEqual(client.establishment_id("https://reserve.dish.co/298742"), "298742")
        self.assertEqual(client.establishment_id("https://reservation.dish.co/shortlink/298742"), "298742")
        self.assertEqual(client.establishment_id("https://reservation.dish.co/widget/hydra-11112222-3333"), "hydra-11112222-3333")
        self.assertIsNone(client.establishment_id("https://evil.example/298742"))
        self.assertIsNone(client.establishment_id("https://user@reserve.dish.co/298742"))
        self.assertEqual(client.restaurant_url("298742"), "https://reservation.dish.co/shortlink/298742")
        self.assertEqual(client.restaurant_url("hydra-11112222-3333"), "https://reservation.dish.co/widget/hydra-11112222-3333")

    def test_get_slots_uses_expected_endpoint(self):
        opener = _FakeOpener(SAMPLE_PAYLOAD)
        data = client.get_slots("298742", DAY, 2, opener=opener)
        self.assertEqual(data["status"], "OK")
        req = opener.requests[0]
        self.assertEqual(
            req.full_url,
            f"https://reservation.dish.co/rest/v1/hydra/establishment/298742/slots?capacity=2&date={DAY}",
        )
        self.assertEqual(req.get_method(), "GET")

    def test_a_hydra_id_is_turned_into_the_number_that_the_seat_list_wants(self):
        asked = []

        def opener(req, timeout=None):
            asked.append(req.full_url)
            return b'<script>establishmentCode = "298742"</script>' if "/widget/" in req.full_url else json.dumps(SAMPLE_PAYLOAD).encode()

        client.get_slots("hydra-11112222-3333", DAY, 2, opener=opener)
        self.assertEqual(asked[0], "https://reservation.dish.co/widget/hydra-11112222-3333")
        self.assertIn("/establishment/298742/slots?", asked[1])
        with self.assertRaises(ValueError):
            client.get_slots("hydra-11112222-3333", DAY, 2, opener=lambda req, timeout=None: b"<html></html>")


class DishAdapterTest(TestCase):
    def test_booking_check_states(self):
        found = adapter.booking_check(
            Namespace(url="https://reserve.dish.co/298742", date=DAY, time="19:30", people=2),
            get_payload=lambda est_id, d, p: SAMPLE_PAYLOAD,
        )
        self.assertEqual(found["state"], "exact_available")
        self.assertTrue(found["slot_available"])
        self.assertEqual([s["time"] for s in found["slots"]], ["19:00", "19:30", "21:00"])

        nearby = adapter.booking_check(
            Namespace(url="298742", date=DAY, time="20:00", people=2),
            get_payload=lambda est_id, d, p: SAMPLE_PAYLOAD,
        )
        self.assertEqual(nearby["state"], "nearby_available")
        self.assertFalse(nearby["slot_available"])

        full = adapter.booking_check(
            Namespace(url="298742", date=DAY, time="20:00", people=2),
            get_payload=lambda est_id, d, p: {"status": "OK", "slots": []},
        )
        self.assertEqual(full["state"], "not_bookable_that_day")  # the list does not say whether it is full or closed

    def test_official_check_end_to_end_with_dish_link(self):
        place = {"name": "La Vendetta", "official_url": "https://lavendetta.example/", "telephone": "+34 960 00 00 00"}
        html = '<a href="https://reserve.dish.co/298742">Reserve</a>'
        args = Namespace(url=place["official_url"], date=DAY, time="19:00", people=2, locale="es")
        found = official_check(
            args,
            place=place,
            find=lambda url, venue: official_site.booking_links(url, venue, fetch=lambda _: html),
            readers={"dish": lambda link, p, a: adapter.check(link, p, a, get_payload=lambda eid, d, pax: SAMPLE_PAYLOAD)},
        )
        self.assertEqual((found["system"], found["state"], found["slot_available"]), ("dish", "exact_available", True))
        self.assertEqual(found["match"]["by"], "official_site")
        self.assertEqual(found["form_url"], "https://reservation.dish.co/shortlink/298742")
