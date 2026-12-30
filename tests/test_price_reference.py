"""Price reference policy invariants."""
import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tools.price_bounds_trials import effect, normalize_price
from tools.price_reference import compare


class ReferenceTests(TestCase):
    def replay(self, amounts):
        rows = {i: dict(reputation=dict(source="opentable", rating=4)) for i in range(len(amounts))}
        prices = {k: normalize_price(dict(price_text=s), "US", provider="opentable")
                  for k, s in enumerate(amounts)}
        refs = [p.estimate for p in prices.values() if p.estimate]
        return compare(rows, prices, dict.fromkeys(rows, 50), refs,
                       lambda s: sorted(s, key=s.get, reverse=True)[:5], effect, {})

    def test_new_band(self):
        _, _, events = self.replay(["$90–110"]*8+["$200+"])
        self.assertEqual(len(events), 48)
        for e in events:
            self.assertEqual(e["fixed"]["spill"], 0)
            self.assertGreater(e["dynamic"]["spill"], 0)
            self.assertGreater(e["exclude"]["spill"], 0)
            self.assertEqual(e["exclude_int"]["own"], 0)
            self.assertEqual(e["fixed_int"]["own"], 0)
            self.assertNotEqual(e["fixed"]["own"], 0)
            self.assertGreater(e["dynamic_int"]["bounds"], 0)

    def test_only_one_observation(self):
        _, _, events = self.replay(["$90–110"]+[None]*5)
        self.assertEqual(len(events), 6)
        self.assertEqual(events[0]["exclude"]["own"], 0)
        self.assertNotEqual(events[0]["fixed"]["own"], 0)

    def test_exclusion_removes_only_one_copy(self):
        initial, _, _ = self.replay(["$90–110"]*2+["$190–210"]*3)
        self.assertAlmostEqual(initial["dynamic"][0]*9/8, initial["exclude"][0])
