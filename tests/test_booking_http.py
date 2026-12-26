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
    <p class="p-booking-calendar-cancel-free__title">在以下時間前取消無需支付取消費用:</p>
    <span class="p-booking-calendar-cancel-free__text">僅預訂座位: 2027-1-2 上午05:59(JST)</span>
    <span class="p-booking-calendar-cancel-free__text">|</span>
    <span class="p-booking-calendar-cancel-free__text">套餐預約: 2027-1-1 上午05:59(JST)</span>
    <a href="https://tabelog.com/tw/booking/form_mail_auth_entries/new?baby_member=0&amp;member=2&amp;plan_id=SEAT_ONLY&amp;rcd=99999999">seat</a>
    <a href="https://tabelog.com/tw/booking/form_mail_auth_entries/new?baby_member=0&amp;member=2&amp;plan_id=123456789&amp;rcd=99999999">course</a>
    """

    def test_parse(self):
        out = booking.parse_form_course(self.PAGE)
        self.assertTrue(out["seat_only_offered"])
        self.assertEqual(out["free_cancellation_deadline"], "2027-01-02 05:59 JST")
        self.assertEqual(out["free_cancellation"],
                         {"seat_only": "2027-01-02 05:59 JST", "course": "2027-01-01 05:59 JST"})
        self.assertEqual(booking.parse_form_course(self.PAGE, course=True)["free_cancellation_deadline"],
                         "2027-01-01 05:59 JST")
        self.assertEqual([p["plan_id"] for p in out["plans"]],
                         ["SEAT_ONLY", "123456789"])

    def test_no_deadline_invented(self):
        out = booking.parse_form_course("<p>nothing here</p>")
        self.assertIsNone(out["free_cancellation_deadline"])
        self.assertIsNone(out["free_cancellation"])
        self.assertFalse(out["seat_only_offered"])

    def test_every_language_writes_the_deadline_its_own_way(self):
        def read(*texts):
            page = "".join(f'<span class="p-booking-calendar-cancel-free__text">{t}</span>' for t in texts)
            return booking.parse_form_course(page)["free_cancellation"]

        day = "2027-01-12 05:59 JST"
        for seat, course in (
            ("僅預訂座位: 即使當天取消也不收取取消費用", "套餐預約: 2027-1-12 上午05:59(JST)"),
            ("仅预订座位: 即使当天取消也无需支付取消费用", "套餐预订: 2027-1-12 上午05:59(JST)"),
            ("Seat reservation: No cancellation fee, even same-day.",
             "Meal plan reservation: January 12, 2027 at 5:59 AM (JST)"),
            ("좌석만 예약: 방문 당일에도 취소 수수료가 없습니다", "코스 예약: 2027.1.12 오전 05:59(JST)"),
            ("การจองที่นั่ง: ไม่มีค่าธรรมเนียมการยกเลิก แม้ยกเลิกในวันเดียวกัน",
             "การจองแพ็กเกจอาหาร: 12 มกราคม 2027 เวลา 5:59 (JST)"),
        ):
            self.assertEqual(read(seat, "|", course), {"seat_only": "no_fee_even_same_day", "course": day}, course)
        self.assertEqual(read("Seat reservation: December 3, 2027 at 5:30 PM (JST)", "|",
                              "Meal plan reservation: December 3, 2027 at 12:00 AM (JST)"),
                         {"seat_only": "2027-12-03 17:30 JST", "course": "2027-12-03 00:00 JST"})
        self.assertIsNone(read("a new wording"))

    def test_one_deadline_covers_every_plan_on_the_form(self):
        title = '<p class="p-booking-calendar-cancel-free__title">2027-1-19 上午05:59(JST)之前免收取消費用</p>'
        plan = '<a href="/tw/booking/form_mail_auth_entries/new?plan_id=%s&rcd=99999999">x</a>'
        day = "2027-01-19 05:59 JST"
        only_courses = booking.parse_form_course(title + plan % "123")
        self.assertEqual(only_courses["free_cancellation"], {"course": day})
        self.assertEqual(only_courses["free_cancellation_deadline"], day)
        self.assertEqual(booking.parse_form_course(title + plan % "SEAT_ONLY" + plan % "123")["free_cancellation"],
                         {"seat_only": day, "course": day})

    def test_the_check_reports_the_deadline_of_what_is_booked(self):
        from argparse import Namespace
        for plan_id, seats, wanted in ((None, True, "2027-01-02 05:59 JST"), ("123456789", True, "2027-01-01 05:59 JST"),
                                       (None, False, "2027-01-01 05:59 JST")):
            def slots(*args, seat_only=True, **_):
                return [{"time": "18:00", "form_url": "https://tabelog.com/x"}] if seats or not seat_only else []
            with patch.object(booking, "vacancy_slots", side_effect=slots), \
                    patch.object(booking, "_get", return_value=(200, None, self.PAGE)):
                found = booking.booking_check(Namespace(id="99999999", url=None, date="2027-01-03", time="18:00",
                                                        people=2, locale="tw", plan_id=plan_id))
            self.assertEqual(found["form"]["free_cancellation_deadline"], wanted)


class HostGuardTest(unittest.TestCase):
    def test_non_tabelog_rejected(self):
        with self.assertRaises(ValueError):
            booking._get("https://example.com/tw/booking/")


if __name__ == "__main__":
    unittest.main()
