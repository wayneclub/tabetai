"""Synthetic controls exercise statistical gates; source fixtures exercise abstention."""
from copy import deepcopy
from datetime import date, timedelta
import json
from pathlib import Path
import random
from unittest import TestCase

from tabetai.domain.platforms import DEFAULT, MAP_SOURCE
from tabetai.domain.review_comparison import review_signals, shadow_tiebreak

DAY = date(2026, 12, 20)
MARKET = "JP"
ROW = dict(provider=DEFAULT, market=MARKET, provider_id="target")
ANCHOR = DEFAULT + ":target"
COHORT = dict(market=MARKET, city="fixture_city", category="fixture_food", chain="independent", period="2026-12")


def paired(branch, u, v):
    # The same percentile maps to different raw stars on each source.
    return dict(branch=branch, cohort=COHORT.copy(), verified_branch=True, ratings=[
        dict(source=DEFAULT, origin="original_a", method="native_a", maximum=5,
             rating=round(2.5+u, 5), n=300, step=.00001, as_of=str(DAY)),
        dict(source=MAP_SOURCE, origin="original_b", method="native_b", maximum=5,
             rating=round(3.9+v, 5), n=300, step=.00001, as_of=str(DAY))])


def platforms(u=.95, v=.05, size=200):
    peers = [paired(f"peer-{k}", k/size, k/size) for k in range(size)]
    return dict(cohort=COHORT.copy(), candidate=paired(ANCHOR, u, v), peers=peers,
                independent_origins_verified=True, representative_matched_sample=True)


def observations(start, high, n=120):
    end = start+timedelta(days=89)
    return dict(source=DEFAULT, origin="native", method="all_published_ratings",
                branch=ANCHOR, market=MARKET, verified_branch=True, date_basis="published",
                start=str(start), end=str(end), complete=True, population_n=n, maximum=5,
                votes=[dict(review_id=f"{start}/{k}", published_at=str(start+timedelta(days=k%90)),
                            rating=4 if k < high else 2) for k in range(n)])


def windows(earlier=20, later=108, n=120):
    return dict(comparable=True, known_seasonal_or_method_break=False,
                prior=observations(DAY-timedelta(days=180), earlier, n),
                recent=observations(DAY-timedelta(days=90), later, n))


def run(spec, kind, row=ROW, day=DAY):
    return next(d for d in review_signals(row, {"review_comparison":spec}, as_of=day) if d["kind"] == kind)


