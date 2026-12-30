"""Closed places leave no gap in the list, and a favorite names the platform behind its rating."""
from argparse import Namespace
from pathlib import Path
import re
import sys
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.workspace.favorites import share_payload
from tabetai.domain.food_hours import with_seat
from tabetai.presentation.muse.favorites import render_favorites
from tabetai.providers.adapters import tabelog
from tests.test_mixed_search import Search, listed

FRIDAY = "2027-01-15"


class RefillTest(Search):
    def test_the_next_places_take_the_cards_of_closed_ones(self):
        def read(row, *_, **__):
            shut = int(row["id"]) - 13000000 < 3
            return {"online_booking": True, "hours": "金 11:00 - 14:00" if shut else "金 17:00 - 23:00"}

        rows = [listed(i, 3.9 - i * .01) for i in range(20)]
        with patch.object(tabelog.TabelogCatalog, "batch_availability_status", return_value={}):
            found = self.search(rows, main_read=read, limit=4, date=FRIDAY, time="19:00")
        self.assertEqual([row["name"] for row in found], [f"本店舗{i}" for i in range(3, 7)])
        self.assertTrue(all(row["open_then"]["status"] == "open" for row in found))

    def test_near_misses_fill_in_when_the_list_runs_out_and_say_so(self):
        def read(row, *_, **__):
            return {"online_booking": True, "hours": "金 11:00 - 14:00" if int(row["id"]) < 13000003 else "金 17:00 - 23:00"}

        rows = [listed(i, 3.9 - i * .01) for i in range(8)] + [listed(i, 3.47) for i in range(8, 14)]
        rows = rows[:6] + rows[8:]
        with patch.object(tabelog.TabelogCatalog, "batch_availability_status", return_value={}):
            found = self.search(rows, main_read=read, limit=5, date=FRIDAY, time="19:00")
        self.assertEqual([row["name"] for row in found][:3], ["本店舗3", "本店舗4", "本店舗5"])
        self.assertEqual(len(found), 5)
        self.assertTrue(self.summary["threshold_relaxed"])
        self.assertLess(self.summary["rating_threshold_used"], 3.5)


class SeatTest(TestCase):
    def test_a_table_on_sale_says_that_the_place_is_open(self):
        unknown = {"status": "unknown", "reason": "year_end_hours_unconfirmed"}
        row = {"available_times": ["19:00"]}
        self.assertEqual(with_seat(unknown, row, "19:00")["status"], "open")
        self.assertEqual(with_seat(unknown, row, "20:00"), unknown)
        self.assertEqual(with_seat({"status": "closed"}, row, "19:00"), {"status": "closed"})
        self.assertIsNone(with_seat(None, row, "19:00"))


class PreferenceWordsTest(Search):
    def test_kids_is_understood_and_an_unknown_word_is_reported(self):
        self.search([listed(1)], prefer="kids,rooftop")
        self.assertEqual(self.summary["query"]["preferences"], ["child_friendly"])
        self.assertEqual(self.summary["query"]["preferences_not_understood"], ["rooftop"])
        self.search([listed(1)], prefer="親子")
        self.assertNotIn("preferences_not_understood", self.summary["query"])


class FavoriteRatingTest(TestCase):
    def test_a_rating_and_a_price_from_abroad_are_shown(self):
        places = [
            {"name": "A", "provider": "tabelog", "rating": 3.59, "price_jpy": 5500},
            {"name": "B", "provider": "openrice", "market": "HK", "rating": 4.63, "price_text": "HK$201-400"},
            {"name": "C", "provider": "tripadvisor", "market": "TH", "rating": None, "source_rating": 4.9, "source_reviews": 5100},
            {"name": "D", "provider": "tabelog", "rating": None}]
        text = re.sub(r"<[^>]+>", "|", render_favorites(Namespace(lang="en"), places, {"openrice": "OpenRice", "tripadvisor": "Tripadvisor"}))
        for shown in ("|★ 3.59|", "|OpenRice ★ 4.63|", "|Tripadvisor ★ 4.9|", "|★ -|", "|¥5,500|", "HK$201"):
            self.assertIn(shown, text)
        self.assertEqual([x["rating"] for x in share_payload(places)], [3.59, 4.63, 4.9, None])
