"""A listed closing day is believed only when all of it is understood."""
from argparse import Namespace
import unittest
from unittest.mock import patch

from tabetai.domain.food_hours import closing_day, visit_window
from tabetai.domain.itinerary import Meal, Place, options_for, schedule
from tabetai.providers.adapters import ikyu

SUNDAY, MONDAY, HOLIDAY = "2030-03-10", "2030-03-11", "2030-04-29"  # the holiday is a Monday


class ClosingDayTest(unittest.TestCase):
    def test_plain_rules_close(self):
        for text in ("日曜日", "日曜日・祝日※不定休あり", "日・祝・第一月曜日", "土・日曜日、祝日 ※仕入れ不調時もお休みします。", "星期日", "定休日：日曜日", "日曜日、年末年始"):
            self.assertTrue(closing_day(text, SUNDAY), text)
            self.assertFalse(closing_day(text, "2030-03-12"), text)

    def test_a_listed_holiday_closes(self):
        self.assertTrue(closing_day("日曜日・祝日", HOLIDAY))

    def test_anything_unclear_closes_nothing(self):
        for text in (None, "", "なし", "無休", "年中無休", "不定休", "日曜日（祝日が月曜日の場合、日曜日は営業致します。）", "日曜日 ※翌日が祝日の際は営業", "第2日曜日",
                     "日曜日を除く", "日曜日のランチ", "日曜ディナー", "施設に準ずる", "1月1日", "隔週日曜日", "日曜日（12月は無休）"):
            self.assertFalse(closing_day(text, SUNDAY), text)
        self.assertFalse(closing_day("月曜日", HOLIDAY))  # many open on a holiday
        self.assertFalse(closing_day("日曜日", "2029-12-30"))  # the year-end has its own days

    def test_the_closing_day_comes_before_the_hours(self):
        self.assertEqual("listed_closing_day", visit_window("17:30-23:00", "日曜日", SUNDAY, "19:00")["reason"])
        self.assertEqual("open", visit_window("17:30-23:00", "日曜日", MONDAY, "19:00")["status"])


class ItineraryTest(unittest.TestCase):
    def test_a_closing_day_is_not_planned_and_a_decided_one_is_told(self):
        place = Place("a", "架空の店", hours="17:30-23:00", closed="日曜日")
        self.assertEqual([], options_for(Meal(SUNDAY, "dinner"), place))
        self.assertTrue(options_for(Meal(MONDAY, "dinner"), place))
        fixed = Meal(SUNDAY, "dinner", status="fixed", clock="19:00", candidates=[place])
        conflicts = schedule([fixed], {SUNDAY: []})[3]
        self.assertEqual([("fixed_closed", "listed_closing_day")], [(c["code"], c["reason"]) for c in conflicts])

    def test_open_seats_are_better_proof_than_the_rule(self):
        meal = Meal(SUNDAY, "dinner")
        place = Place("a", "架空の店", hours="17:30-23:00", closed="日曜日", seats={meal.id: {"state": "open", "times": ["19:00"]}})
        self.assertEqual(["19:00"], [o.clock for o in options_for(meal, place)])


class IkyuBookingCheckTest(unittest.TestCase):
    def check(self, day, seats, closes):
        shop = ikyu.IkyuCatalog(graphql_fn=lambda *_a, **_k: {})
        none = {"courses": [], "seat_only_plans": []}
        with patch.object(shop, "availability_slots", lambda venue, near, people, locale="tw": seats.get(near, [])), \
                patch.object(shop, "_fetch_plans", return_value=none), patch.object(shop, "why_unsold", return_value=None), \
                patch.object(shop, "closes_on", side_effect=[closes]), patch.object(ikyu, "today_in_japan", return_value="2030-01-01"):
            found = ikyu.booking_check(Namespace(id="100001", date=day, time="19:00", people=2, locale="tw"), catalog=shop)
        return found["slot_available"], found.get("availability_status"), found.get("reason"), len(found.get("nearby_dates", []))

    def test_a_closing_day_is_not_called_full(self):
        self.assertEqual((False, "unavailable", "closing_day", 1), self.check(SUNDAY, {MONDAY: ["19:00"]}, True))
        self.assertEqual((False, "unavailable", "closing_day", 0), self.check("2030-06-09", {}, True))  # known before the sale starts

    def test_an_unread_page_explains_nothing(self):
        for closes in (False, OSError("down")):
            self.assertEqual((False, None, None, 1), self.check(SUNDAY, {MONDAY: ["19:00"]}, closes))

    def test_the_closing_day_is_read_from_the_shop_page(self):
        shop = ikyu.IkyuCatalog(route_data_fn=lambda vid: "page")
        with patch.object(ikyu, "parse_route_data", return_value={"closed": "日曜日"}):
            self.assertEqual((True, False), (shop.closes_on("100001", SUNDAY), shop.closes_on("100001", MONDAY)))


if __name__ == "__main__":
    unittest.main()
