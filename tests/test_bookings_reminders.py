"""Local bookings, day-before + points-expiry reminders, large party.

All data fictional. Wayne approved 2026-12-22: day-before proactive
reminder, local (never uploaded) booking list, 9+ people is feedback
(not a hard limit), proactive V-point expiry reminder.
"""
import argparse
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.application.workspace import bookings
from tabetai.domain.values import large_party_feedback
from tabetai.providers.points import expiry_alerts

TODAY = date(2027, 1, 4)  # fictional "today" (Japan time)


def ns(path, cmd, **kw):
    base = dict(file=path, bookings_cmd=cmd, booking_json=None, name=None,
                url=None, date=None, time=None, people=None,
                booking_number=None, status=None, upcoming=False,
                within_days=0, mark=False, include_sent=False, index=None)
    base.update(kw)
    return argparse.Namespace(**base)


class BookingsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "tabetai-bookings.json")

    def tearDown(self):
        self.dir.cleanup()

    def add(self, **kw):
        kw.setdefault("name", "Example Sushi Ginza")
        kw.setdefault("date", "2027-01-05")
        kw.setdefault("time", "19:00")
        kw.setdefault("people", 2)
        kw.setdefault("booking_number", "EXAMPLE123")
        return bookings(ns(self.path, "add", **kw), today=TODAY)

    def test_add_list_and_day_before_reminder_due(self):
        out = self.add()
        self.assertIn("added", out)
        self.assertTrue(out["added"]["reminder"]["day_before"])
        self.assertEqual(out["added"]["reminder"]["remind_on_jst"], "2027-01-04")
        self.assertTrue(out["added"]["reminder"]["due"])
        due = bookings(ns(self.path, "reminders"), today=TODAY)
        self.assertEqual(due["count"], 1)
        # Marking sent stops repeats; include-sent still shows it.
        bookings(ns(self.path, "reminders", mark=True), today=TODAY)
        self.assertEqual(bookings(ns(self.path, "reminders"), today=TODAY)["count"], 0)
        self.assertEqual(bookings(ns(self.path, "reminders", include_sent=True),
                                  today=TODAY)["count"], 1)

    def test_future_booking_reminder_scheduled_ahead(self):
        self.add(date="2027-01-10")
        self.assertEqual(bookings(ns(self.path, "reminders"), today=TODAY)["count"], 0)
        ahead = bookings(ns(self.path, "reminders", within_days=7), today=TODAY)
        self.assertEqual(ahead["count"], 1)
        self.assertFalse(ahead["reminders"][0]["reminder"]["due_now"])
        self.assertEqual(ahead["reminders"][0]["reminder"]["remind_on_jst"],
                         "2027-01-09")

    def test_add_from_booking_json_and_dedupe(self):
        src = os.path.join(self.dir.name, "booking.json")
        with open(src, "w", encoding="utf-8") as f:
            json.dump({"name": "Example Sushi Ginza",
                       "datetime": "2027-01-05 19:00",
                       "party_seat": "2 people", "booking_number": "EXAMPLE123",
                       "phone": "03-0000-0000"}, f)
        bookings(ns(self.path, "add", booking_json=src), today=TODAY)
        out = bookings(ns(self.path, "add", booking_json=src), today=TODAY)
        self.assertIn("updated", out)  # same number: no duplicate record
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["updated"]["people"], 2)

    def test_update_resets_reminder_and_cancel_stops_it(self):
        self.add()
        bookings(ns(self.path, "reminders", mark=True), today=TODAY)
        out = bookings(ns(self.path, "update", booking_number="EXAMPLE123",
                          date="2027-01-06"), today=TODAY)
        self.assertIsNone(out["updated"]["reminder"]["sent_on"])
        bookings(ns(self.path, "update", booking_number="EXAMPLE123",
                    status="cancelled"), today=TODAY)
        self.assertEqual(bookings(ns(self.path, "reminders", within_days=30),
                                  today=TODAY)["count"], 0)
        self.assertEqual(bookings(ns(self.path, "list", upcoming=True),
                                  today=TODAY)["count"], 0)

    def test_calendar_fields_local_only_no_event_id(self):
        # Device-calendar creation state is kept in the local record;
        # the session-only device event_id is never persisted.
        src = os.path.join(self.dir.name, "booking.json")
        with open(src, "w", encoding="utf-8") as f:
            json.dump({"name": "Example Sushi Ginza",
                       "datetime": "2027-01-05 19:00",
                       "booking_number": "EXAMPLE123",
                       "calendar_added": True, "calendar_source": "device",
                       "calendar_name": "Example Calendar",
                       "calendar_id": "example-cal-1",
                       "event_id": "session-only-id"}, f)
        out = bookings(ns(self.path, "add", booking_json=src), today=TODAY)
        rec = out["added"]
        self.assertTrue(rec["calendar_added"])
        self.assertEqual(rec["calendar_source"], "device")
        self.assertEqual(rec["calendar_name"], "Example Calendar")
        self.assertEqual(rec["calendar_id"], "example-cal-1")
        self.assertNotIn("event_id", rec)
        with open(self.path, encoding="utf-8") as f:
            self.assertNotIn("session-only-id", f.read())
        # Re-adding the same booking keeps calendar state (dedupe:
        # no second event, state not lost).
        with open(src, "w", encoding="utf-8") as f:
            json.dump({"name": "Example Sushi Ginza",
                       "datetime": "2027-01-05 19:00",
                       "booking_number": "EXAMPLE123"}, f)
        out = bookings(ns(self.path, "add", booking_json=src), today=TODAY)
        self.assertTrue(out["updated"]["calendar_added"])
        self.assertEqual(out["count"], 1)
        # .ics fallback never counts as added.
        out = bookings(ns(self.path, "update", booking_number="EXAMPLE123",
                          booking_json=src), today=TODAY)
        self.assertTrue(out["updated"]["calendar_added"])

    def test_non_device_source_not_calendar_added(self):
        src = os.path.join(self.dir.name, "booking.json")
        with open(src, "w", encoding="utf-8") as f:
            json.dump({"name": "Example Sushi Ginza",
                       "datetime": "2027-01-05 19:00",
                       "booking_number": "EXAMPLE123",
                       "calendar_added": True, "calendar_source": "ics"}, f)
        out = bookings(ns(self.path, "add", booking_json=src), today=TODAY)
        self.assertFalse(out["added"]["calendar_added"])
        self.assertIsNone(out["added"]["calendar_source"])

    def test_remove_and_validation(self):
        self.add()
        out = bookings(ns(self.path, "remove", booking_number="EXAMPLE123"),
                       today=TODAY)
        self.assertEqual(out["count"], 0)
        with self.assertRaises(ValueError):
            bookings(ns(self.path, "add", name="X", date="2027-02-30"),
                     today=TODAY)


