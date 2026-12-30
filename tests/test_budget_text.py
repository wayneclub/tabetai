"""Every platform's budget text gives a price, so a meal it serves is not reported as missing."""

from argparse import Namespace
from unittest import TestCase

from tabetai.domain.ranking import _meal_budget_low, _meal_service, _score_ctx, _score_parts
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

    def test_a_dear_dinner_only_place_does_not_pass_as_unpriced(self):
        dinner_only = {"budget_dinner": "JPY 50,000 - JPY 59,999"}
        rows = [dinner_only, *({"budget_lunch_low": p} for p in (2000, 5000, 9000))]
        ctx = _score_ctx(rows, "lunch")
        args = Namespace(meal=None, time=None, budget=None, genre=None)
        value = [_score_parts(r, args, ctx=ctx)["price_value"] for r in (*rows, {})]
        self.assertEqual(min(value), value[0])
        self.assertGreater(value[4], value[0])  # a place that shows no price at all stays neutral
        # A dinner price does not say what lunch costs, so it settles no lunch budget.
        self.assertIsNone(_meal_budget_low(dinner_only, "lunch"))

    def test_any_overlap_with_known_meal_range_is_retained(self):
        for text in ("¥1,000～¥1,999", "JPY 1,000 - JPY 1,999", "〜3,000円", "1,000円〜",
                     "JPY 1,000+", "≤JPY 3,000", "JPY 1,500", "JPY 2,000", "0円〜2,999円"):
            row = {"budget_lunch": text, "budget_lunch_low": budget_low(text)}
            self.assertEqual(filter_budget_range([row], meal="lunch", budget_min=1500, budget_max=2000),
                             [row], text)
        for text in ("¥1,000～¥1,499", "JPY 1000-1499", "2001～3000円", "JPY 2,001+", "≤JPY 1,499", "JPY 2,001"):
            self.assertEqual(filter_budget_range([{"budget_dinner": text}], budget_min=1500,
                                                 budget_max=2000, meal="dinner"), [], text)

    def test_tablecheck_distinguishes_bounds_from_averages(self):
        from tabetai.providers.adapters.tablecheck import _normalize_detail_v2
        def detail(**fields):
            return _normalize_detail_v2(fields, slug="sample", locale="tw", checked_at="")["budget_lunch"]
        self.assertEqual(detail(budget_lunch_avg=2200), "JPY 2,200")
        self.assertEqual(detail(budget_lunch_min=2200), "JPY 2,200+")
        self.assertEqual(detail(budget_lunch_max=2200), "≤JPY 2,200")
        self.assertEqual(detail(budget_lunch_min=2200, budget_lunch_max=2200), "JPY 2,200")
        self.assertEqual(detail(budget_lunch_avg=1800, budget_lunch_max=2200), "JPY 1,800")
