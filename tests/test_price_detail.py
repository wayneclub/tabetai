"""Price evidence must be distinct from display-only menu examples."""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.domain.ranking import _assessment_price, _score_parts
from tools.price_detail import policies
from tools.market_price import normalize_price


class DetailPrices(TestCase):
    def test_dish_does_not_rank_as_a_meal(self):
        ctx = dict(prices=[1200, 2400, 3600])
        args = SimpleNamespace(genre=None, budget=None, meal="lunch", time=None)
        for amount in (300, 14300):
            course = dict(source="menu_fallback", price_jpy=amount)
            price = _assessment_price({}, "lunch", course, amount)
            self.assertIsNone(price)
            self.assertEqual(_score_parts({}, args, price, ctx), _score_parts({}, args, None, ctx))
            self.assertNotEqual(_score_parts({}, args, amount, ctx)["price_value"],
                                _score_parts({}, args, price, ctx)["price_value"])
            self.assertEqual(course["price_jpy"], amount)
            self.assertEqual(_assessment_price(dict(budget_lunch_low=2400), "lunch", course, amount), 2400)
            self.assertEqual(_assessment_price({}, "lunch", {"source": "course"}, amount), amount)

    def test_own_old_value_removed_once(self):
        def spend(label):
            return normalize_price(dict(price_text=label), "US", provider="opentable")
        old = {1: spend("$80–120"), 2: spend("$80–120"), 3: spend("$50+")}
        current = {**old, 1: spend("$180–220"), 3: spend("$60–80")}
        self.assertEqual(policies(old, current, 1),
                         dict(fixed=[100, 100], exclude=[100], rebuild=[200, 100, 70]))
        self.assertEqual(policies(old, current, 3)["exclude"], [100, 100])
        self.assertEqual(policies({1: old[1]}, {1: current[1]}, 1)["exclude"], [])
        self.assertEqual(policies({3: old[3]}, {3: current[3]}, 3)["fixed"], [])

    def test_assessment_keeps_the_card_amount_but_not_its_price_bonus(self):
        from tabetai.application.recommendation.enrichment import _Enrichment
        args = SimpleNamespace(genre=None, budget=None, meal="lunch", time=None, market="JP")
        run = SimpleNamespace(args=args, candidates=SimpleNamespace(ayce_mode=None,
                              ctx=dict(prices=[1200, 2400, 3600])), prefs=[], meal="lunch",
                              plan=SimpleNamespace(visit=(None, None, None)))
        results = [_Enrichment._assess(run, {}, {"lunch_menu": [
            {"name": "ランチ定食", "price_jpy": amount}]}) for amount in (1200, 14300)]
        self.assertEqual([x[3] for x in results], [1200, 14300])
        self.assertEqual(results[0][4], results[1][4])
