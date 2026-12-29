"""Any-cuisine context nudge: hour, season and temperature, never over a named cuisine."""

from argparse import Namespace
from unittest import TestCase

from tabetai.domain.context_fit import context_bonus


def args(**kw):
    base = dict(genre=None, dish=None, keyword=None, date=None, time=None, meal=None, temp=None)
    return Namespace(**{**base, **kw})


class ContextFitTest(TestCase):
    def test_late_night_favours_ramen_over_kaiseki(self):
        night = args(date="2027-01-15", time="00:30")
        self.assertGreater(context_bonus(["拉麵"], night), 0)
        self.assertGreater(context_bonus(["居酒屋"], night), 0)
        self.assertLess(context_bonus(["懷石料理"], night), 0)
        self.assertLess(context_bonus(["板前壽司"], night), 0)

    def test_cold_day_favours_hot_soup_and_heat_favours_light(self):
        cold = args(date="2027-01-15", time="19:00", temp=2)
        self.assertGreater(context_bonus(["火鍋"], cold), 0)
        self.assertGreater(context_bonus(["拉麵"], cold), 0)
        hot = args(date="2027-08-15", time="19:00", temp=33)
        self.assertGreater(context_bonus(["蕎麥麵"], hot), 0)
        self.assertGreater(context_bonus(["壽司"], hot), 0)

    def test_season_speaks_when_no_temperature(self):
        winter = args(date="2027-01-15", time="19:00")
        self.assertGreater(context_bonus(["鍋物"], winter), 0)
        summer = args(date="2027-07-15", time="19:00")
        self.assertGreater(context_bonus(["蕎麥麵"], summer), 0)

    def test_named_cuisine_is_never_nudged(self):
        night = args(date="2027-01-15", time="00:30", temp=2)
        for named in (dict(genre="kaiseki"), dict(dish="小籠包"), dict(keyword="sushi")):
            self.assertEqual(context_bonus(["懷石料理"], args(**{**night.__dict__, **named})), 0.0)

    def test_no_context_no_nudge_and_cap_holds(self):
        self.assertEqual(context_bonus(["拉麵"], args()), 0.0)
        night_cold = args(date="2027-01-15", time="00:30", temp=-5)
        self.assertLessEqual(context_bonus(["拉麵", "居酒屋"], night_cold), 4.0)
