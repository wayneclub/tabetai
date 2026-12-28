"""Why a platform lists no seats at a time, judged by the days around it."""
from argparse import Namespace
import unittest
from unittest.mock import patch

from tabetai.domain.seat_sale import unlisted_reason
from tabetai.providers.adapters import ikyu, omakase, tablecheck

TODAY = "2030-01-01"


class UnlistedReasonTest(unittest.TestCase):
    def reason(self, day, seated, **more):
        self.asked = []

        def has_seats(near):
            self.asked.append(near)
            return near in seated
        return unlisted_reason(day, has_seats, **more)

    def test_seats_after_the_day_prove_that_it_is_on_sale(self):
        self.assertEqual("sold_out", self.reason("2030-03-10", {"2030-03-12"}, today=TODAY))

    def test_the_last_days_on_sale_prove_nothing(self):
        self.assertIsNone(self.reason("2030-03-31", {"2030-03-30", "2030-01-11"}, today=TODAY))

    def test_a_shop_that_sells_now_but_not_around_the_day_is_not_open_yet(self):
        self.assertEqual("not_open_yet", self.reason("2030-06-10", {"2030-01-18"}, today=TODAY))

    def test_a_shop_without_any_seat_may_be_full_closed_or_unsold(self):
        self.assertEqual("no_seats_around", self.reason("2030-06-10", set(), today=TODAY))

    def test_a_near_day_is_never_called_unsold(self):
        self.assertEqual("no_seats_around", self.reason("2030-01-09", set(), today=TODAY))

    def test_reading_stops_at_the_first_proof(self):
        self.reason("2030-03-10", {"2030-03-11"}, today=TODAY)
        self.assertEqual(["2030-03-11"], self.asked)
        self.reason("2030-06-10", {"2030-01-11"}, today=TODAY)
        self.assertEqual(("2030-01-11", 7), (self.asked[-1], len(self.asked)))

    def test_a_calendar_that_proves_the_sale_saves_the_early_days(self):
        self.assertEqual("not_open_yet", self.reason("2030-06-10", set(), selling=True))
        self.assertTrue(all(day > "2030-06-01" for day in self.asked))


class IkyuTest(unittest.TestCase):
    def state(self, day, times, time="19:00"):
        shop = ikyu.IkyuCatalog()
        with patch.object(shop, "availability_slots", lambda venue, near, people, locale="tw": times.get(near, [])), \
                patch.object(shop, "why_unsold", return_value=None), patch.object(ikyu, "today_in_japan", return_value=TODAY):
            return shop.seat_state({"url": "https://restaurant.ikyu.com/100001/"}, day, 2, "tw", time)

    def test_states(self):
        self.assertEqual("open", self.state("2030-03-10", {"2030-03-10": ["19:00"]}))
        self.assertIsNone(self.state("2030-03-10", {"2030-03-10": ["18:30"]}))  # near that time, but not at it
        self.assertEqual("sold_out", self.state("2030-03-10", {"2030-03-10": ["12:00"], "2030-03-11": ["18:00"]}))
        self.assertEqual("not_open_yet", self.state("2030-06-10", {"2030-01-11": ["19:00"]}))
        # Seats at lunch say nothing about dinner.
        self.assertEqual("no_seats_around", self.state("2030-03-10", {"2030-03-11": ["12:00"], "2030-01-11": ["12:00"]}))


    def test_a_shop_that_cannot_sell_to_the_party_is_told_before_other_days(self):
        for why in ("shop_not_listed", "online_booking_closed", "party_size_not_sold", OSError("down")):
            asked = []
            shop = ikyu.IkyuCatalog()
            with patch.object(shop, "availability_slots", lambda venue, day, people, locale="tw": asked.append(day) or []), \
                    patch.object(shop, "why_unsold", side_effect=[why]), patch.object(ikyu, "today_in_japan", return_value=TODAY):
                state = shop.seat_state({"id": "100001"}, "2030-03-10", 2, "tw", "19:00")
            if isinstance(why, str):
                self.assertEqual((why, ["2030-03-10"]), (state, asked))
            else:  # unread, so the other days still tell
                self.assertEqual("no_seats_around", state)
                self.assertGreater(len(asked), 1)

    def test_a_day_with_seats_asks_nothing_more(self):
        shop = ikyu.IkyuCatalog()
        with patch.object(shop, "availability_slots", return_value=["19:00"]) as slots, patch.object(shop, "why_unsold") as why:
            self.assertEqual("open", shop.seat_state({"id": "100001"}, "2030-03-10", 2, "tw", "19:00"))
        self.assertEqual((1, 0), (slots.call_count, why.call_count))


