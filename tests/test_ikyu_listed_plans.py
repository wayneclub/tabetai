"""Ikyu's list already holds every plan, so a plain search needs one page per place, not two."""

from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest import TestCase

from tabetai.application.recommendation.plan import plan_recommendation
from tabetai.application.recommendation.reading import Reader
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters.hotpepper import HotPepperCatalog
from tabetai.providers.adapters.ikyu import IkyuCatalog, _format_cancel_policy, booking_check


def plan(number, name, price, meal="LUNCH", seat=False):
    return {"plan": {"planId": str(number), "isSeatOnly": seat, "mealPeriod": meal, "isRequestReservation": False,
                     "course": None if seat else {"name": name, "menuText": ""}},
            "quote": None if seat else {"amount": price}}


PLANS = [plan(1, "季節のコース", 6000), plan(2, "季節のコース", 5500), plan(3, "季節のコース", 9000, "DINNER"),
         plan(4, None, None, seat=True)]


class ListedPlansTest(TestCase):
    def setUp(self):
        self.asked = []

    def catalog(self, plans=PLANS):
        edge = {"node": {"restaurantId": "100001", "name": "見本亭", "lunchReferencePriceRange": {"lower": 5000}},
                **({} if plans is None else {"plans": plans})}
        return IkyuCatalog(
            restaurants_fn=lambda *a, **k: {"searchRestaurants": {"edges": [edge]}},
            route_data_fn=lambda vid: self.asked.append("page") or "",
            fetch_fn=lambda *a: "<html><h1>見本亭</h1></html>",
            graphql_fn=lambda *a, **k: self.asked.append("plans") or {"data": {"restaurant": {"searchPlans": {
                "courses": [{"course": {"courseId": "9", "name": "季節のコース", "menuText": "前菜"},
                             "plans": [{"plan": {"planId": "1", "price": 6000, "mealPeriod": "LUNCH"}}]}]}}}})

    def read(self, catalog, **wishes):
        row = catalog.listing(SearchQuery(area="銀座", limit=5))[0]
        args = Namespace(**{**dict(area="銀座", keyword=None, genre=None, date=None, time=None, people=2, meal="lunch",
                                   budget=None, limit=5, lang="zh-TW", locale="tw", backup_limit=0), **wishes})
        run = Namespace(catalog=catalog, args=args, prepare_photos=None, background=None)
        reader = Reader(run, plan_recommendation(args, catalog), combined=False, requested_meal=None)
        info = reader.read(row)
        self.assertEqual(reader.causes, {})
        return info

    def test_the_plans_in_the_list_are_not_asked_for_again(self):
        info = self.read(self.catalog())
        self.assertEqual(self.asked, ["page"])
        self.assertEqual([(c["name"], c["price_jpy"], c["meal"], c["plan_id"]) for c in info["courses"]],
                         [("季節のコース", 5500, "lunch", "2"), ("季節のコース", 9000, "dinner", "3")])
        self.assertEqual(info["courses"][0]["plan_ids"], ["1", "2"])
        self.assertEqual([p["plan_id"] for p in info["seat_only_plans"]], ["4"])

    def test_the_dishes_are_still_read_when_they_matter(self):
        info = self.read(self.catalog(), avoid="shrimp")
        self.assertEqual(self.asked, ["page", "plans"])
        self.assertEqual(info["courses"][0]["description"], "前菜")

    def test_hot_pepper_dishes_are_asked_for_beside_the_shop_page_when_a_diet_needs_them(self):
        food, asked = Event(), []

        def fetch(url, locale="tw"):
            asked.append(url)
            if url.endswith("/food/"):
                food.set()
            elif avoid and url.endswith("/course/"):
                self.assertTrue(food.wait(2), "the dishes waited for the courses")
            return "<html></html>"

        for avoid in ("beef", None):
            asked.clear()
            catalog = HotPepperCatalog(web_fetch_fn=fetch)
            args = Namespace(area="難波", keyword=None, genre="izakaya", date=None, time=None, people=2, meal=None,
                             budget=None, limit=5, lang="zh-TW", locale="tw", backup_limit=0, avoid=avoid, next_batch=True)
            with ThreadPoolExecutor(4) as pool:
                run = Namespace(catalog=catalog, args=args, prepare_photos=None, background=pool, others=None)
                reader = Reader(run, plan_recommendation(args, catalog), combined=True, requested_meal=None)
                row = {"url": "https://www.hotpepper.jp/strJ000000001/", "name": "見本", "provider": "hotpepper"}
                info = reader.read(row)
                self.assertEqual(reader.causes, {})
            if avoid:
                self.assertEqual(sum(url.endswith("/food/") for url in asked), 1)
                self.assertFalse(info["_menus_deferred"])

    def test_search_output_does_not_carry_them(self):
        found = self.catalog().search(SearchQuery(area="銀座", budget_max=9000))
        self.assertNotIn("_plans", found[0])

    def test_a_list_without_plans_works_as_before(self):
        self.assertEqual(self.read(self.catalog(plans=None))["courses"][0]["price_jpy"], 6000)
        self.assertEqual(self.asked, ["page", "plans"])

    def test_a_cancellation_policy_is_only_given_for_what_it_covers(self):
        def sold(number, rate, seat=False):
            plan = {"planId": number, "cancelPolicy": {"policies": [{"days": 1, "charge": {"rate": rate}}]}}
            return {"plan": plan} if seat else {"course": {"name": f"C{number}"}, "plans": [{"plan": plan}]}

        def policy(plan_id=None, *, seat_rate=0):
            def graphql(query, variables, restaurant_id=None):
                if "reservableTimes" in query:
                    return {"data": {"restaurant": {"reservableTimes": ["19:00"]}}}
                return {"data": {"restaurant": {"searchPlans": {
                    "courses": [sold("1", 50)], "seatOnlyPlans": [sold("4", seat_rate, seat=True)]}}}}
            asked = Namespace(id="100001", url=None, date="2099-01-05", time="19:00", people=2, locale="tw", plan_id=plan_id)
            return booking_check(asked, catalog=IkyuCatalog(graphql_fn=graphql))["form"]["cancel_policy"]

        self.assertIsNone(policy())  # the two differ, and each plan carries its own
        self.assertEqual((policy("1"), policy("4")), ("1日前: 50%", "1日前: 0%"))
        self.assertEqual(policy(seat_rate=50), "1日前: 50%")

    def test_the_fees_keep_their_note_and_a_no_show_is_named(self):
        full = {"rate": 100}
        self.assertEqual(_format_cancel_policy({"note": "人数変更も対象", "policies": [
            {"__typename": "CancelPolicyItemDaysBefore", "days": 1, "charge": {"fee": 3000}},
            {"__typename": "CancelPolicyItemOnTheDay", "charge": full},
            {"__typename": "CancelPolicyItemNoShow", "charge": full}]}),
            "1日前: 3000円 / 当日: 100% / 連絡なし: 100% / 人数変更も対象")
