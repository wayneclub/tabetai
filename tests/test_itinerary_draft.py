"""An itinerary draft is checked before any request. All names here are invented."""
from copy import deepcopy
from datetime import date
from unittest import TestCase

from tabetai.domain.itinerary_draft import MAX_DAYS, check_draft

TODAY = date(2027, 1, 1)
DRAFT = {
    "title": "京都三天",
    "dates": {"start": "2027-01-14", "end": "2027-01-16"},
    "party": 2,
    "base_area": "四条河原町",
    "days": [{
        "date": "2027-01-14",
        "anchors": [{"type": "sight", "name": "清水寺", "time_hint": "morning"}],
        "meals": [{"slot": "lunch", "status": "wanted", "cuisine": "湯豆腐"},
                  {"slot": "dinner", "status": "fixed", "shop_name": "架空割烹 月見", "time": "19:00"}],
    }],
    "wishlist": [{"shop_name": "架空拉麵 星", "priority": "must"}, {"cuisine": "抹茶甜點"}],
}


def codes(change):
    draft = deepcopy(DRAFT)
    change(draft)
    return {(e["path"], e["code"]) for e in check_draft(draft, TODAY)[1]}


class DraftTest(TestCase):
    def test_a_good_draft_has_every_day_of_the_trip(self):
        draft, errors = check_draft(DRAFT, TODAY)
        self.assertEqual(errors, [])
        self.assertEqual([d["date"] for d in draft["days"]], ["2027-01-14", "2027-01-15", "2027-01-16"])
        self.assertEqual(draft["wishlist"][1]["priority"], "nice")

    def test_blank_lunches_and_dinners_are_added_and_marked(self):
        draft, _ = check_draft(DRAFT, TODAY)
        self.assertEqual([(m["slot"], m["status"], m["added"]) for m in draft["days"][1]["meals"]],
                         [("lunch", "open", True), ("dinner", "open", True)])
        self.assertFalse(any(m.get("added") for m in draft["days"][0]["meals"]))

    def test_no_meal_is_added_before_arrival_or_after_departure(self):
        draft = deepcopy(DRAFT)
        draft["days"].append({"date": "2027-01-16", "anchors": [
            {"type": "station", "name": "京都駅", "time": "15:00", "event": "depart"}]})
        clean, _ = check_draft(draft, TODAY)
        self.assertEqual([m["slot"] for m in clean["days"][2]["meals"]], ["lunch"])

    def test_the_input_is_not_changed(self):
        before = deepcopy(DRAFT)
        check_draft(DRAFT, TODAY)
        self.assertEqual(DRAFT, before)

    def test_missing_values_are_assumed_and_said(self):
        draft = deepcopy(DRAFT)
        del draft["party"], draft["days"][0]["meals"][1]["time"]
        clean, errors = check_draft(draft, TODAY)
        self.assertEqual(errors, [])
        self.assertEqual(clean["party"], 2)
        self.assertEqual(clean["assumed"], ["party", "days[0].meals[1].time"])

    def test_every_problem_is_listed_at_once(self):
        def change(d):
            d["days"][0]["date"] = "2027-02-30"
            d["party"] = 0
            d["wishlist"].append({})
        self.assertEqual(codes(change), {("days[0].date", "bad_date"), ("party", "bad_number"),
                                         ("wishlist[2]", "needs_shop_or_cuisine")})

    def test_dates(self):
        self.assertIn(("dates.start", "in_the_past"), codes(lambda d: d["dates"].update(start="2026-12-31")))
        self.assertIn(("dates.end", "before_start"), codes(lambda d: d["dates"].update(end="2027-01-13")))
        self.assertIn(("dates", "too_long"), codes(lambda d: d["dates"].update(end="2027-02-14")))
        self.assertIn(("dates.start", "bad_date"), codes(lambda d: d["dates"].update(start="1/14")))
        self.assertIn(("days[0].date", "outside_the_trip"), codes(lambda d: d["days"][0].update(date="2027-01-20")))
        self.assertIn(("days[1].date", "repeated"), codes(lambda d: d["days"].append({"date": "2027-01-14"})))
        self.assertGreaterEqual(MAX_DAYS, 7)

    def test_meals(self):
        meals = lambda d: d["days"][0]["meals"]
        self.assertIn(("days[0].meals[2].slot", "repeated"), codes(lambda d: meals(d).append({"slot": "lunch", "status": "open"})))
        self.assertIn(("days[0].meals[0].slot", "unknown_value"), codes(lambda d: meals(d)[0].update(slot="brunch")))
        self.assertIn(("days[0].meals[1].shop_name", "missing"), codes(lambda d: meals(d)[1].pop("shop_name")))
        self.assertIn(("days[0].meals[1].time", "bad_time"), codes(lambda d: meals(d)[1].update(time="7pm")))

    def test_wrong_shapes_never_raise(self):
        for draft in (None, [], {}, {"dates": "soon"}, {**DRAFT, "days": {}}, {**DRAFT, "days": [None]},
                      {**DRAFT, "days": [{"date": "2027-01-14", "meals": ["lunch"], "anchors": 3}]},
                      {**DRAFT, "wishlist": ["壽司"]}, {**DRAFT, "party": True}, {**DRAFT, "preferences": []}):
            with self.subTest(draft=draft):
                self.assertTrue(check_draft(draft, TODAY)[1])