class TableCheckTest(unittest.TestCase):
    def state(self, day, times, **more):
        page = '"service_categories": [{"id": "a1"}, {"id": "b2"}]'
        shop = tablecheck.TableCheckCatalog(**more)

        def grid(slug, near, people, *, time=None, service_category_ids=None):
            self.assertEqual(("shop", 2, "19:00", ["a1", "b2"]), (slug, people, time, service_category_ids))
            return times.get(near, []) if times is not None else None
        with patch.object(shop, "_fetch_grid_slots", grid), patch.object(shop, "_web_fetch", return_value=page), \
                patch.object(tablecheck, "today_in_japan", return_value=TODAY):
            return shop.seat_state({"url": "https://www.tablecheck.com/ja/shops/shop"}, day, 2, "tw", "19:00")

    def test_states(self):
        self.assertEqual("open", self.state("2030-03-10", {"2030-03-10": ["18:45", "19:00"]}))
        self.assertEqual("sold_out", self.state("2030-03-10", {"2030-03-11": ["19:00"]}))
        self.assertEqual("not_open_yet", self.state("2030-06-10", {"2030-01-11": ["19:00"]}))

    def test_a_near_day_is_read_one_by_one_until_the_first_proof(self):
        shop, asked = tablecheck.TableCheckCatalog(), []
        with patch.object(shop, "_fetch_grid_slots", lambda slug, day, *a, **k: asked.append(day) or (
                ["19:00"] if day > "2030-01-08" else [])), patch.object(shop, "_web_fetch", return_value=""), \
                patch.object(tablecheck, "today_in_japan", return_value=TODAY):
            self.assertEqual("sold_out", shop.seat_state({"id": "shop"}, "2030-01-08", 2, "tw", "19:00"))
        self.assertEqual(["2030-01-08", "2030-01-09"], asked)

    def test_one_shop_page_serves_every_day(self):
        shop = tablecheck.TableCheckCatalog()
        page = '"service_categories": [{"id": "a1"}]'
        with patch.object(shop, "_fetch_grid_slots", return_value=["19:00"]) as grid, \
                patch.object(shop, "_web_fetch", side_effect=[OSError("down"), page]) as web:
            with self.assertRaises(OSError):  # a failed read is not remembered
                shop.seat_state({"id": "shop"}, "2030-03-10", 2, "tw", "19:00")
            for day in ("2030-03-10", "2030-03-11"):
                self.assertEqual("open", shop.seat_state({"id": "shop"}, day, 2, "tw", "19:00"))
            self.assertEqual(["19:00"], shop.availability_slots({"id": "shop"}, "2030-03-12", 4))
        self.assertEqual(2, web.call_count)
        self.assertTrue(all(call.kwargs["service_category_ids"] == ["a1"] for call in grid.call_args_list))

    def test_a_grid_that_failed_is_not_an_empty_one(self):
        with self.assertRaises(OSError):
            self.state("2030-03-10", None)


class IkyuBookingCheckTest(unittest.TestCase):
    def check(self, day, times, time="19:00"):
        shop = ikyu.IkyuCatalog(graphql_fn=lambda *_a, **_k: {})
        with patch.object(shop, "availability_slots", lambda venue, near, people, locale="tw": times.get(near, [])), \
                patch.object(shop, "_fetch_plans", return_value={"courses": [], "seat_only_plans": []}), \
                patch.object(ikyu, "today_in_japan", return_value=TODAY):
            found = ikyu.booking_check(Namespace(url="https://restaurant.ikyu.com/100001/", date=day, time=time, people=2, locale="tw"), catalog=shop)
        return found["slot_available"], found.get("availability_status")

    def test_a_day_not_on_sale_is_not_full(self):
        soon = {"2030-01-11": ["19:00"]}
        self.assertEqual((None, "not_open_yet"), self.check("2030-06-10", soon))
        self.assertEqual((None, "not_open_yet"), self.check("2030-06-10", soon, time=None))

    def test_a_day_on_sale_keeps_its_answer(self):
        self.assertEqual((False, None), self.check("2030-03-10", {"2030-03-12": ["19:00"]}))
        self.assertEqual((False, None), self.check("2030-03-10", {"2030-03-10": ["12:00"], "2030-01-11": ["19:00"]}))

    def why(self, day, sold, *, people=2, times=None, plan_id=None):
        """`sold(people)` lists the plans a party of that size can buy on any day, or None for a shop that is gone."""
        def graphql(query, variables, **_):
            asked = variables.get("searchInput")
            if asked is None:
                return {"data": {"restaurant": {"reservableTimes": (times or {}).get(variables["input"]["visitDate"], [])}}}
            plans = [] if "visitDate" in asked else sold(asked.get("visitorsCount"))
            if plans is None:
                return {"data": {"restaurant": None}}
            courses = [{"course": {"courseId": "1", "name": "Dinner"}, "plans": [{"plan": {"planId": pid}} for pid in plans]}]
            return {"data": {"restaurant": {"searchPlans": {"courses": courses if plans else [], "seatOnlyPlans": []}}}}
        with patch.object(ikyu, "today_in_japan", return_value=TODAY):
            found = ikyu.booking_check(Namespace(id="100001", date=day, time="19:00", people=people, locale="tw", plan_id=plan_id),
                                       catalog=ikyu.IkyuCatalog(graphql_fn=graphql))
        return found["slot_available"], found.get("availability_status"), found.get("reason")

    def test_a_shop_that_sells_nothing_is_not_full(self):
        for plan in (None, "11"):
            self.assertEqual((None, "unsupported", "online_booking_closed"), self.why("2030-01-10", lambda people: [], plan_id=plan))
            self.assertEqual((None, "unsupported", "shop_not_listed"), self.why("2030-01-10", lambda people: None, plan_id=plan))

    def test_a_party_no_plan_takes_is_told_so(self):
        small = lambda people: ["11"] if (people or 0) <= 4 else []
        self.assertEqual((None, "unsupported", "party_size_not_sold"), self.why("2030-01-10", small, people=8))

    def test_a_shop_that_sells_but_lists_no_seat_around(self):
        sells = lambda people: ["11"]
        self.assertEqual((False, None, "no_seats_around"), self.why("2030-01-10", sells))
        self.assertEqual((None, "not_checked", "no_seats_around"), self.why("2030-06-10", sells))  # may not be on sale
        self.assertEqual((False, None, None), self.why("2030-03-10", sells, times={"2030-03-12": ["19:00"]}))
        self.assertEqual((None, "not_checked", None), self.why("2030-03-31", sells, times={"2030-03-30": ["19:00"]}))

    def test_an_answer_with_an_error_explains_nothing(self):
        shop = ikyu.IkyuCatalog(graphql_fn=lambda *_a, **_k: {"errors": [{"message": "x"}], "data": {"restaurant": None}})
        with self.assertRaises(OSError):
            shop.why_unsold("100001", 2)


