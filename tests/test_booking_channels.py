"""How a place takes guests: online, by phone, or only in the queue."""
from argparse import Namespace
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.integration import booking_compare
from tabetai.domain.booking_steps import to_confirm
from tabetai.domain.signals.offers import _online_booking, walk_in_only
from tabetai.providers.adapters import booking, tabelog
from tabetai.providers.adapters.hotpepper import HotPepperCatalog

URL = "https://tabelog.com/tw/tokyo/A1301/A130101/13000001/"


class Policy(unittest.TestCase):
    def test_only_a_policy_that_opens_with_a_refusal_means_queueing(self):
        for policy, queue in {
            "無法預約": True, "予約不可": True, "予約不可 整理券を配布": True, "Reservations not accepted": True,
            "可以預訂 ※此套餐僅接受電話預約，網路上不接受預約": False, "予約可 ランチは予約不可": False,
            "無法預約 晚餐可以預訂": False, "ネット予約不可": False, "僅限預約": False, "": False,
        }.items():
            self.assertIs(walk_in_only({"reservation_policy": policy}), queue, policy)

    def test_accepting_reservations_is_not_an_online_booking(self):
        policy = "可以預訂 ※此套餐網路上不接受預約"
        self.assertIsNone(_online_booking({"reservation_policy": "可以預訂", "online_booking": None}))
        self.assertIs(_online_booking({"reservation_policy": policy, "online_booking": True}), True)


class EmptyCalendar(unittest.TestCase):
    def check(self, page, slots=(), dates=()):
        args = Namespace(url=URL, date="2027-01-15", time="19:00", people=2)
        with patch.object(booking, "vacancy_slots", return_value=list(slots)), \
                patch.object(booking, "vacancy_dates", return_value=list(dates)), \
                patch.object(tabelog, "detail", return_value=page) as detail:
            return booking.booking_check(args), detail.call_count

    def test_a_place_without_online_seats_is_not_full(self):
        for page, reason, steps in (
            ({"reservation_policy": "無法預約", "online_booking": False}, "walk_in_only", ["walk_in"]),
            ({"reservation_policy": "可以預訂", "online_booking": None}, "online_booking_closed", ["phone"]),
        ):
            found, _ = self.check(page)
            self.assertEqual((found["availability_status"], found["slot_available"]), ("unsupported", None))
            self.assertEqual((found["reason"], to_confirm(found)), (reason, steps))

    def test_a_full_place_stays_full_and_open_days_need_no_page(self):
        page = {"reservation_policy": "可以預訂", "online_booking": True}
        self.assertIs(self.check(page)[0]["slot_available"], False)
        found, reads = self.check(page, dates=[{"date": "2027-01-16", "available": True}])
        self.assertEqual((found["slot_available"], reads), (False, 0))


class Phone(unittest.TestCase):
    PAGE = '<p class="telephoneNumber">092-000-0000</p>'

    def compare(self, other_phone, web):
        venue = {"name": "見本 本店", "address": "福岡県福岡市博多区見本1-2-3", "url": URL, "reservation_policy": "可以預訂",
                 "geo": {"lat": 33.59, "lng": 130.41}}
        shop = "https://www.hotpepper.jp/strJ000000001/"
        lead, hot = Mock(spec=["detail"]), HotPepperCatalog(web_fetch_fn=web)
        lead.detail.return_value = {**venue, "telephone": other_phone}
        closed = {"reason": "online_booking_closed", "to_confirm": ["phone"], "availability_status": "unsupported",
                  "slots": [], "telephone_url": shop + "tel/"}
        matched = {**venue, "url": shop, "id": "J000000001"}
        with patch.object(booking_compare, "_find_match", return_value=matched):
            return booking_compare.compare_booking(
                Namespace(url=URL, date="2027-01-15", time="19:00", people=2),
                providers={"tabelog": (lead, lambda a: {"slots": []}), "hotpepper": (hot, lambda a: dict(closed))},
            )["providers"]["hotpepper"]

    def test_a_number_any_platform_gave_costs_no_request(self):
        web = Mock(return_value=self.PAGE)
        self.assertEqual(self.compare("092-111-1111", web)["telephone"], "092-111-1111")
        web.assert_not_called()

    def test_without_one_the_phone_page_is_read_once(self):
        web = Mock(return_value=self.PAGE)
        self.assertEqual(self.compare(None, web)["telephone"], "092-000-0000")
        web.assert_called_once()
        found = self.compare(None, Mock(side_effect=OSError("down")))
        self.assertTrue(found["telephone_url"].endswith("/tel/"))
        self.assertNotIn("telephone", found)


if __name__ == "__main__":
    unittest.main()
