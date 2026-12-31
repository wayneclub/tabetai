"""Review counterfactuals on anonymous listing snapshots."""
from collections import Counter, defaultdict
from copy import deepcopy
import json
from unittest import TestCase

from tabetai.domain.discovery_rank import diversify
from tools.integrity_trials import snapshot, replay
from tools.integrity_report import evaluate, single


class IntegrityTrials(TestCase):
    def test_round_trip_keeps_tiers_ties_branches_and_source_cost(self):
        rows = []
        for i in range(12):
            provider = "a" if i % 3 else "b"
            rows.append(dict(name="Hidden Venue " + str(i // 2), url="secret/" + str(i),
                             area_genre="X / " + ("sushi" if i % 2 else "pizza"),
                             tier=(int(i == 3), False), reputation=dict(
                                 source=provider, rating_source=provider, quality=.82, rating=4, reviews=100)))
        saved = deepcopy(rows)

        def score(r):
            return 41 * r["reputation"]["quality"]

        priority = lambda r: r["tier"]
        expected = diversify(rows, lambda r: r, score, priority, 5)
        raw = json.dumps(snapshot(rows, score, priority))
        self.assertNotIn("Hidden", raw)
        self.assertNotIn("secret", raw)
        slate = json.loads(raw)
        self.assertEqual(replay(slate), [rows.index(r) for r in expected[:5]])
        self.assertNotIn(3, replay(slate, "fixed", set(range(12)) - {3}))
        self.assertEqual(rows, saved)
        self.assertEqual(replay(slate), replay(slate, "shrink", []))

    def test_unknown_and_below_neutral_are_not_boosted(self):
        rows = [dict(name="", reputation=dict(source="a", rating_source="b", quality=q,
                                              rating=rating, reviews=8))
                for q, rating in ((.2, 2), (.9, None), (.9, 5))]
        result = snapshot(rows, lambda r: r["reputation"]["quality"], lambda r: 0)
        self.assertEqual([r["shrunk"] for r in result], [.2, .9, .8])
        self.assertFalse(any(r["observed"] for r in result))

    def test_replacement_and_mismatch_guard(self):
        rows = [dict(name=str(i), url=str(i), reputation=dict(source="a", rating_source="a",
                     quality=.7, rating=4, reviews=100), points=60-i/4) for i in range(7)]
        rows[0]["review_integrity"] = {"a": {"signals": ["burst", "repeated_text"]}}
        slate = snapshot(rows, lambda r: r["points"], lambda r: 0)
        totals, platforms = defaultdict(Counter), defaultdict(Counter)
        data = dict(candidates=slate, baseline=list(range(5)))
        self.assertEqual(evaluate(data, totals, platforms), "mixed")
        self.assertEqual(totals["observed", "fixed"]["displaced"], 1)
        self.assertEqual(evaluate(dict(data, baseline=[]), totals, platforms), "baseline_mismatch")

    def test_single_preserves_relaxed_floor(self):
        rows = [dict(rating=4, reviews=n, points=p, chain=0) for n,p in [(100,56),(10,70)]]
        self.assertEqual(single(rows, "fixed", {0}), [0,1])
