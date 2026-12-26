"""Sanitized unit tests for Toreta pure HTTP JSON adapter."""

import sys
from argparse import Namespace
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.providers.adapters import toreta

PLACE = {
    "name": "見本グリル 銀座",
    "telephone": "+81-3-0000-1234",
    "address": "東京都中央区銀座3-13-6 見本ビル B1F",
}


def month(free):
    """The site's month: one list per day from the 1st, and one more at the end. Only free times are listed."""
    return [[{"label": f"{t}入店", "start_time": int(t[:2]) * 3600 + int(t[3:]) * 60, "deposit_accepted": False}
             for t in free.get(day, [])] for day in range(1, 33)]


class ToretaTest(TestCase):
    def answer(self, days, **options):
        shop = {"key": "demo_key", "restaurant_name": "見本グリル 銀座", "restaurant_tel": "03-0000-1234",
                "restaurant_min_seats": "1", "restaurant_max_seats": "8"}
        args = Namespace(**{"date": "2027-01-19", "time": "19:00", "people": 2, **options})
        return toreta.check({"url": "https://yoyaku.toreta.in/sample-ginza/"}, PLACE, args, get_json=lambda url, cache=True: (
            {"restaurant": shop} if "contents.json" in url else {"result": {"days": days}}))

    def test_a_day_without_times_is_closed_or_full_so_it_is_not_called_full(self):
        found = self.answer(month({20: ["19:00"]}))
        self.assertEqual((found["state"], found["slots"]), ("not_bookable_that_day", []))

    def test_other_times_and_no_time_have_their_own_state(self):
        self.assertEqual(self.answer(month({19: ["18:00"]}))["state"], "nearby_available")
        self.assertEqual(self.answer(month({19: ["18:00"]}), time=None)["state"], "day_available")

    def test_a_month_of_another_shape_is_never_read_as_the_asked_day(self):
        for days in ([month({1: ["19:00"]})[0]], [], None):
            with self.assertRaises(ValueError):
                self.answer(days)

    def test_check_reads_contents_and_days_without_holding_a_table(self):
        called = []

        def fake_get_json(url, *, cache=True):
            called.append(url)
            if "contents.json" in url:
                return {
                    "restaurant": {
                        "key": "demo_key",
                        "restaurant_name": "見本グリル 銀座",
                        "restaurant_address": "東京都中央区銀座3-13-6 見本ビル B1F",
                        "restaurant_tel": "03-0000-1234",
                        "restaurant_min_seats": "1",
                        "restaurant_max_seats": "8",
                        "deposit_enabled": False,
                    }
                }
            if "days.json" in url:
                return {
                    "result": {
                        "days": month({19: ["18:30", "19:00"], 20: ["18:00"]})
                    }
                }
            raise AssertionError(f"Unexpected URL: {url}")

        args = Namespace(date="2027-01-19", time="19:00", people=2)
        res = toreta.check({"url": "https://yoyaku.toreta.in/sample-ginza/"}, PLACE, args, get_json=fake_get_json)
        self.assertEqual(res["state"], "exact_available")
        self.assertEqual([s["time"] for s in res["slots"]], ["18:30", "19:00"])
        self.assertEqual(res["match"]["by"], "phone")
        self.assertFalse(any("temporary_web_reservations" in u for u in called))

    def test_check_rejects_mismatched_branch(self):
        def fake_get_json(url, *, cache=True):
            return {
                "restaurant": {
                    "key": "other_key",
                    "restaurant_name": "別の店 新宿",
                    "restaurant_address": "東京都新宿区1-1-1",
                    "restaurant_tel": "03-9999-9999",
                }
            }

        args = Namespace(date="2027-01-19", time="19:00", people=2)
        res = toreta.check({"url": "https://yoyaku.toreta.in/other-shop/"}, PLACE, args, get_json=fake_get_json)
        self.assertIsNone(res)

    def test_check_reports_unsupported_party_without_asking_days(self):
        def fake_get_json(url, *, cache=True):
            self.assertIn("contents.json", url)
            return {
                "restaurant": {
                    "key": "demo_key",
                    "restaurant_name": "見本グリル 銀座",
                    "restaurant_address": "東京都中央区銀座3-13-6 見本ビル B1F",
                    "restaurant_tel": "03-0000-1234",
                    "restaurant_min_seats": "2",
                    "restaurant_max_seats": "4",
                }
            }

        args = Namespace(date="2027-01-19", time="19:00", people=8)
        res = toreta.check({"url": "https://yoyaku.toreta.in/sample-ginza/"}, PLACE, args, get_json=fake_get_json)
        self.assertEqual(res["state"], "unsupported_party")
