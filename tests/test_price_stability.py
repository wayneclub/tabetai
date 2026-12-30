"""Isolated reference deletions and price concentration."""
from types import SimpleNamespace
from unittest import TestCase

from tools.price_stability import sensitivity, weights


class StabilityTests(TestCase):
    def test_concentrated_distribution(self):
        self.assertEqual(weights([])["smooth"], 0)
        self.assertEqual(weights([10]*20)["concentration"], 0)
        w = weights([10]*4 + [20])
        self.assertEqual(w["hard"], 1)
        self.assertAlmostEqual(w["smooth"], 4/17)
        self.assertAlmostEqual(w["simpson"], .64)
        self.assertEqual(weights([10, 20]*2)["hard"], 0)

    def test_donor_frozen_and_duplicates_removed_once(self):
        rows = {i: {"reputation": {"source": "local"}} for i in range(6)}
        amounts = [1, 1, 1, 1, 2, None]
        prices = {i: SimpleNamespace(estimate=v) for i, v in enumerate(amounts)}
        calls = []
        def order(scores):
            calls.append(scores)
            return sorted(scores, key=scores.get, reverse=True)[:5]
        def effect(row, price, refs, mode, fraction):
            return len(refs) if price.estimate else 0
        _, _, records = sensitivity(rows, prices, dict.fromkeys(rows, 0),
                                    amounts[:-1], order, effect)
        self.assertEqual(len(records), 5)
        self.assertEqual(records[0]["raw"]["total"], 4)
        self.assertEqual(records[0]["hard"]["total"], 20)
        self.assertEqual(records[0]["off"]["peak"], 0)
        self.assertIn({0: 5, 1: 0, 2: 0, 3: 0, 4: 0, 5: 0}, calls)

    def test_replacement_score_keeps_frozen_donor(self):
        rows = {i: {"reputation": {"source": "local"}} for i in range(6)}
        prices = {i: SimpleNamespace(estimate=v)
                  for i, v in enumerate([10, 10, 20, 20, 20, None])}
        replacements = {}
        _, tops, records = sensitivity(
            rows, prices, {i: (1 if i == 5 else 0) for i in rows}, [10, 10, 20, 20, 20],
            lambda scores: sorted(scores, key=scores.get, reverse=True)[:5],
            lambda row, price, refs, mode, fraction: 3 if price.estimate else 0,
            replacements)
        self.assertNotIn(5, tops["hard"])
        self.assertEqual(records[0]["hard"]["slots"], 1)
        keys, deltas = replacements["hard_drop_0"]
        self.assertIn(5, keys)
        self.assertEqual(deltas[0], 3)
        self.assertEqual(deltas[1], 0)