class Calibration(TestCase):
    def compare(self, p, **kwargs):
        return run({"platforms":p}, "platform_difference", **kwargs)

    def test_published_percentiles_not_raw_stars(self):
        null = self.compare(platforms(.5,.5))
        self.assertEqual(null["status"], "neutral")  # Raw gap 1.4 stars.
        self.assertEqual(null["conservative_gap"], 0)
        p = platforms()
        self.assertLess(abs(p["candidate"]["ratings"][0]["rating"]-p["candidate"]["ratings"][1]["rating"]), 1)
        observed = self.compare(p)
        self.assertEqual(observed["label"], "platform_difference")
        self.assertEqual((observed["matched_n"], observed["calibration_n"]), (200, 100))
        self.assertLessEqual(observed["tail_p_upper"], .05)
        self.assertGreater(observed["conservative_gap"], .20)
        random.Random(9).shuffle(p["peers"])
        p["candidate"]["ratings"].reverse()
        self.assertEqual(self.compare(p), observed)

    def test_ordinary_disagreement_in_noisy_peer_population_is_not_an_outlier(self):
        p = platforms(.75, .25)
        rng = random.Random(7)
        for i, r in enumerate(p["peers"]):
            p["peers"][i] = paired(r["branch"], rng.random(), rng.random())
        obs = self.compare(p)
        self.assertEqual(obs["status"], "neutral")
        self.assertGreater(obs["tail_p_upper"], .05)

    def test_evidence_counts_and_origin(self):
        for n in (None, 0, True, 29):
            p = platforms()
            p["candidate"]["ratings"][0]["n"] = n
            self.assertEqual(self.compare(p)["status"], "insufficient")
        self.assertEqual(self.compare(platforms(size=199))["status"], "insufficient")
        p = platforms()
        p["candidate"]["ratings"][1]["origin"] = "original_a"
        self.assertEqual(self.compare(p)["status"], "insufficient")
        for flag in ("independent_origins_verified","representative_matched_sample"):
            self.assertEqual(self.compare(dict(platforms(), **{flag:False}))["status"], "insufficient")

    def test_rounded_ratings_do_not_resolve_an_uncertain_difference(self):
        p = platforms()
        for obs in [p["candidate"], *p["peers"]]:
            for r in obs["ratings"]:
                r.update(step=1, rating=round(r["rating"]))
        self.assertEqual(self.compare(p)["status"], "neutral")
        del p["peers"][9]["ratings"][1]["step"]
        self.assertEqual(self.compare(p)["status"], "insufficient")

    def test_matched_same_branch_method_and_stratum(self):
        edits = [
            lambda p: p["peers"][0].update(branch=ANCHOR),
            lambda p: p["peers"][0].update(branch=p["peers"][1]["branch"]),
            lambda p: p["peers"][0].update(verified_branch=False),
            lambda p: p["candidate"].update(branch="another"),
            lambda p: p["peers"][0]["ratings"][0].update(as_of="2026-11-12"),
            lambda p: p["peers"][0]["ratings"][1].update(method="changed"),
            lambda p: p["candidate"]["ratings"][0].update(as_of="2026-12-30"),
            lambda p: p["candidate"]["ratings"][0].update(maximum=10),
            lambda p: p["candidate"]["ratings"][1].update(source=DEFAULT),
        ]
        for key in COHORT:
            edits.append(lambda p,k=key: p["peers"][0]["cohort"].update({k:"other"}))
        for change in edits:
            p = platforms()
            change(p)
            self.assertEqual(self.compare(p)["status"], "insufficient")

    def test_known_false_controls_and_missing_dates(self):
        for u in (.00,.04,.20,.76,.99):
            self.assertNotEqual(self.compare(platforms(u,u))["status"], "observed")
        for day in (None, "recent", "2027-01-01"):
            self.assertEqual(self.compare(platforms(), day=day)["status"], "insufficient")
        self.assertEqual(self.compare(platforms(), row=dict(ROW, market="TW"))["status"], "insufficient")


class Trends(TestCase):
    def compare(self, spec):
        return run({"windows":spec}, "trend_90d")

    def test_direction_and_scale(self):
        up, down = self.compare(windows()), self.compare(windows(108,20))
        self.assertEqual((up["label"], down["label"]), ("recent_higher", "recent_lower"))
        self.assertLess(down["interval"][1], 0)
        self.assertGreater(up["interval"][0], 0)
        self.assertEqual(up["n"], [120,120])
        self.assertAlmostEqual(up["effect"], -down["effect"])
        self.assertEqual(up["recent_start"], str(DAY-timedelta(days=90)))
        self.assertFalse(up["causal"])

    def test_season_sampling_and_date_bounds(self):
        edits = [
            lambda w: w.update(known_seasonal_or_method_break=True),
            lambda w: w.pop("known_seasonal_or_method_break"),
            lambda w: w.update(comparable=False),
            lambda w: w["prior"].update(start=w["recent"]["start"]),
            lambda w: w["prior"].update(end=w["recent"]["start"]),
            lambda w: w["recent"].update(end=str(DAY)),
            lambda w: w["recent"].update(complete=False),
            lambda w: w["recent"].update(method="selected"),
            lambda w: w["recent"].update(date_basis="visited"),
            lambda w: w["recent"].update(market="TW"),
            lambda w: w["recent"].update(maximum=10),
            lambda w: w["recent"].update(branch="another"),
            lambda w: w["recent"].update(origin="another"),
            lambda w: w["recent"].update(source=MAP_SOURCE),
            lambda w: w["recent"].update(verified_branch=False),
            lambda w: w["recent"].update(population_n=130),
            lambda w: w["recent"]["votes"][0].update(published_at_relative=True),
            lambda w: w["recent"]["votes"][0].update(published_at="2026-10"),
            lambda w: w["recent"]["votes"][0].update(published_at=str(DAY)),
            lambda w: w["recent"]["votes"][0].update(rating=True),
            lambda w: w["recent"]["votes"][0].update(review_id=w["recent"]["votes"][1]["review_id"]),
            lambda w: w["recent"]["votes"][0].update(review_id=w["prior"]["votes"][0]["review_id"]),
        ]
        for edit in edits:
            w = windows()
            edit(w)
            self.assertEqual(self.compare(w)["status"], "insufficient")

    def test_effect_and_uncertainty_must_agree(self):
        self.assertEqual(self.compare(windows(3,27,29))["status"], "insufficient")
        self.assertEqual(self.compare(windows(12,18,30))["status"], "neutral")  # CI crosses zero.
        self.assertEqual(self.compare(windows(50,51))["status"], "neutral")  # Too small.
        self.assertEqual(self.compare(windows(30,30))["status"], "neutral")


