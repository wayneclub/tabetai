"""Plain-HTTP booking pre-check: parsers only, fictional fixtures.

Never submits, changes, or cancels a real reservation.
"""
import unittest
from unittest.mock import patch

from tabetai.providers.adapters import booking


class VacancySlotsTest(unittest.TestCase):
    def test_slots_sorted_with_form_urls(self):
        payload = {"selection": {
            "1": {"time": "19:00", "url": "/tw/booking/form_course/new?member=2&plan=none&rcd=99999999&visit_date=20270101&visit_time=1900"},
            "0": {"time": "18:00", "url": "/tw/booking/form_course/new?member=2&plan=none&rcd=99999999&visit_date=20270101&visit_time=1800"},
            "2": {"time": None, "url": None},
        }}
        with patch.object(booking, "_calendar", return_value=payload) as cal:
            slots = booking.vacancy_slots("99999999", "2027-01-01", 2)
        self.assertEqual([s["time"] for s in slots], ["18:00", "19:00"])
        self.assertTrue(slots[0]["form_url"].startswith(
            "https://tabelog.com/tw/booking/form_course/new?"))
        params = cal.call_args[0][2]
        self.assertEqual(params["svd"], "20270101")
        self.assertEqual(params["seat_only"], "true")

    def test_plan_id_drops_seat_only(self):
        with patch.object(booking, "_calendar", return_value={"selection": {}}) as cal:
            booking.vacancy_slots("99999999", "2027-01-01", 2, plan_id="111")
        self.assertNotIn("seat_only", cal.call_args[0][2])


class FormParseTest(unittest.TestCase):
    PAGE = """
    <p>在以下時間前取消無需支付取消費用:</p>
    <p>僅預訂座位: 2027-01-01 上午05:59(JST)</p>
    <a href="https://tabelog.com/tw/booking/form_mail_auth_entries/new?baby_member=0&amp;member=2&amp;plan_id=SEAT_ONLY&amp;rcd=99999999">seat</a>
    <a href="https://tabelog.com/tw/booking/form_mail_auth_entries/new?baby_member=0&amp;member=2&amp;plan_id=123456789&amp;rcd=99999999">course</a>
    """

    def test_parse(self):
        out = booking.parse_form_course(self.PAGE)
        self.assertTrue(out["seat_only_offered"])
        self.assertEqual(out["free_cancellation_deadline"], "2027-01-01 05:59 JST")
        self.assertEqual([p["plan_id"] for p in out["plans"]],
                         ["SEAT_ONLY", "123456789"])

    def test_no_deadline_invented(self):
        out = booking.parse_form_course("<p>nothing here</p>")
        self.assertIsNone(out["free_cancellation_deadline"])
        self.assertFalse(out["seat_only_offered"])


class HostGuardTest(unittest.TestCase):
    def test_non_tabelog_rejected(self):
        with self.assertRaises(ValueError):
            booking._get("https://example.com/tw/booking/")


if __name__ == "__main__":
    unittest.main()
