import unittest
from datetime import date
from types import SimpleNamespace

from tabetai.domain.course_rules import exclusion
from tabetai.domain.food_hours import closing_day, restaurant_visit, at_visit
from tabetai.domain.local_calendar import destination_for, public_holiday
from tabetai.domain.market_directory import MARKET_DIRECTORY


class LocalCalendarTests(unittest.TestCase):
    def test_release_coverage(self):
        for market in MARKET_DIRECTORY:
            year = date.today().year
            self.assertIsNotNone(public_holiday(date(year, 1, 1), market), (market, year))
            if market != "LK":  # Sri Lanka sets its Poya days only during the year before
                self.assertIsNotNone(public_holiday(date(year + 1, 1, 1), market), (market, year + 1))

    def test_same_day_different_destinations(self):
        day = date(2027, 2, 9)
        for code in ("TW", "KR", "HK"):
            self.assertTrue(public_holiday(day, code))
        for code in ("JP", "US"):
            self.assertFalse(public_holiday(day, code))
        self.assertTrue(public_holiday(date(2027, 7, 5), "US"))
        self.assertFalse(public_holiday(date(2027, 7, 5), "TW"))

    def test_an_ordinary_day_is_known_in_every_country(self):
        day = "2027-01-15"
        for market in ("CH", "DE", "IT", "ES", "CA", "CN", "NL", "MO"):
            self.assertFalse(public_holiday(date.fromisoformat(day), market), market)
        self.assertEqual(at_visit("金 11:30-23:15", day, "19:00", "CH")["status"], "open")

    def test_general_holidays_of_hong_kong(self):
        for day in (date(2027, 3, 26), date(2027, 3, 27)):
            self.assertTrue(public_holiday(day, "HK"), day)

    def test_a_holiday_of_one_state_is_not_one_of_another(self):
        womens_day = date(2027, 3, 8)
        for city, off in (("Berlin", True), ("柏林", True), ("Munich", False), ("慕尼黑", False)):
            self.assertIs(public_holiday(womens_day, {"market": "DE", "city": city}), off, city)
        # Each canton sets Good Friday itself, and most keep it.
        self.assertTrue(public_holiday(date(2027, 3, 26), "CH"))
        self.assertFalse(public_holiday(date(2027, 3, 26), {"market": "CH", "city": "Zermatt"}))

    def test_a_year_without_data_is_unknown(self):
        self.assertIsNone(public_holiday(date(2030, 1, 15), "LK"))

    def test_subdivision_and_offer(self):
        day = date(2027, 3, 8)
        self.assertTrue(public_holiday(date(2027, 3, 29), {"market": "GB", "city": "London"}))
        vic = {"market": "AU", "subdivision": "VIC"}
        nsw = dict(vic, subdivision="NSW")
        western = dict(nsw, subdivision="NSW Western")
        self.assertTrue(public_holiday(date(2027, 3, 27), western))
        args = SimpleNamespace(destination=vic, market="JP")
        self.assertTrue(public_holiday(day, destination_for(args)))
        self.assertFalse(public_holiday(day, nsw))
        self.assertTrue(closing_day("祝日", day.isoformat(), vic))
        self.assertFalse(closing_day("祝日", day.isoformat(), nsw))
        plan = {"holidays": True}
        self.assertIsNone(exclusion(plan, day.isoformat(), None, 2, vic))
        self.assertEqual(exclusion(plan, day.isoformat(), None, 2, nsw), "weekday")

    def test_override_and_unknown(self):
        day = "2027-07-05"
        hours = "月 10:00-22:00"
        self.assertEqual(at_visit(hours, day, "12:00", "US")["status"], "unknown")
        self.assertEqual(at_visit(hours, day, "12:00", "JP")["status"], "open")
        self.assertEqual(restaurant_visit({"market": "US"}, {}, day, None)["status"], "unknown")
        self.assertIsNone(restaurant_visit({"market": "JP"}, {}, day, None))
        change = {"status": "special", "intervals": [[660, 840]]}
        info = {"hours": hours, "google": {"dated_hours": {day: change}}}
        self.assertEqual(restaurant_visit({}, info, day, "12:00", "US")["status"], "open")
        self.assertEqual(restaurant_visit({}, info, day, "19:00", "US")["status"], "closed")
        self.assertIsNone(public_holiday(date(2027, 1, 11), "ZZ"))
        self.assertFalse(closing_day("月曜日", day, "ZZ"))
        self.assertIsNone(public_holiday(date(2200, 1, 1), "JP"))
