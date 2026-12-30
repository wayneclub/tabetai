"""One-sided prices, missing spend and censoring, without any network."""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tools import price_bounds_trials as pilot


class BoundsTests(TestCase):
    def effect(self, label, mode, refs=(100,)*8, provider="opentable"):
        p = pilot.normalize_price(dict(price_text=label, price_range=label), "US", provider=provider)
        return pilot.effect({"reputation": {"rating": 4.2}}, p, refs, mode, .25)

    def test_bound_cannot_claim_the_opposite(self):
        for label, wrong in (("≤$200", -1), ("$50+", 1)):
            self.assertGreater(wrong * self.effect(label, "endpoint"), 0)
            self.assertEqual(self.effect(label, "direction"), 0)
            self.assertEqual(self.effect(label, "half"), 0)
        for label, sign in (("≤$50", 1), ("$200+", -1)):
            self.assertGreater(sign * self.effect(label, "half"), 0)
            self.assertEqual(self.effect(label, "direction"), self.effect(label, "half")*2)
        self.assertEqual(self.effect("≤$50", "lower"), 0)
        self.assertEqual(self.effect("$200+", "upper"), 0)

    def test_unknown_is_separate_from_band_and_missing_reference(self):
        self.assertEqual(self.effect(None, "missing1"), -1)
        self.assertEqual(self.effect(None, "missing2"), -2)
        self.assertEqual(self.effect("$$", "missing2", provider="yelp"), 0)
        self.assertEqual(self.effect("≤$50", "missing2"), 0)
        self.assertEqual(self.effect("$150–250", "coverage"), self.effect("$150–250", "control")/4)
        for mode in pilot.MODES:
            for value in ("≤$50", "$200+", None):
                self.assertEqual(self.effect(value, mode, ()), 0)

    def test_hide_one_observation_on_fixed_reference(self):
        rows = [dict(url=str(i), provider="opentable", price_text=p,
                     reputation=dict(source="opentable", rating=4))
                for i, p in enumerate(["$180–220", "$80–120", "$80–120", "$80–120", "$80–120", None])]
        slate = SimpleNamespace(pool=rows, primary_name="opentable", plan=SimpleNamespace(meal="lunch"),
                                ctx={}, summary={"threshold_relaxed": False})
        run = SimpleNamespace(args=SimpleNamespace(market="US", genre=None))
        with patch.object(pilot, "_score", side_effect=lambda r, *a, **k: 60-.1*int(r["url"])), \
             patch.object(pilot.candidates, "_raw_penalty", return_value=(0, None)), \
             patch.object(pilot.candidates, "_avoid_penalty", return_value=0), patch.object(pilot, "expand"):
            result = pilot.trial(run, slate, {})
        self.assertEqual(len(result["masks"]), 5)
        expensive = result["masks"][0]
        self.assertGreater(expensive["benefit"], 0)
        self.assertEqual(expensive["results"][0][0], 1)
        self.assertEqual(result["arms"]["off"]["left"], {"missing": 1})
        self.assertEqual(result["arms"]["control"]["replaced"], 0)

    def test_censoring_does_not_use_the_hidden_end(self):
        row = {"reputation": {"rating": 4}}
        p = pilot.normalize_price(dict(price_text="$50–150"), "US", provider="opentable")
        errors = pilot.censor_range(row, p, [100]*6)
        for kind in ("upper", "lower"):
            self.assertEqual(errors[kind]["control"], 0)
            self.assertEqual(errors[kind]["half"], 0)
            self.assertEqual(errors[kind]["direction"], 0)
            self.assertNotEqual(errors[kind]["endpoint"], 0)
        self.assertEqual((p.low, p.high), (50, 150))
