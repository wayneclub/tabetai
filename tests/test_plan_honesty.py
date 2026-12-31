"""What the card says about the plan and the hour is true of that visit."""
from argparse import Namespace
from pathlib import Path
import sys
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.recommendation.preparation import _closed_then
from tabetai.application.recommendation.publication import _reason
from tabetai.domain.ranking import _meal_service, _pick_menu_fallback, visit_budget
from tabetai.domain.venue import same_listing, same_place
from tabetai.presentation.muse.compare import _over_budget
from tabetai.presentation.muse.itinerary import _meta

LUNCH = {"name": "雞肉南蠻套餐", "price_jpy": 1300}


class PlanHonestyTest(TestCase):
    def test_a_lunch_dish_is_no_dinner_plan(self):
        self.assertIsNone(_pick_menu_fallback({"lunch_menu": [LUNCH]}, "dinner", 5000))
        self.assertEqual(_pick_menu_fallback({"lunch_menu": [LUNCH]}, "lunch", 5000)["name"], LUNCH["name"])

    def test_one_cheap_dish_does_not_make_an_expensive_dinner_fit(self):
        args = Namespace(lang="en", budget=5000, time="19:00", meal="dinner")
        dish = {**LUNCH, "source": "menu_fallback"}
        self.assertNotIn("budget", _reason(args, {"budget_dinner": "JPY 6,000 - JPY 7,999"}, dish, 1300).lower())
        self.assertIn("budget", _reason(args, {"budget_dinner": "JPY 3,000 - JPY 3,999"}, dish, 1300).lower())

    def test_a_score_is_judged_and_named_by_its_own_platform(self):
        args = Namespace(lang="en", budget=None, time=None, meal="dinner")
        reason = lambda **row: _reason(args, row, None, None)
        self.assertEqual(reason(provider="tabelog", rating=3.7), "Rated 3.6+")
        self.assertEqual(reason(provider="openrice", rating=4.63, reviews=614), "Rated 4.63 on OpenRice")
        self.assertEqual(reason(provider="tripadvisor", unrated=True, source_rating=4.9, source_reviews=5100), "Rated 4.9 on Tripadvisor")
        for row in ({"rating": 3.7, "reviews": 500}, {"rating": 5.0, "reviews": 2}, {"rating": 5.0}):
            self.assertEqual(reason(provider="google_maps", **row), "Closest match overall")

    def test_a_name_with_its_hotel_or_area_is_the_same_shop(self):
        pin = {"lat": 22.2992107, "lng": 114.1732428}
        near, far = {**pin, "lat": pin["lat"] + 0.0002}, {**pin, "lat": pin["lat"] + 0.001}
        for listed in ("CHEF ZONE @ Tsim Sha Tsui", "Chef Zone @Tsim Sha Tsui", "CHEF ZONE@ Tsim Sha Tsui"):
            for check in (same_place, same_listing):
                self.assertTrue(check({"name": "CHEF ZONE", "geo": pin}, {"name": listed, "geo": near}), listed)
                self.assertFalse(check({"name": "CHEF ZONE", "geo": pin}, {"name": listed, "geo": far}), listed)
        self.assertFalse(same_place({"name": "Cafe Marco", "geo": pin}, {"name": "Cucina @ Marco Polo Hotel", "geo": pin}))
        self.assertFalse(same_place({"name": "Eat", "geo": pin}, {"name": "Eat@ease @ Hotel Ease", "geo": pin}))

    def test_the_budget_is_the_one_of_the_visited_meal(self):
        row = {"budget_lunch": "JPY 5,000 - JPY 5,999", "budget_dinner": "JPY 8,000 - JPY 9,999"}
        shown = lambda row, time=None, meal=None: visit_budget(row, Namespace(time=time, meal=meal))
        self.assertEqual(shown(row, "12:00"), row["budget_lunch"])
        self.assertEqual(shown(row, None, "lunch"), row["budget_lunch"])
        self.assertEqual(shown(row, "19:00"), row["budget_dinner"])
        self.assertEqual(shown(row), row["budget_dinner"])  # nobody said which meal
        self.assertEqual(shown({**row, "budget_dinner": "-"}, "19:00"), row["budget_lunch"])
        self.assertIsNone(shown({"budget_dinner": "-"}, "19:00"))

    def test_a_course_that_fits_is_not_called_over_the_budget(self):
        row = {"avg_price_jpy": 7000, "price_jpy": 6000, "plan": "Lunch", "plan_source": "online_course"}
        args = Namespace(budget=6000)
        self.assertEqual(_over_budget(args, row), 0)
        self.assertEqual(_over_budget(args, {**row, "price_jpy": 6500}), 1000)
        self.assertEqual(_over_budget(args, {**row, "plan_source": "menu_fallback"}), 1000)

    def test_a_trip_card_shows_the_range_and_keeps_a_lone_price(self):
        shop = {"rating": 3.5, "price_jpy": 5000}
        self.assertIn("¥5,000", _meta(Namespace(lang="en"), shop))
        self.assertIn("¥5k–6k", _meta(Namespace(lang="en"), {**shop, "budget_range": "JPY 5,000 - JPY 5,999"}))

    def test_a_lunch_menu_alone_does_not_rule_out_dinner(self):
        self.assertEqual(_meal_service({"provider": "opentable"}, {"lunch_menu": [LUNCH]}), "unknown")
        self.assertEqual(_meal_service({}, {"lunch_menu": [LUNCH]}), "only_lunch")
        self.assertEqual(_meal_service({"budget_lunch_low": 1000}, {"lunch_menu": [LUNCH]}), "only_lunch")

    def test_hours_from_the_map_tell_a_closed_place(self):
        args = Namespace(date="2027-01-09", time="19:30", market="FR", destination=None)
        weekdays = "Mon 12:00-22:00 / Tue 12:00-22:00 / Wed 12:00-22:00 / Thu 12:00-22:00 / Fri 12:00-22:00 / Sat Closed / Sun Closed"
        self.assertTrue(_closed_then(args, {}, {"hours": weekdays}))
        self.assertFalse(_closed_then(args, {}, {}))
        self.assertTrue(_closed_then(args, {}, {"google": {"hours": weekdays}}))
        self.assertFalse(_closed_then(args, {"available_times": [args.time]}, {"google": {"hours": weekdays}}))
