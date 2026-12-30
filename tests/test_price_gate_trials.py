"""Whole-slate thresholds must be inclusive and independent."""
import unittest

from tools.price_gate_trials import grid, replay


class GateTests(unittest.TestCase):
    def setUp(self):
        arms = {k: dict(replaced=i, moved=bool(i), types={})
                for i, k in enumerate(("control", "direction", "off"))}
        self.row = dict(listing_trials=dict(known=10, distinct=3, arms=arms))

    def test_thresholds(self):
        for d, n, slots in [(3, 10, 1), (5, 10, 2), (2, 15, 2)]:
            self.assertEqual(replay(self.row, d, n, "both")["slots"], slots)
        self.assertEqual(replay(self.row, 5, 10, "bounds")["slots"], 0)
        self.assertEqual(replay(self.row, 3, 10, "numeric")["slots"], 0)

    def test_missing_pairs_are_excluded(self):
        rows = list(grid({1: self.row}))
        self.assertEqual(len(rows), 84)
        self.assertTrue(all(r["paired"] == r["menu_pairs"] == 0 for r in rows))

    def test_opposite_changes_are_separate(self):
        self.row["detail_trials"] = dict(control=dict(tiers=[[1]], menu=2),
                                         off=dict(tiers=[[0]], menu=1, leader=True))
        r = replay(self.row, 5, 10, "numeric")
        self.assertEqual((r["leaders"], r["better"], r["menu_loss"]), (1, 1, 1))
