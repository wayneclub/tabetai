"""Unit tests for the read-only CoverManager widget client and adapter."""

import json
import sys
from argparse import Namespace
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.integration.official_check import official_check
from tabetai.providers.adapters import covermanager as adapter, official_site
from tabetai.providers.clients import covermanager as client

DAY = (date.today() + timedelta(days=14)).isoformat()
DAY_DMY = datetime.strptime(DAY, "%Y-%m-%d").strftime("%d-%m-%Y")

SAMPLE_PAYLOAD = {
    "first_hour_conf": False,
    "hour_box": (
        '<select id="hour-box-select" class="form-control">'
        '<option value="-1" disabled>Select</option>'
        '<option value="13:00">13:00</option>'
        '<option value="13:30">13:30</option>'
        '<option value="20:00">20:00</option>'
        '<option value="20:30" disabled>20:30</option>'
        '</select>'
    ),
}


class _FakeOpener:
    def __init__(self, payload):
        self.payload = payload
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        return json.dumps(self.payload).encode("utf-8")


class CoverManagerClientTest(TestCase):
    def test_slug_and_url(self):
        self.assertEqual(client.restaurant_slug("restaurante-brach-madrid"), "restaurante-brach-madrid")
        self.assertEqual(
            client.restaurant_slug("https://covermanager.com/reservation/module_restaurant/restaurante-brach-madrid/spanish"),
            "restaurante-brach-madrid",
        )
        self.assertEqual(
            client.restaurant_slug("https://www.covermanager.com/es/reserve/module_restaurant/casa-ejemplo"),
            "casa-ejemplo",
        )
        self.assertIsNone(client.restaurant_slug("https://evil.example/reservation/module_restaurant/casa-ejemplo"))
        self.assertIsNone(client.restaurant_slug("https://user@www.covermanager.com/reserve/casa-ejemplo"))
        self.assertEqual(
            client.restaurant_url("restaurante-brach-madrid", "es"),
            "https://www.covermanager.com/reservation/module_restaurant/restaurante-brach-madrid/spanish",
        )

    def test_update_hours_posts_dmy_form(self):
        opener = _FakeOpener(SAMPLE_PAYLOAD)
        data = client.update_hours("restaurante-brach-madrid", DAY, 2, locale="es", opener=opener)
        self.assertIn("hour_box", data)
        req = opener.requests[0]
        self.assertEqual(req.full_url, "https://www.covermanager.com/reservation/update_hours/0")
        self.assertEqual(req.get_method(), "POST")
        body = req.data.decode("utf-8")
        self.assertIn(f"dia={DAY_DMY}", body)
        self.assertIn("language=spanish", body)
        self.assertIn("restaurant=restaurante-brach-madrid", body)
        self.assertIn("people=2", body)


class CoverManagerAdapterTest(TestCase):
    def test_booking_check_parses_enabled_options_only(self):
        found = adapter.booking_check(
            Namespace(url="https://covermanager.com/reservation/module_restaurant/restaurante-brach-madrid/spanish",
                      date=DAY, time="20:00", people=2, locale="es"),
            get_hours=lambda slug, d, p: SAMPLE_PAYLOAD,
        )
        self.assertEqual(found["state"], "exact_available")
        self.assertTrue(found["slot_available"])
        self.assertEqual([s["time"] for s in found["slots"]], ["13:00", "13:30", "20:00"])

        nearby = adapter.booking_check(
            Namespace(url="restaurante-brach-madrid", date=DAY, time="20:30", people=2, locale="es"),
            get_hours=lambda slug, d, p: SAMPLE_PAYLOAD,
        )
        self.assertEqual(nearby["state"], "nearby_available")
        self.assertFalse(nearby["slot_available"])

        full = adapter.booking_check(
            Namespace(url="restaurante-brach-madrid", date=DAY, time="20:00", people=2, locale="es"),
            get_hours=lambda slug, d, p: {"hour_box": "<select></select>"},
        )
        self.assertEqual(full["state"], "unavailable")

    def _asked(self, people, hour_box=SAMPLE_PAYLOAD["hour_box"]):
        def opener(req, timeout=None):
            if req.get_method() == "GET":
                return b'<script>var min_people = "2"; var max_people = "10";</script>'
            self.assertIn("language=english", req.data.decode())  # the reasons are read in English
            return json.dumps({"hour_box": hour_box}).encode()

        return adapter.booking_check(Namespace(url="casa-ejemplo", date=DAY, time="20:00", people=people, locale="es"), opener=opener)

    def test_a_party_outside_the_limits_of_the_page_gets_no_times(self):
        self.assertEqual(self._asked(10)["state"], "exact_available")
        for people in (1, 11):
            found = self._asked(people)
            self.assertEqual((found["state"], found["slots"]), ("unsupported_party", []), people)

    def test_a_day_without_times_says_why(self):
        for said, state in (("<div>Fully booked</div>", "unavailable"), ("<div> Closed </div>", "not_bookable_that_day"),
                            ("<div>Unavailable bookings via web</div>", "not_bookable_that_day")):
            self.assertEqual(self._asked(2, said)["state"], state, said)

    def test_the_analytics_script_is_no_restaurant(self):
        html = '<script src="https://www.covermanager.com/reserve/gtmcrossdomain/x.js"></script>'
        links = official_site.booking_links("https://casa.example/", {"name": "Casa"}, fetch=lambda _: html)
        self.assertNotIn("gtmcrossdomain", str(links))

    def test_official_check_end_to_end_with_covermanager_link(self):
        place = {"name": "Brach Madrid", "official_url": "https://brachmadrid.example/", "telephone": "+34 91 000 00 00"}
        html = '<a href="https://covermanager.com/reservation/module_restaurant/restaurante-brach-madrid/spanish">Reservar</a>'
        args = Namespace(url=place["official_url"], date=DAY, time="13:30", people=2, locale="es")
        found = official_check(
            args,
            place=place,
            find=lambda url, venue: official_site.booking_links(url, venue, fetch=lambda _: html),
            readers={"covermanager": lambda link, p, a: adapter.check(link, p, a, get_hours=lambda s, d, pax: SAMPLE_PAYLOAD)},
        )
        self.assertEqual((found["system"], found["state"], found["slot_available"]), ("covermanager", "exact_available", True))
        self.assertEqual(found["match"]["by"], "official_site")
