"""A visit is dated where the restaurant is, not in Japan."""
import argparse
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from tabetai.application.food.memory import Feedback
from tabetai.application.workspace.bookings import bookings
from tabetai.application.workspace.waitlist import waitlist
from tabetai.commands.arguments import parse_args
from tabetai.domain import local_day
from tabetai.providers.registry import zone

# 7 pm on 8 January in California, 10 pm in New York, already noon on the 9th in Japan.
NOW = datetime(2027, 1, 9, 3, tzinfo=timezone.utc)
US = "https://www.opentable.com/r/example"


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


def ns(**values):
    return argparse.Namespace(**values)


class LocalDayTest(unittest.TestCase):
    def setUp(self):
        for place in (patch.object(local_day, "datetime", Clock), patch("datetime.datetime", Clock)):
            place.start()
            self.addCleanup(place.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = str(Path(folder.name, "records.json"))

    def test_the_zone_of_a_saved_place(self):
        for row, expected in (({"url": "https://tabelog.com/tokyo/A1301/A130101/13000001/"}, "Asia/Tokyo"), ({}, "Asia/Tokyo"),
                              ({"url": US, "area": "New York"}, "America/New_York"), ({"url": US}, None),
                              ({"url": US, "address": "1 Example St, San Francisco, CA"}, "America/Los_Angeles"),
                              ({"provider": "naver"}, "Asia/Seoul"), ({"provider": "inline"}, None),
                              ({"provider": "inline", "area": "台北"}, "Asia/Taipei")):
            self.assertEqual(zone(row), expected, row)

    def book(self, **row):
        Path(self.path).write_text(json.dumps({"bookings": [
            {"name": "x", "status": "confirmed", "time": "19:00", "people": 2, "record_id": "b-1", "version": 1, **row}]}))

    def due(self):
        return bookings(ns(file=self.path, bookings_cmd="reminders"), zone=zone)["count"]

    def test_the_reminder_comes_the_day_before_there(self):
        self.book(date="2027-01-10", url=US, address="San Francisco, CA")
        self.assertEqual(self.due(), 0)
        self.book(date="2027-01-09", url=US, address="San Francisco, CA")
        self.assertEqual(self.due(), 1)
        self.book(date="2027-01-08", url=US)  # tonight, though Japan is a day ahead
        self.assertEqual(self.due(), 1)
        self.book(date="2027-01-10")
        self.assertEqual(self.due(), 1)

    def test_a_visit_still_to_come_is_not_asked_about(self):
        store = Feedback(self.path + ".f")
        row = {"name": "Example Sushi", "date": "2027-01-08", "status": "confirmed", "people": 2}
        there = store.eligible([{**row, "url": US}], day_at=lambda x: local_day.today_in(zone(x)))
        self.assertIsNone(there["visit"])
        self.assertIsNotNone(Feedback(self.path + ".g", today=date(2027, 1, 9)).eligible([row])["visit"])

    def test_a_watch_lasts_through_the_evening_there(self):
        Path(self.path).write_text(json.dumps({"waitlist": [{"name": "x", "url": US, "date": "2027-01-08", "status": "watching"}]}))
        found = waitlist(ns(file=self.path, wait_cmd="list"), check_availability=None, zone=zone)
        self.assertEqual(found["waitlist"][0]["status"], "watching")

    def test_tonight_can_be_checked(self):
        self.assertEqual(parse_args(["vacancy", "--url", US, "--date", "2027-01-08", "--time", "20:00"]).date, "2027-01-08")
        with self.assertRaises(SystemExit), patch("sys.stdout"), patch("sys.stderr"):
            parse_args(["vacancy", "--url", "https://tabelog.com/tokyo/A1301/A130101/13000001/", "--date", "2027-01-08"])


if __name__ == "__main__":
    unittest.main()
