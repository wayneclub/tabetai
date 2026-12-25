"""The recommended plan follows what the user cannot eat, and says what a visit usually costs."""

import unittest

from tabetai.domain.ranking import _pick_course, _pick_menu_fallback
from test_mixed_search import Search, Seller, listed


def plan(name, price, summary=None):
    return {"name": name, "price_jpy": price, "summary": summary, "meal": "dinner"}


SHRIMP = plan("海老づくしコース", 4000)
BEEF = plan("和牛すき焼きコース", 4500)
SASHIMI = plan("刺身盛り合わせコース", 4200)
VEGETABLE = plan("季節の野菜コース", 6000)


def picked(courses, **needs):
    found = _pick_course(courses, "dinner", needs.pop("budget", None), **needs)
    return found and found["price_jpy"]


class NeedsTest(unittest.TestCase):
    def test_a_plan_with_refused_food_is_replaced(self):
        for refused, needs in ((SHRIMP, {"allergy": ["shrimp"]}), (BEEF, {"allergy": ["beef"]}),
                               (BEEF, {"avoid": ["beef"]}), (SASHIMI, {"no_raw": True})):
            self.assertEqual(picked([refused, VEGETABLE], **needs), 6000, needs)
            self.assertIsNone(picked([refused], **needs), needs)

    def test_the_text_of_a_plan_counts_too(self):
        hidden = plan("おまかせコース", 4000, "前菜、車海老の天ぷら、デザート")
        self.assertEqual(picked([hidden, VEGETABLE], allergy=["shrimp"]), 6000)

    def test_a_refused_plan_loses_even_when_the_other_is_over_the_budget(self):
        self.assertEqual(picked([SHRIMP, VEGETABLE], allergy=["shrimp"], budget=5000), 6000)

    def test_a_mixed_plan_with_raw_and_cooked_food_is_the_second_choice(self):
        mixed = plan("刺身と天ぷらのコース", 4000)
        self.assertEqual(picked([mixed, VEGETABLE], no_raw=True), 6000)
        self.assertEqual(picked([mixed], no_raw=True), 4000)

    def test_a_vegetarian_gets_a_vegetarian_plan_first(self):
        vegan = plan("ヴィーガンコース", 9000)
        self.assertEqual(picked([BEEF, VEGETABLE, vegan], vegetarian=True), 9000)
        self.assertEqual(picked([BEEF, VEGETABLE], vegetarian=True), 6000)

    def test_the_menu_follows_the_same_rule(self):
        info = {"menu": [plan("海老フライ定食セット", 2000), plan("鶏の唐揚げ定食セット", 2600)]}
        found = _pick_menu_fallback(info, "dinner", None, allergy=["shrimp"])
        self.assertEqual(found["price_jpy"], 2600)
        self.assertIsNone(_pick_menu_fallback({"menu": info["menu"][:1]}, "dinner", None, allergy=["shrimp"]))


class PriceTest(unittest.TestCase):
    COURSES = [plan(f"コース{i}", price) for i, price in enumerate((2000, 5000, 6500, 15000))]

    def test_it_is_near_what_the_place_usually_costs(self):
        self.assertEqual(picked(self.COURSES, usual=6000), 6500)

    def test_without_a_usual_price_it_is_a_middle_one(self):
        self.assertEqual(picked(self.COURSES), 5000)

    def test_the_budget_is_kept(self):
        self.assertEqual(picked(self.COURSES, usual=6000, budget=5500), 5000)
        self.assertEqual(picked(self.COURSES, usual=6000, budget=1500), 2000)

    def test_one_dish_from_the_menu_is_a_plan_only_when_it_makes_a_meal(self):
        def fallback(name, price, usual=6000):
            return _pick_menu_fallback({"menu": [plan(name, price)]}, "dinner", None, usual)
        for name, price in (("鰹魚刺身", 1080), ("活魷魚（每100克的價格）", 4000), ("特選五種刺身拼盤※2人份", 3476),
                            ("造り盛り合わせ", 4000)):
            self.assertIsNone(fallback(name, price), name)
        self.assertTrue(fallback("沙朗牛排", 5000))
        self.assertTrue(fallback("鰻重", 4000))
        self.assertTrue(fallback("海鮮丼", 1500, usual=1000))
        self.assertTrue(fallback("刺身盛り合わせ定食", 1800))


class CardTest(Search):
    ROWS = [listed(i, 3.9 - i / 100, 900, f"料理{i}", budget_dinner="JPY 6,000 - JPY 7,999") for i in range(6)]

    def cards(self, courses, **asked):
        page = lambda *_, **__: {"online_booking": True, "courses": [dict(c) for c in courses]}  # noqa: E731
        return self.search([dict(r) for r in self.ROWS], Seller("fifth"), main_read=page, meal="dinner", **asked)

    def test_the_card_changes_with_the_allergy(self):
        both = [plan("海老づくしコース", 6000), plan("季節の野菜コース", 9000)]
        self.assertEqual(self.cards(both)[0]["recommended_plan"], "海老づくしコース")
        found = self.cards(both, allergy="shrimp")[0]
        self.assertEqual((found["recommended_plan"], found["price_jpy"]), ("季節の野菜コース", 9000))
        with open(found["card_html"], encoding="utf-8") as card:
            self.assertIn("推薦方案未標示", card.read())

    def test_no_plan_is_recommended_when_all_hold_the_allergen(self):
        self.assertIsNone(self.cards([SHRIMP], allergy="shrimp")[0]["recommended_plan"])


if __name__ == "__main__":
    unittest.main()
