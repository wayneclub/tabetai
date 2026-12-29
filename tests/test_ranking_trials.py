"""Controlled comparisons on synthetic slates. No provider is contacted."""
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tabetai.domain.discovery_rank import diversify, reputation
from tools.ranking_trials import listing_trials, platform_trials


def venue(i, provider, points, reviews=100, cuisine="sushi", rating=4.5):
    return dict(url=str(i), provider=provider, points=points, area_genre="X / " + cuisine,
                rating=rating, reviews=reviews)


def identity(r):
    return r


def score(r):
    return r["points"]


def tier(r):
    return r.get("tier", 0)


class RankingTrials(TestCase):
    def test_zero_platform_cost_keeps_cuisine_penalty_and_tiers(self):
        rows = [venue(1, "a", 80), venue(2, "a", 79), venue(3, "a", 77, cuisine="pizza"),
                venue(4, "b", 74, cuisine="ramen"), dict(venue(5, "b", 99), tier=1)]
        reputation(rows, "a")
        def order(**options):
            return diversify(rows, identity, score, tier, 5, **options)
        self.assertEqual(order(), order(platform_step=6))
        self.assertIs(order()[1], rows[3])
        self.assertIs(order(platform_step=0)[1], rows[2])
        self.assertIs(order(platform_step=0)[-1], rows[-1])
        result = platform_trials(rows, identity, score, tier, 5, order())
        self.assertEqual(result[6]["moved"], 0)
        self.assertTrue(all(m["same_first"] for m in result.values()))

    def test_caps_only_restore_eligible_primary_rows_and_never_touch_the_live_pool(self):
        a = [venue(i, "a", 80-i) for i in range(5)]
        raw = a + [venue(6, "a", 99, 45), venue(7, "a", 100, 2, rating=1)]
        other = venue(8, "b", 70, 3)
        reputation(a + [other], "a")
        pool = diversify(a + [other], identity, score, tier, 5)
        slate = SimpleNamespace(pool=pool, pool_all=raw, primary_name="a", ctx={}, tier=tier,
                                plan=SimpleNamespace(meal="lunch"),
                                summary=dict(rating_threshold_used=3.5, reviews_threshold_used=100))
        run = SimpleNamespace(args=SimpleNamespace(genre=None, market="US"), others=SimpleNamespace(scales={}))
        before = deepcopy((raw, pool))
        with patch("tools.ranking_trials._score", side_effect=lambda row, *a, **k: score(row)), \
                patch("tools.ranking_trials.candidates._raw_penalty", return_value=(0,)), \
                patch("tools.ranking_trials.candidates._avoid_penalty", return_value=0):
            result = listing_trials(run, slate)
        self.assertEqual([x["added"] for x in result["reviews"].values()], [0, 0, 1, 1])
        self.assertEqual(result["reviews"][20]["new_top"], 1)
        self.assertEqual(result["secondary"][100]["size"], 5)
        self.assertEqual(result["secondary"][0]["size"], 6)
        self.assertEqual((raw, pool), before)

    def test_detail_union_reads_replacements_once_and_preserves_backups(self):
        from tabetai.application.recommendation.plan import RecommendationPlan
        from tools.ranking_trials import expand
        rows = [venue(i, "a", 80-i) for i in range(8)]
        plan = RecommendationPlan(shortlist=True, meal="lunch", budget=None, menu_required=False,
                                  page_limit=1, output_count=5, target_count=5, candidate_count=5)
        slate = SimpleNamespace(pool=rows, plan=plan)
        expand(slate, dict(baseline=rows[:5], step3=rows[:4]+[rows[7]], floor50=rows[1:5]+[rows[7]]))
        self.assertEqual([r["url"] for r in slate.pool], list("01234756"))
        self.assertEqual(slate.plan.candidate_count, 6)
        self.assertEqual(plan.candidate_count, 5)

    def test_failed_and_deduplicated_pages_are_not_scored_as_replacements(self):
        from tools.ranking_trials import assess
        rows = [venue(i, "a", 80-i) for i in range(7)]
        reputation(rows, "a")
        items = [(r, {"_enrich_failed": i == 5}, None, None, r["points"]) for i, r in enumerate(rows[:6])]
        groups = dict(baseline=rows[:5], step3=rows[:3]+rows[5:])
        result = assess(groups, items, lambda x: x[0], lambda x: x[4], lambda x: 0)
        trial = result["step3"]
        self.assertEqual((trial["n"], trial["missing"], trial["failed"]), (3, 1, 1))
        self.assertEqual((trial["entrants"], trial["readable"]), (2, 0))
        self.assertIsNone(trial["entrant_delta"])

    def test_detail_evidence_can_reverse_the_leader_without_mixing_trials(self):
        from tools.ranking_trials import assess
        rows = [venue(i, "a", 80-i) for i in range(6)]
        reputation(rows, "a")
        items = [(r, {}, None, 100, r["points"]) for r in rows]
        groups = dict(baseline=rows[:5], step3=rows[:5], floor50=rows[:4]+[rows[5]])
        trial = assess(groups, items, lambda x: x[0], lambda x: x[4], lambda x: x[0] is not rows[5])
        self.assertTrue(trial["step3"]["same_first"])
        self.assertTrue(trial["floor50"]["first_is_new"])
        self.assertFalse(trial["floor50"]["tiers_equal"])
        self.assertEqual(trial["floor50"]["entrant_delta"], -1)

    def test_recalibration_keeps_detail_adjustments_and_does_not_mutate_live_scores(self):
        from tools.ranking_trials import adjusted_points
        base = venue(1, "a", 60)
        alt = dict(base)
        base["reputation"] = {"quality": .5}
        alt["reputation"] = {"quality": .6}
        slate = SimpleNamespace(ctx={}, plan=SimpleNamespace(meal="lunch"))
        live = (base, {}, None, 100, 58)
        adjust = adjusted_points(slate, [alt], SimpleNamespace())
        with patch("tools.ranking_trials._score", side_effect=lambda r, *a: r["reputation"]["quality"] * 100):
            self.assertEqual(adjust(live), 68)
        self.assertEqual(base["reputation"]["quality"], .5)
