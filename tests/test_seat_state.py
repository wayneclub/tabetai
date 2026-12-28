"""Why a platform lists no seats at a time, judged by the days around it."""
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
        self.assertIsNone(self.reason("2030-06-10", set(), today=TODAY))

    def test_a_near_day_is_never_called_unsold(self):
        self.assertIsNone(self.reason("2030-01-09", set(), today=TODAY))

    def test_a_calendar_that_proves_the_sale_saves_the_early_days(self):
        self.assertEqual("not_open_yet", self.reason("2030-06-10", set(), selling=True))
        self.assertTrue(all(day > "2030-06-01" for day in self.asked))


class IkyuTest(unittest.TestCase):
    def state(self, day, times, time="19:00"):
        shop = ikyu.IkyuCatalog()
        with patch.object(shop, "availability_slots", lambda venue, near, people, locale="tw": times.get(near, [])), \
                patch.object(ikyu, "today_in_japan", return_value=TODAY):
            return shop.seat_state({"url": "https://restaurant.ikyu.com/100001/"}, day, 2, "tw", time)

    def test_states(self):
        self.assertEqual("open", self.state("2030-03-10", {"2030-03-10": ["19:00"]}))
        self.assertIsNone(self.state("2030-03-10", {"2030-03-10": ["18:30"]}))  # near that time, but not at it
        self.assertEqual("sold_out", self.state("2030-03-10", {"2030-03-10": ["12:00"], "2030-03-11": ["18:00"]}))
        self.assertEqual("not_open_yet", self.state("2030-06-10", {"2030-01-11": ["19:00"]}))
        # Seats at lunch say nothing about dinner.
        self.assertIsNone(self.state("2030-03-10", {"2030-03-11": ["12:00"], "2030-01-11": ["12:00"]}))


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

    def test_a_grid_that_failed_is_not_an_empty_one(self):
        with self.assertRaises(OSError):
            self.state("2030-03-10", None)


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
