"""Relative quality and diversity are independent of registered seller names."""
import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.domain.discovery_rank import diversify, reputation


class DiscoveryRankTest(TestCase):
    def test_syndicated_scores_share_a_reference_pool_but_keep_the_catalog(self):
        rows = [dict(provider="google_maps", rating=4.6, reviews=100),
                dict(provider="inline", rating_source="google_maps", source_rating=4.6, source_reviews=100)]
        reputation(rows, "google_maps", {"google_maps": (4.2, 5.0), "inline": (1, 2)})
        first, copy = (r["reputation"] for r in rows)
        self.assertEqual(first["rated_sample"], 2)
        self.assertEqual(copy, {**first, "source": "inline"})
        self.assertEqual(copy["rating_source"], "google_maps")

    def test_different_scales_ties_and_small_samples(self):
        rows = [
            dict(provider=p, rating=offset+grade, reviews=100)
            for p,offset in [("one",0),("two",1)]
            for grade in [2,2,3,3,3,3,4,4]
        ]
        reputation(rows, "one")
        quality=[r["reputation"]["quality"] for r in rows]
        self.assertEqual(quality[:8],quality[8:])
        self.assertEqual(quality[0],quality[1])
        self.assertGreater(quality[7],quality[0])
        self.assertLess(quality[7],1)
        rare=[dict(provider="new",source_rating=5,source_reviews=1),{}]
        reputation(rare,"primary")
        self.assertEqual(rare[0]["reputation"]["quality"],.5)
        self.assertEqual(rare[1]["reputation"]["volume"],.5)

    def test_reviews_reduce_uncertainty_and_saturate(self):
        rows=[dict(rating=4,reviews=v) for v in (1,100,1000,5000)]+[dict(rating=3,reviews=100)]*4
        reputation(rows,"source")
        self.assertGreater(rows[1]["reputation"]["quality"],rows[0]["reputation"]["quality"])
        volume=[r["reputation"]["volume"] for r in rows]
        self.assertLess(volume[3]-volume[2],(volume[1]-volume[0])/2)

    def test_every_source_competes_without_turns_or_reserved_places(self):
        def ordered(values):
            rows=[dict(provider=name,score=score,tier=tier) for name,score,tier in values]
            reputation(rows,"primary")
            return [r["provider"] for r in diversify(rows,lambda r:r,lambda r:r["score"],lambda r:r["tier"],5)]
        values=[("a",99,0),("a",95,0),("b",70,0),("new",83,0),("c",71,0),("d",100,1)]
        self.assertEqual(ordered(values),["a","a","new","c","b","d"])
        self.assertEqual(ordered([("a",90,0)]*5+[("new",55,0)])[:5],["a"]*5)
        for name in ("tablecheck","hotpepper","ikyu","unknown"):
            self.assertIn(name,ordered([("a",75,0)]*5+[(name,74,0)])[:5])

    def test_similar_quality_prefers_another_cuisine(self):
        rows=[dict(area_genre="駅 / "+genre) for genre in ["焼肉","焼肉","鮨"]]
        reputation(rows,"a")
        result=diversify(rows,lambda r:r,lambda r:70,lambda r:0,3)
        self.assertIs(result[1],rows[2])

    def test_price_is_neutral_and_rating_still_counts(self):
        from argparse import Namespace
        from tabetai.domain.ranking import _score_parts

        cheap_unrated = dict(provider="unrated_src", unrated=True, budget_lunch="JPY 1,000", budget_lunch_low=1000)
        cheap_rated = dict(provider="rated_src", rating=4.0, reviews=100, budget_lunch="JPY 1,000", budget_lunch_low=1000)
        rows = [cheap_unrated, cheap_rated] + [dict(provider="rated_src", rating=3.8, reviews=100, budget_lunch_low=5000)] * 8
        reputation(rows, "rated_src")
        ctx = {"prices": [1000, 1000] + [5000] * 8, "price_median": 5000, "mean_rating": 3.8}
        args = Namespace(meal="lunch", time="12:00", budget=None, genre=None)
        unrated_parts = _score_parts(cheap_unrated, args, ctx=ctx)
        rated_parts = _score_parts(cheap_rated, args, ctx=ctx)
        self.assertAlmostEqual(unrated_parts["price_value"], 0.7 * 0.5 + 0.3 * 0.4, places=6)
        self.assertGreater(rated_parts["price_value"], unrated_parts["price_value"])
        budget_parts = _score_parts(cheap_unrated, Namespace(meal="lunch", time="12:00", budget=2000, genre=None), ctx=ctx)
        self.assertEqual(budget_parts["price_value"], unrated_parts["price_value"])

    def test_a_third_branch_of_a_chain_waits_behind_other_places(self):
        rows = [{"name": f"Sample Rice @ Branch{n}", "score": 60, "tier": 0, "provider": "a", "url": f"u{n}", "reputation": {"source": "a"}} for n in range(4)]
        rows += [{"name": name, "score": 50, "tier": 1, "provider": "b", "url": name, "reputation": {"source": "b"}} for name in ("Kinta", "Lookout")]
        got = [r["name"].split(" @")[0] for r in diversify(rows, lambda r: r, lambda r: r["score"], lambda r: r["tier"], 6)]
        self.assertEqual(got, ["Sample Rice", "Sample Rice", "Kinta", "Lookout", "Sample Rice", "Sample Rice"])

    def test_unrated_places_are_price_neutral(self):
        from argparse import Namespace
        from tabetai.domain.ranking import _score_parts

        prices = [1000, 2000, 5000, 9000]
        rows = [dict(provider="unrated_src", unrated=True, budget_lunch_low=p) for p in prices]
        reputation(rows, "rated_src")
        args = Namespace(meal="lunch", time="12:00", budget=None, genre=None)
        values = [_score_parts(r, args, ctx={"prices": prices, "price_median": 5000})["price_value"] for r in rows]
        self.assertEqual(len(set(values)), 1)
        self.assertAlmostEqual(values[-1], 0.7 * 0.5 + 0.3 * 0.4, places=6)
