"""A place whose cheapest course is over the budget does not count as within it."""

from types import SimpleNamespace

from tabetai.application.recommendation.plan import RecommendationPlan
from test_mixed_search import Search, Seller, listed


def course(price, **more):
    return {"courses": [{"name": "おまかせコース", "price_jpy": price, **more}]}


class CourseBudgetTest(Search):
    SHOPS = [listed(i, 3.9 - i / 100, 900, f"料理{i}", budget_dinner="JPY 6,000 - JPY 7,999") for i in range(9)]
    OTHER = {"budget_dinner": "JPY 90,000"}

    def dinner(self, courses, budget=8000):
        self.read = []

        def page(row, *_, **__):
            self.read.append(row["name"])
            return {"online_booking": True, **courses.get(row["name"], course(7000))}

        rows, other = [dict(r) for r in self.SHOPS], Seller("fifth", self.OTHER)
        found = self.search(rows, other, main_read=page, meal="dinner", budget=budget)
        self.read += other.read
        return [r["name"] for r in found]

    def test_expensive_course_does_not_replace_a_ranked_venue(self):
        names = self.dinner({"本店舗0": course(13200)})
        self.assertEqual(len(names), 5)
        self.assertEqual(names, self.dinner({}))
        self.assertEqual(len(self.read), 5)

    def test_nothing_more_is_read_when_the_courses_fit_or_no_budget_is_set(self):
        self.dinner({})
        self.assertEqual(len(self.read), 5)
        self.dinner({"本店舗0": course(13200)}, budget=None)
        self.assertEqual(len(self.read), 5)

    def test_no_price_only_spares_when_every_course_exceeds_the_budget(self):
        names = self.dinner({r["name"]: course(13200) for r in self.SHOPS})
        self.assertEqual(len(names), 5)
        self.assertEqual(len(self.read), 5)

    def test_rank_uses_the_course_but_not_one_dish_from_the_menu(self):
        plan = SimpleNamespace(budget=8000, meal="dinner")
        row = {"budget_dinner": "JPY 6,000 - JPY 7,999"}
        rank = lambda *a: RecommendationPlan.budget_rank(plan, *a)  # noqa: E731
        self.assertEqual(rank(row), 0)
        self.assertEqual(rank(row, {"price_jpy": 13200}), 1)
        self.assertEqual(rank(row, {"price_jpy": 40000}), 5)
        self.assertEqual(rank(row, {"price_jpy": 13200, "source": "menu_fallback"}), 0)
        self.assertEqual(rank({}, {"price_jpy": 6000}), 0)

    def test_a_dinner_only_place_is_judged_by_its_dinner_price(self):
        plan = SimpleNamespace(budget=3000, meal="lunch")  # the default when the user names no meal
        row = {"budget_lunch": "-", "budget_dinner": "JPY 60,000 - JPY 79,999"}
        self.assertEqual(RecommendationPlan.budget_rank(plan, row), 20)
        self.assertTrue(RecommendationPlan.over_budget(plan, row))
        self.assertFalse(RecommendationPlan.over_budget(plan, {}))

    def test_a_band_that_starts_at_the_budget_is_over_it(self):
        plan = SimpleNamespace(budget=5000, meal="dinner")
        for band, over in (("JPY 4,000 - JPY 4,999", False), ("JPY 5,000 - JPY 5,999", True), ("JPY 5,000", False)):
            self.assertEqual(RecommendationPlan.over_budget(plan, {"budget_dinner": band}), over, band)
            self.assertEqual(RecommendationPlan.budget_rank(plan, {"budget_dinner": band}), int(over), band)
