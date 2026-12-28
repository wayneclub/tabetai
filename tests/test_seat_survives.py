"""A seat that was read stays known when a later page cannot be read."""

import sys
from argparse import Namespace
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.integration.booking_compare import _choice
from tabetai.presentation.muse.sellers import render_sellers
from tabetai.providers.adapters import booking

ARGS = dict(url="https://tabelog.com/tokyo/A1301/A130101/13000001/", id=None, date="2027-01-19", time="19:00", people=2, locale="tw", plan_id=None)
SEAT = [{"time": "19:00", "form_url": "https://tabelog.com/booking/form/x"}]


def http(code):
    return HTTPError("https://tabelog.com/", code, "no", {}, None)


class TabelogTest(TestCase):
    def check(self, slots=SEAT, form=None, dates=()):
        with patch.object(booking, "vacancy_slots", return_value=slots), \
                patch.object(booking, "_get", side_effect=[form]) as asked, \
                patch.object(booking, "vacancy_dates", side_effect=dates if isinstance(dates, Exception) else [list(dates)]), \
                patch("tabetai.providers.adapters.tabelog.detail", return_value={}):
            return booking.booking_check(Namespace(**ARGS)), asked.call_count

    def test_the_form_page_may_fail_or_refuse(self):
        for error in (http(403), http(429), http(500), TimeoutError("slow")):
            found, asked = self.check(form=error)
            self.assertEqual((found["slot_available"], found["form_url"], found["read_failed"], asked),
                             (True, SEAT[0]["form_url"], ["form"], 1), error)
            self.assertNotIn("free_cancellation", found["form"])  # not read is not "none stated"

    def test_a_guest_can_book_whatever_the_form_asks(self):
        page = '<a href="/tw/booking/form_mail_auth_entries/new?plan_id=SEAT_ONLY">x</a>'
        found, _ = self.check(form=(200, None, page))
        self.assertEqual((found["form"]["login_required"], found["form"]["guest_booking_supported"]), (True, True))

    def test_near_dates_may_fail_but_a_refusal_stops(self):
        for error in (http(500), TimeoutError("slow")):
            found, _ = self.check(slots=[], dates=error)
            self.assertEqual((found["slot_available"], found["read_failed"]), (False, ["nearby_dates"]))
        with self.assertRaises(HTTPError):
            self.check(slots=[], dates=http(403))


class ChoiceTest(TestCase):
    def choice(self, form):
        result = {"seats": {"state": "exact_available", "checked_at": "2027-01-01T00:00:00Z"}, "form_url": "https://example.com/", "read_failed": ["form"]}
        return _choice("tabelog", result, {"form": form}, Namespace(time="19:00", people=2))

    def test_login_is_required_only_without_a_guest_way(self):
        for form, wanted in (({"login_required": True, "guest_booking_supported": True}, False), ({"login_required": True}, True),
                             ({"login_required": False}, False), ({}, None)):
            self.assertIs(self.choice(form)["login_required"], wanted, form)

    def test_an_unknown_login_is_not_shown(self):
        found = {"venue": {"name": "見本亭"}, "date": "2027-01-19", "time": "19:00", "people": 2, "choices": [self.choice({})]}
        page = render_sellers(Namespace(lang="en"), found, {})
        self.assertNotIn("Login required", page)
        self.assertNotIn("without login", page)
