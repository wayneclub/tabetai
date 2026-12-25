"""Every platform's budget text gives a price, so a meal it serves is not reported as missing."""

from argparse import Namespace
from unittest import TestCase

from tabetai.domain.ranking import _meal_service, _score_parts
from tabetai.domain.values import budget_low, filter_budget_range
from tabetai.providers.adapters.ikyu import _fmt_price_range


class BudgetTextTest(TestCase):
    def test_each_platforms_wording_is_read(self):
        for text, low in {
            "JPY 6,000 - JPY 7,999": 6000, "JPY 999～JPY 4,000": 999, "6,000円〜7,999円": 6000, "15,000円〜": 15000,
            "〜5,000円": 5000, "0円〜1,999円": 1999, "¥3,000～¥3,999": 3000, "-": None, "": None, None: None,
        }.items():
            self.assertEqual(budget_low(text), low, text)

    def row(self, lunch, dinner):
        return {"budget_lunch": _fmt_price_range(lunch), "budget_dinner": _fmt_price_range(dinner),
                "budget_lunch_low": (lunch or {}).get("lower")}

    def test_an_ikyu_place_serving_both_meals_is_not_lunch_only(self):
        both = self.row({"lower": 2000, "upper": 2999}, {"lower": 6000, "upper": 7999})
        self.assertEqual(_meal_service(both), "both")
        self.assertEqual(_meal_service(self.row(None, {"lower": 6000, "upper": 7999})), "only_dinner")
        args = Namespace(meal="dinner", time="19:00", budget=None, genre=None)
        self.assertEqual(_score_parts(both, args, ctx={})["meal_match"], 1.0)

    def test_dinner_is_not_judged_by_the_lunch_price(self):
        both = self.row({"lower": 2000, "upper": 2999}, {"lower": 15000, "upper": 19999})
        self.assertEqual(filter_budget_range([both], budget_max=5000, meal="dinner"), [])
        self.assertEqual(filter_budget_range([both], budget_max=5000, meal="lunch"), [both])
