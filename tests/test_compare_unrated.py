"""The compare card says that a rating is missing instead of printing "★ - reviews"."""

from argparse import Namespace
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest import TestCase

from tabetai.presentation.muse.compare import _cmp_reason, _verdict_text, _write_compare


class CompareUnratedTest(TestCase):
    def test_a_missing_rating_is_said_and_no_reviews_are_not_counted(self):
        rows = [{"rank": 1, "name": "Rated", "rating": 3.6, "reviews": 80}, {"rank": 2, "name": "Unrated"}]
        with TemporaryDirectory() as tmp:
            path, _ = _write_compare({"restaurants": rows}, tmp, Namespace(lang="en"))
            rated, unrated = Path(path).read_text(encoding="utf-8").split(">Unrated<")
        self.assertIn("3.60</span>", rated.split(">Rated<")[1])
        self.assertIn("Tabelog rating not found", unrated)
        self.assertNotIn('class="cmp-st"', unrated)

    def test_the_card_shows_each_score_and_marks_one_pick(self):
        rows = [{"rank": 1, "name": "First", "score": 47.0}, {"rank": 2, "name": "Second", "score": 71.0}]
        with TemporaryDirectory() as tmp:
            path, _ = _write_compare({"restaurants": rows}, tmp, Namespace(lang="en"))
            card = Path(path).read_text(encoding="utf-8").split("</style>")[-1]
        self.assertEqual(re.findall(r'aria-label="([^"]+)">', card.split("cmp-verdict")[1]), ["Match 47", "Match 71"])
        self.assertEqual(card.count('class="cmp-row pick"'), 1)

    def test_a_pick_below_the_first_says_why(self):
        first, pick = {"rank": 1, "name": "First", "online_booking": False}, {"rank": 2, "name": "Second", "online_booking": True}
        self.assertEqual(_verdict_text(Namespace(lang="en"), [first, pick], pick),
                         "I'd pick this one. Why: easy to book. First ranks higher but takes no online booking.")
        self.assertEqual(_verdict_text(Namespace(lang="zh-TW"), [first, pick], pick),
                         "這間我先想到。訂位不麻煩。First排名更前面，但不能網路訂位。")

    def test_an_unscored_pick_claims_no_gap_and_no_lead(self):
        top, pick = {"rank": 1, "name": "Scored", "score": 62}, {"rank": 2, "name": "Unscored"}
        for rows in ([top, pick], [pick]):
            self.assertEqual(_verdict_text(Namespace(lang="en"), rows, pick), "I'd pick this one.")

    def test_awards_are_named_in_the_readers_language(self):
        row = {"awards": ["全國冠軍"], "honours": [{"kind": "champion", "name": "national", "label": "全國冠軍"}]}
        self.assertEqual(_cmp_reason(Namespace(lang="en"), row), "National champion")

    def test_a_place_found_closed_is_marked_and_not_picked(self):
        from tabetai.domain.signals.offers import pick_for_me
        from tabetai.presentation.muse.compare import _cmp_tags
        args, shut = Namespace(lang="en"), {"rank": 1, "name": "First", "open_then": {"status": "closed"}}
        later = {"rank": 2, "name": "Second"}
        self.assertIs(pick_for_me([shut, later]), later)
        self.assertIs(pick_for_me([shut]), shut)
        self.assertEqual(_cmp_tags(args, shut)[0][:2], ("Not open at this time", True))
        self.assertIn("First ranks higher but is not open at this time.", _verdict_text(args, [shut, later], later))
