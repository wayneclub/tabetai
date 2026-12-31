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
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.application.search.discovery import preview
from tabetai.ports.catalog import SearchQuery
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

    def test_a_place_that_sells_nothing_online_is_told_from_a_failure(self):
        def answer(dates):
            def fetch(url, locale="tw"):
                if "find_vacancy" in url:
                    raise HTTPError(url, 400, "error", None, None)
                return json.dumps({"reserve_status_by_restaurant_list": [{"rst_id": 1, "date_list": dates}]})
            with patch.object(tabelog, "fetch", side_effect=fetch):
                query = SearchQuery(vacancy_date="2027-01-15", people=2)
                return preview(tabelog.create_catalog(), {"id": "1", "name": "A"}, query, 1)[0]

        self.assertEqual([answer([])[key] for key in ("status", "reason")], ["unsupported", "no_online_booking"])
        failed = answer([{"date": 20270115, "status": 1}])
        self.assertEqual([failed[key] for key in ("status", "reason")], ["unknown", "provider_error"])

    def test_seat_only_is_an_explicit_opt_in(self):
        url, _ = self._run(seat_only=True)
        self.assertIn("seat_only=true", url)

    def test_batch_availability_status_parses_statuses(self):
        payload = json.dumps({
            "reserve_status_by_restaurant_list": [
                {"rst_id": 40056552, "date_list": [
                    {"date": "20261226", "status": 0},
                    {"date": "20261229", "status": 1},
                    {"date": "20270105", "status": 2},
                ]},
                {"rst_id": 40034544, "date_list": []},
            ]
        })
        seen = []
        with patch.object(tabelog, "fetch", side_effect=lambda url, locale="tw": (seen.append(url) or payload)):
            got = tabelog.batch_availability_status(["40056552", "40034544", "40056552"])
        self.assertEqual(len(seen), 1)
        self.assertIn("/contents/reserve_date_status_list?", seen[0])
        self.assertEqual(got["40056552"], {"20261226": 0, "20261229": 1, "20270105": 2})
        self.assertEqual(got["40034544"], {})

    def test_preview_skips_slot_probe_when_batch_status_unavailable(self):
        from tabetai.application.search.discovery import preview
        from tabetai.ports.catalog import SearchQuery

        probed = []

        class FakeCatalog:
            def availability_slots(self, venue, day, people, locale):
                probed.append(day)
                return ["18:00"]

        query = SearchQuery(area="Ginza", vacancy_date="2026-12-26", vacancy_time="18:00", people=2)
        venue = {
            "id": "40056552",
            "url": "https://tabelog.com/fukuoka/A4001/A400103/40056552/",
            "_day_statuses": {"20261226": 0, "20261227": 2},
        }
        days = preview(FakeCatalog(), venue, query, days=2, seed=False, probe=True)
        self.assertEqual(probed, ["2026-12-27"])
        self.assertEqual(days[0]["status"], "unknown")
        self.assertEqual(days[1]["times"], ["18:00"])
