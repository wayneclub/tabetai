"""Sparse, source-limited price reference replay."""
import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tools.price_hybrid import references, deviation, sample
from tools.price_bounds_trials import effect, normalize_price
from dataclasses import dataclass
from types import SimpleNamespace


class HybridTests(TestCase):
    def test_sparse_and_frozen(self):
        new = {1: (90, "a"), 2: (110, "b"), 3: (200, "google_maps")}
        for count in range(4):
            old = {i: (50, "a") for i in range(count)}
            result = references(old, new, "hybrid")
            self.assertEqual(len(result), 3 if count in (0, 3) else 4)
            self.assertEqual(result.count((50, "a")), count)
        self.assertEqual(references({1:(20, "a")}, new, "rebuild"), list(new.values()))

    def test_google_only_and_fractional_cap(self):
        donors = {1:(90,"google_maps"), 2:(200,"google_maps")}
        self.assertEqual(sum(w for _,_,w in references({}, donors, "cap")), 0)
        self.assertEqual(references({}, donors, "no_ref"), [])
        capped = references({0:(100,"b")}, donors, "cap")
        self.assertEqual([w for _,_,w in capped], [1,.5,.5])

    def test_unweighted_parity(self):
        for price in (None, "$80–100", "$200+", "≤$50"):
            p = normalize_price(dict(price_text=price), "US", provider="opentable")
            for rating in (None, 4):
                r = {"reputation":{"rating":rating}}
                refs = [70, 140, 170]
                self.assertAlmostEqual(deviation(r, p, [(v,"b",1) for v in refs]),
                                       effect(r, p, refs, "direction", 1))

    def test_tail_is_disjoint_and_deterministic(self):
        @dataclass
        class Plan:
            candidate_count: int = 5
        results = []
        for _ in range(2):
            slate = SimpleNamespace(pool=[{"url":i} for i in range(50)], plan=Plan())
            state = {}
            sample(slate, state)
            self.assertEqual(state["head"], list(range(10)))
            self.assertFalse(set(state["head"]) & set(state["draw"]))
            self.assertEqual(len(set(r["url"] for r in slate.pool)), 50)
            self.assertEqual(slate.plan.candidate_count, 15)
            results.append(state["draw"])
        self.assertEqual(*results)

    def test_effective_google_mass_and_non_google_prices(self):
        donors = {i:(100, "google_maps") for i in range(8)}
        donors[10] = (200, "other")
        for limit in (1, 2, 3, 5):
            refs = references({}, donors, f"limit{limit}")
            self.assertEqual(sum(w for _, src, w in refs if src == "google_maps"), limit)
            self.assertEqual(sum(w for _, src, w in refs if src == "other"), 1)
            self.assertEqual(references({}, {1:(100, "google_maps")}, f"limit{limit}"),
                             [(100, "google_maps", 1)])

    def test_missing_tail_has_no_paired_comparison(self):
        from unittest.mock import patch
        from tools import price_hybrid
        price = SimpleNamespace(provider="other", estimate=100, kind="exact")
        available = {k: ({"url": k, "reputation": {"rating": 4}}, {}, None, None)
                     for k in range(5)}
        state = dict(prices=dict.fromkeys(available, price), head=list(available),
                     draw=[99], meal="dinner", old=[])
        with (patch.object(price_hybrid, "normalize_price", return_value=price),
              patch.object(price_hybrid, "_assessment_price", return_value=100),
              patch.object(price_hybrid, "component", return_value=7)):
            report = price_hybrid.replay(
                state, available, SimpleNamespace(market="jp"), lambda x: x[0],
                lambda x: 50, lambda x: (0,), lambda args, items, *rest: items)
        self.assertIn("limit1", report["arms"])
        self.assertFalse({"first", "tail", "balanced"} & report["arms"].keys())
        self.assertNotIn("first", report["arms"]["limit1"]["comparisons"])
