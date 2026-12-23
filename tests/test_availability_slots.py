"""Tabelog vacancy slots must not undercount course-only restaurants.

The official find_vacancy API with seat_only=true returns no slots for a
restaurant that only takes course reservations, which made discovery report
such places as having no availability. The default now asks for every
bookable time; seat_only stays available as an explicit opt-in.
"""
import json
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.providers.adapters import tabelog


class AvailabilitySlotsTest(TestCase):
    def _run(self, **kwargs):
        captured = {}
        payload = json.dumps({"selection": {
            "0": {"time": "18:30"}, "1": {"time": "19:00"}, "2": {"time": "19:00"}}})

        def fake_fetch(url, locale="tw"):
            captured["url"] = url
            return payload

        with patch.object(tabelog, "fetch", side_effect=fake_fetch):
            slots = tabelog.availability_slots("13225385", "2026-12-23", 2, "tw", **kwargs)
        return captured["url"], slots

    def test_default_does_not_restrict_to_seat_only(self):
        url, slots = self._run()
        self.assertNotIn("seat_only", url)
        self.assertEqual(slots, ["18:30", "19:00"])

    def test_seat_only_is_an_explicit_opt_in(self):
        url, _ = self._run(seat_only=True)
        self.assertIn("seat_only=true", url)
