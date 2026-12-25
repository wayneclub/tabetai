"""The compare card says that a rating is missing instead of printing "★ - reviews"."""

from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tabetai.presentation.muse.compare import _write_compare


class CompareUnratedTest(TestCase):
    def test_a_missing_rating_is_said_and_no_reviews_are_not_counted(self):
        rows = [{"rank": 1, "name": "Rated", "rating": 3.6, "reviews": 80}, {"rank": 2, "name": "Unrated"}]
        with TemporaryDirectory() as tmp:
            path, _ = _write_compare({"restaurants": rows}, tmp, Namespace(lang="en"))
            rated, unrated = Path(path).read_text(encoding="utf-8").split(">Unrated<")
        self.assertIn("reviews", rated.split(">Rated<")[1])
        self.assertIn("Tabelog rating not found", unrated)
        self.assertNotIn("★ -", unrated)
        self.assertNotIn("reviews</span>", unrated)
