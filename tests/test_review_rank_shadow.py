"""A synthetic receipt exercises the gate; no real holdout result is asserted."""
from copy import deepcopy
from unittest import TestCase

from tabetai.domain.platforms import DEFAULT
from tabetai.domain.review_rank_shadow import POLICY, propose_shadow_order, receipt_digest
from test_review_comparison import DAY, MARKET, ROW, windows

BASELINE = "fixture_baseline_revision"
FEATURES = ["bayes_rating", "reviews_log", "availability", "genre_match"]
REQUEST = "0"*64


def study(feature="trend_90d"):
    return dict(policy=POLICY, feature=feature, independent_blind_holdout=True,
                outcome_type="adjudicated_pair_preferences", metric="paired_preference_gain",
                study_id="synthetic-gate-fixture", preregistered_policy=True, baseline_revision=BASELINE,
                benchmark_sha256="1"*64, scope_sha256="3"*64, completed_at="2026-12-18", reviewed_at="2026-12-19",
                wins=85, losses=10, ties=5, gain_lower_95=.20, source=DEFAULT, market=MARKET)


def item(ident, score, direction, tier=(0,0)):
    w = windows(earlier=108, later=20) if direction == "down" else windows(20,108) if direction == "up" else windows(60,60)
    for key in ("prior","recent"):
        w[key]["branch"] = DEFAULT+":"+ident
    return dict(row=dict(ROW, provider_id=ident), info={"review_comparison":{"windows":w}},
                eligible=True, eligibility_verified=True, tier=tier, score=score,
                baseline_revision=BASELINE, request_sha256=REQUEST, scope_sha256="3"*64, baseline_features=FEATURES.copy())


def aspect_item(ident, score, p, n, topic="noise"):
    base = item(ident, score, "neutral")
    base["native_opinion_evidence_verified"] = True
    base["info"]["review_topics"] = [dict(source=DEFAULT, basis="deduplicated_text_sample",
                                            sample_size=50, topics={topic:dict(positive=p,negative=n,mixed=0)})]
    return base


def compare(ordered, *, receipt=None, **kwargs):
    receipt = study() if receipt is None else receipt
    options = dict(as_of=DAY, feature=receipt.get("feature"), enabled=True,
                   receipt=receipt, approved_receipt_sha256=receipt_digest(receipt))
    options.update(kwargs)
    return propose_shadow_order(ordered, **options)


