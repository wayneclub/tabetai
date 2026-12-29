"""Offline diagnostics for the isolated ranking experiment."""
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tools.p0_trials import trials, value_delta, volume


class P0TrialsTest(TestCase):
    def test_missing_and_explicit_zero_are_distinct(self):
        r = {"reputation": {"volume": .5}, "source_reviews": 0}
        self.assertEqual(volume(r, "zero"), 0)
        r["source_reviews"] = None
        self.assertEqual(volume(r, "zero"), .5)
        self.assertEqual(volume(r, "unknown25"), .25)
        r["source_reviews"] = 100
        self.assertEqual(volume(r, "unknown25"), .5)

    def test_tied_price_at_midpoint_and_unit_change(self):
        r = {"reputation": {"rating": 4}}
        prices = [1000] * 8
        for mode in ("mid", "smooth"):
            self.assertEqual(value_delta(r, 1000, prices, mode), -7)
            self.assertEqual(value_delta(r, None, prices, mode), 0)
        self.assertAlmostEqual(value_delta(r, 1001, prices, "smooth"), 7, delta=.02)
        self.assertEqual(value_delta(r, 1001, prices, "mid"), 0)

    def test_baseline_guard_and_no_source_mutation(self):
        rows = [dict(url=str(i), reviews=100, rating=4, reputation=dict(
                    source="demo", volume=.5, rating=4)) for i in range(5)]
        slate = SimpleNamespace(primary_name="demo", pool=rows, pool_all=rows, ctx={},
                                summary=dict(reviews_threshold_used=100, threshold_relaxed=False,
                                             rating_threshold_used=3.5))
        run = SimpleNamespace(args=SimpleNamespace(time=None, market="TH", genre=None))
        with patch("tools.p0_trials._score", side_effect=lambda r, *a, **kw: int(r["url"])), \
             patch("tools.p0_trials.candidates._raw_penalty", return_value=(0, None)), \
             patch("tools.p0_trials.candidates._avoid_penalty", return_value=0):
            self.assertEqual(trials(run, slate)[0]["excluded"], "baseline_mismatch")
            rows.reverse()
            report, groups = trials(run, slate)
        self.assertEqual(len(groups), 9)
        self.assertTrue(all(not a["changed"] for a in report["arms"].values()))
        self.assertIsNot(rows[0]["reputation"], groups["zero"][0]["reputation"])
