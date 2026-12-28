"""Market regressions from the direct CLI pilot. Synthetic observations only."""
from unittest import TestCase
from tabetai.providers.adapters.inline import _normalize_venue
from tabetai.domain.signals.policies import _house_rules


class MarketPilotTest(TestCase):
    def test_inline_weekday_list_is_card_text(self):
        row = _normalize_venue({"name":"Demo","weekdayDescriptions":["Monday: 10–12","Tuesday: closed"]})
        self.assertEqual(row["hours"], "Monday: 10–12\nTuesday: closed")
        self.assertEqual(_house_rules(row), [])

    def test_unknown_hours_are_not_invented(self):
        for hours in ([], [None, {}], {"unknown":True}):
            self.assertNotIn("hours", _normalize_venue({"name":"Demo","weekdayDescriptions":hours}))