class TableCheckBookingCheckTest(unittest.TestCase):
    PAGE = '{"booking_page_mode":"v2","service_categories": [{"id": "a1"}]}'

    def check(self, day, times, plan_id=None):
        shop = tablecheck.TableCheckCatalog()

        def grid(slug, near, people, *, time=None, menu_item_id=None, service_category_ids=None):
            self.assertEqual((plan_id, ["a1"]), (menu_item_id, service_category_ids))
            answer = times.get(near, [])
            return answer
        with patch.object(shop, "_fetch_grid_slots", grid), patch.object(shop, "_web_fetch", return_value=self.PAGE), \
                patch.object(tablecheck, "today_in_japan", return_value=TODAY):
            args = Namespace(url="https://www.tablecheck.com/ja/shops/shop", date=day, time="19:00", people=2, locale="tw", plan_id=plan_id)
            found = tablecheck.booking_check(args, catalog=shop)
        return found["slot_available"], found["times_status"], found.get("availability_status")

    def test_the_days_around_tell_full_from_not_on_sale(self):
        for plan in (None, "m1"):
            self.assertEqual((False, "shown", "unavailable"), self.check("2030-03-10", {"2030-03-12": ["19:00"]}, plan))
            self.assertEqual((None, "times_not_shown", "not_open_yet"), self.check("2030-06-10", {"2030-01-11": ["19:00"]}, plan))

    def test_the_times_an_older_page_lists_are_no_seats(self):
        page = '<select name="reservation[start_at_epoch]"><option value="1">19:00</option></select>'
        shop = tablecheck.TableCheckCatalog(web_fetch_fn=lambda url, timeout=25.0: page,
                                            grid_fn=lambda payload, timeout=25.0: {"availability_grid": {"code": "success", "data": []}})
        args = Namespace(url="https://www.tablecheck.com/ja/shops/shop", date="2099-01-05", time="19:00", people=2, locale="tw", plan_id=None)
        found = tablecheck.booking_check(args, catalog=shop)
        self.assertEqual(([], None), (found["slots"], found["slot_available"]))
        with self.assertRaises(ValueError):
            shop.availability_slots({"id": "shop"}, "2099-01-05", 2)

    def test_nothing_is_claimed_without_proof(self):
        unconfirmed = (None, "times_not_shown", None)
        self.assertEqual(unconfirmed, self.check("2030-06-10", {}))
        self.assertEqual(unconfirmed, self.check("2030-03-31", {"2030-03-30": ["19:00"]}))
        self.assertEqual(unconfirmed, self.check("2030-03-10", {"2030-03-10": None, "2030-03-12": ["19:00"]}))  # this day was not read
        self.assertEqual(unconfirmed, self.check("2030-06-10", {"2030-06-12": None, "2030-01-11": ["19:00"]}))  # nor was one beside it


class OmakaseTest(unittest.TestCase):
    PAGE = "<dl><dt>現在の予約受付期間</dt>\n<dd>2030年1月11日(月)まで</dd></dl>"

    def state(self, day, page=PAGE):
        with patch.object(omakase, "_fetch", return_value=page) as read:
            found = omakase.OmakaseCatalog().seat_state({"url": "https://omakase.in/en/r/ab123456"}, day, 2, "en", "19:00")
        self.assertEqual("https://omakase.in/r/ab123456", read.call_args.args[0])
        return found

    def test_the_page_names_its_last_day_on_sale(self):
        self.assertEqual("not_open_yet", self.state("2030-01-12"))
        # Its seats need a login, so a day on sale stays unconfirmed.
        self.assertIsNone(self.state("2030-01-11"))
        self.assertIsNone(self.state("2030-01-12", "<p>changed</p>"))


if __name__ == "__main__":
    unittest.main()