class RankShadow(TestCase):
    def test_gate_is_off_by_default_and_receipt_is_separately_pinned(self):
        slate = [item("a",90,"down"), item("b",89,"up")]
        for overrides in (dict(enabled=False), dict(approved_receipt_sha256=None),
                          dict(approved_receipt_sha256="f"*64), dict(as_of=None),
                          dict(feature="platform_difference"),
                          dict(feature="distribution_split")):
            self.assertEqual(compare(slate, **overrides)["offsets"], [0,0])
        self.assertEqual(propose_shadow_order(slate, as_of=DAY, feature="trend_90d")["offsets"], [0,0])
        self.assertEqual(propose_shadow_order(slate, as_of=DAY, feature="trend_90d", enabled=True)["offsets"], [0,0])
        baseline = study()
        altered = dict(baseline, gain_lower_95=.19)
        self.assertEqual(compare(slate, receipt=altered, approved_receipt_sha256=receipt_digest(baseline))["offsets"], [0,0])

    def test_study_must_prove_positive_independent_heldout_preference(self):
        slate = [item("a",90,"down"), item("b",89,"up")]
        edits = [
            dict(independent_blind_holdout=False), dict(preregistered_policy=False),
            dict(outcome_type="synthetic_controls"), dict(metric="detector_accuracy"),
            dict(wins=51, losses=49, ties=0, gain_lower_95=.001),
            dict(wins=25, losses=0, ties=0), dict(wins=True),
            dict(wins=33, losses=1, ties=66), dict(gain_lower_95=0),
            dict(gain_lower_95=.90), dict(study_id=""), dict(benchmark_sha256="unknown"),
            dict(reviewed_at="2027-01-01"), dict(completed_at="2026-12-20"),
            dict(policy="unreviewed_rule"), dict(scope_sha256="4"*64),
        ]
        for patch in edits:
            self.assertEqual(compare(slate, receipt=dict(study(), **patch))["offsets"], [0,0])

    def test_pair_offsets_absolute_never_stack_and_never_mutate_live_scores(self):
        slate = [item("a",90,"down"), item("b",89,"up"), item("c",88,"down"), item("d",87,"up")]
        before = deepcopy(slate)
        report = compare(slate)
        self.assertEqual(report["order"], [1,0,3,2])
        self.assertEqual(report["offsets"], [0,2,0,2])
        self.assertFalse(report["live"])
        self.assertEqual(report["mode"], "shadow_only")
        self.assertEqual(report["receipt_sha256"], receipt_digest(study()))
        self.assertEqual(len(report["swaps"]), 2)
        self.assertEqual(report["reason"], "validated_shadow_pairs")
        self.assertEqual(slate, before)
        # Even applying the same study to the same immutable input yields the
        # same absolute offsets, not another two points.
        self.assertEqual(compare(slate), report)

    def test_do_not_cross_tiers_or_large_gaps_or_unknown_eligibility(self):
        for slate in (
            [item("a",90,"down"),item("b",89,"up",tier=(1,0))],
            [item("a",90,"down"),item("b",88,"up")],
            [item("a",90,"down"),item("b",89,"neutral")],
            [item("a",90,"neutral"),item("b",89,"up")],
            [item("a",90,"down"),item("b",91,"up")],
            [item("a",90,"down"),dict(item("b",89,"up"),eligible=False)],
            [item("a",90,"down"),dict(item("b",89,"up"),eligibility_verified=False)],
            [item("a",90,"down"),dict(item("b",89,"up"),baseline_revision="old")],
            [item("a",90,"down"),dict(item("b",89,"up"),request_sha256="2"*64)],
            [item("a",90,"down"),dict(item("b",89,"up"),scope_sha256="4"*64)],
            [item("a",90,"down"),item("a",89,"up")],
            [item("a",90,"down"),dict(item("b",89,"up"),tier=())],
            [item("a",90,"down"),dict(item("b",89,"up"),info={})],
            [dict(item("a",90,"down"),baseline_features=FEATURES+["recent_reviews"]),
             dict(item("b",89,"up"),baseline_features=FEATURES+["recent_reviews"])],
        ):
            self.assertEqual(compare(slate)["offsets"], [0,0])

    def test_aspects_require_explicit_preference_and_allowed_native_opinions(self):
        slate = [aspect_item("a",90,0,40),aspect_item("b",89,40,0)]
        receipt = study("aspect:noise")
        self.assertEqual(compare(slate, receipt=receipt)["offsets"], [0,0])
        self.assertEqual(compare(slate, receipt=receipt, requested_topic="service")["offsets"], [0,0])
        self.assertEqual(compare(slate, receipt=receipt, requested_topic="noise")["offsets"], [0,2])
        for change in (
            lambda x: x.update(native_opinion_evidence_verified=False),
            lambda x: x["info"]["review_topics"][0].update(sample_size=29),
            lambda x: x["info"]["review_topics"][0]["topics"]["noise"].update(positive=25,negative=25),
            lambda x: x["info"]["review_topics"].append(x["info"]["review_topics"][0].copy()),
            lambda x: x["info"]["review_topics"][0].update(source="google"),
            lambda x: x["row"].update(rating_source="google"),
            lambda x: x["info"].update(market="US"),
            lambda x: x["info"].update(provider_id="another"),
            lambda x: x["info"]["review_topics"][0].update(basis="selected_excerpt"),
            lambda x: x.update(baseline_features=FEATURES+["review_topics"]),
        ):
            revised = deepcopy(slate)
            change(revised[1])
            self.assertEqual(compare(revised, receipt=receipt, requested_topic="noise")["offsets"], [0,0])
        # A consumer-safe trend policy may not turn one-star votes or
        # freshness/cleanliness claims into a penalty.
        for topic in ("freshness","cleanliness","taste","value"):
            self.assertEqual(compare(slate, receipt=study("aspect:"+topic), requested_topic=topic)["offsets"], [0,0])
