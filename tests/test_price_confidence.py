"""Price ratio and reliability trials with synthetic listing fields."""
import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tools.price_bounds_trials import effect, normalize_price
from tools.price_confidence import compare, factors, observed


class ConfidenceTests(TestCase):
    def test_reliability_is_inside_the_prior(self):
        self.assertEqual(factors([])["integrated"], 0)
        self.assertEqual(factors([5]*10)["integrated"], 0)
        self.assertAlmostEqual(factors([1, 2]*5)["integrated"], 7/9)
        self.assertAlmostEqual(factors([1]*4+[2])["integrated"], 9*.32/(4+5*.32))

    def test_observed_pairs_use_exact_ratios(self):
        gaps = observed([100, 100, 120, 150, 200, 201])
        self.assertEqual([n for n, _ in gaps.values()], [2, 2, 2])
        self.assertTrue(all(gap > 0 for _, gap in gaps.values()))

    def test_reprice_rebuilds_reference_distribution(self):
        rows = {i: dict(reputation=dict(source="opentable", rating=4)) for i in range(6)}
        prices = {i: normalize_price(dict(price_text="$90–110"), "US", provider="opentable") for i in rows}
        _, _, data = compare(rows, prices, dict.fromkeys(rows, 50), [100]*6,
                             lambda s: sorted(s, key=s.get, reverse=True)[:5], effect, {})
        self.assertEqual(len(data["events"]), 42)
        for mode in data["factors"]:
            drop, up, _, _, down = [e[mode] for e in data["events"][:5]]
            self.assertEqual(drop["spill"], 0)
            self.assertLess(up["own"], 0)
            self.assertEqual(up["own"], -down["own"])
            self.assertGreater(up["spill"], 0)
        self.assertEqual(prices[0].estimate, 100)