class ShapeAndIsolation(TestCase):
    def test_normalized_native_bins(self):
        for bins, label in (([60,0,0,0,60],"distribution_split"),
                            ([0,0,0,0,120],"distribution_concentrated"), ([0,0,120,0,0],None)):
            row = dict(ROW, reviews=120, review_counts_by_rating=bins)
            obs = review_signals(row, {})[0]
            self.assertEqual(obs["label"], label)
            self.assertEqual((obs["low_share"],obs["high_share"]), (bins[0]/120, bins[-1]/120))
            self.assertEqual(obs["sources"], [DEFAULT])
        obs = review_signals(dict(ROW, reviews=119, review_counts_by_rating=[0,0,0,0,120]), {})[0]
        self.assertEqual(obs["status"], "insufficient")
        obs = review_signals(ROW, {"reviews_recent":[dict(rating=5)]*120})[0]
        self.assertEqual(obs["basis"], "sample")
        self.assertIsNone(obs["label"])

    def test_real_adapter_fixture_does_not_seed_invented_comparisons(self):
        from tabetai.providers.adapters.catchtable import _detail_row
        path = Path(__file__).parent/'fixtures/catchtable/detail.json'
        detail = _detail_row(json.loads(path.read_text()))
        row = dict(provider="catchtable", provider_id="sample_ramen", market="KR")
        self.assertEqual(detail["rating"], 4.6)
        result = review_signals(row, detail, as_of=DAY)
        self.assertFalse(any(x["status"] == "observed" for x in result))
        self.assertEqual({x["kind"] for x in result}, {"platform_difference","trend_90d","review_frequency"})

    def test_anchor_conflicts_and_outputs_contain_no_identifiers(self):
        spec = {"platforms":platforms(),"windows":windows()}
        info = dict(review_comparison=spec, id="other")
        obs = review_signals(dict(ROW,id="target"), info, as_of=DAY)
        self.assertFalse(any(x["label"] for x in obs))
        info = dict(review_comparison=spec)
        original = deepcopy(info)
        output = json.dumps(review_signals(ROW, info, as_of=DAY))
        for ident in (ANCHOR, "peer-21", 'review_id', 'votes"'):
            self.assertNotIn(ident, output)
        self.assertEqual(info, original)

    def test_no_live_rank_effect_and_replay_gate(self):
        validated = dict(independent_blind_holdout=True, study_id="independent-test",
                         metric="paired_preference_gain", gain_lower_95=.01)
        self.assertEqual(shadow_tiebreak(5), 0)
        self.assertEqual(shadow_tiebreak(5, validation=validated), 0)
        self.assertEqual(shadow_tiebreak(-5, enabled=True), 0)
        self.assertEqual(shadow_tiebreak(-5, enabled=True, validation=validated), -2)
        self.assertEqual(shadow_tiebreak(8, enabled=True, validation=validated), 2)
        self.assertEqual(shadow_tiebreak(2, enabled=True, validation=dict(validated, gain_lower_95=0)), 0)