class PointsExpiryTest(unittest.TestCase):
    def test_soon_urgent_ok_and_zero_balance(self):
        r = expiry_alerts({"balance": 500, "expiry": "2027-01-20",
                           "limited_balance": 100,
                           "limited_expiry": "2027-01-08"}, TODAY)
        self.assertTrue(r["remind"])
        self.assertEqual([a["level"] for a in r["alerts"]], ["soon", "urgent"])
        self.assertEqual(r["alerts"][0]["remind_from"], "2026-12-21")
        r = expiry_alerts({"balance": 0, "expiry": "2027-01-05",
                           "limited_balance": None,
                           "limited_expiry": None}, TODAY)
        self.assertFalse(r["remind"])
        self.assertEqual(r["alerts"][1]["level"], "unknown")


class LargePartyTest(unittest.TestCase):
    def test_nine_plus_is_feedback_not_a_hard_limit(self):
        self.assertIsNone(large_party_feedback(8, []))
        no_slots = large_party_feedback(9, [])
        self.assertIsNone(no_slots["platform_cap"])
        self.assertTrue(no_slots["cap_is_per_restaurant"])
        self.assertIn("suggest_phone", no_slots["action"])
        with_slots = large_party_feedback(12, [{"time": "19:00"}])
        self.assertTrue(with_slots["recommend_phone_first"])
        self.assertEqual(with_slots["action"],
                         "recommend_phone_first_online_slots_available")


if __name__ == "__main__":
    unittest.main()
