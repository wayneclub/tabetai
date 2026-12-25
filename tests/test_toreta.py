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


class ToretaTest(TestCase):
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
                        "restaurant_min_seats": 1,
                        "restaurant_max_seats": 8,
                        "deposit_enabled": False,
                    }
                }
            if "days.json" in url:
                return {
                    "result": {
                        "days": [
                            [
                                {"label": "18:30入店", "start_time": 66600, "deposit_accepted": False},
                                {"label": "19:00入店", "start_time": 68400, "deposit_accepted": False},
                            ]
                        ]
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
                    "restaurant_min_seats": 2,
                    "restaurant_max_seats": 4,
                }
            }

        args = Namespace(date="2027-01-19", time="19:00", people=8)
        res = toreta.check({"url": "https://yoyaku.toreta.in/sample-ginza/"}, PLACE, args, get_json=fake_get_json)
        self.assertEqual(res["state"], "unsupported_party")
