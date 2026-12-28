"""A watch on one platform must see its seats, and wait for a day that is not on sale yet."""

import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.workspace.waitlist import _compared
from tabetai.cli import main

HOTPEPPER = "https://www.hotpepper.jp/strJ000000001/"
TABELOG = "https://tabelog.com/tokyo/A1301/A130101/13000001/"
FORM = "https://www.hotpepper.jp/strJ000000001/yoyaku/reserve/20990115_1900/"


class OnePlatformTest(TestCase):
    def check(self, url, day="2099-01-15", **answer):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {"TABETAI_CACHE_DIR": tmp}), \
                patch("tabetai.providers.adapters.hotpepper.booking_check", return_value=answer), \
                patch("tabetai.providers.adapters.booking.booking_check", return_value=answer):
            path = str(Path(tmp, "w.json"))
            for command in (["add", "--name", "見本亭", "--url", url, "--date", day, "--time", "19:00"], ["check"]):
                out = io.StringIO()
                with redirect_stdout(out):
                    main(["waitlist", "--file", path, *command])
            return json.loads(out.getvalue())["results"][0]

    def seen(self, url=HOTPEPPER, **answer):
        return self.check(url, **{"date": "2099-01-15", "people": 2, "time": "19:00", "slots": [], "slot_available": None, **answer})

    def test_a_hot_pepper_seat_is_seen(self):
        row = self.seen(availability_status="available", slot_available=True, slots=[{"time": "19:00"}], form_url=FORM)
        self.assertEqual((row["available"], row["action"], row["booking_url"]), (True, "book_immediately_then_notify", FORM))

    def test_a_course_only_seat_asks_first(self):
        row = self.seen(TABELOG, slot_available=True, slots=[{"time": "19:00"}], course_required=True)
        self.assertEqual((row["available"], row["action"]), (True, "ask_user_to_choose_course"))

    def test_a_day_not_on_sale_is_neither_full_nor_unknown(self):
        row = self.seen(availability_status="not_open_yet", open_until="2098-12-31")
        self.assertEqual((row["available"], row["availability_status"], row["open_until"], row["action"]),
                         (False, "not_open_yet", "2098-12-31", "wait_for_opening"))

    def test_a_day_not_on_sale_may_have_no_known_last_day(self):
        row = self.seen(TABELOG, availability_status="not_open_yet")
        self.assertEqual((row["availability_status"], row["action"]), ("not_open_yet", "wait_for_opening"))
        self.assertNotIn("open_until", row)

    def test_full_and_unknown_keep_the_watch(self):
        for answer, status in (({"slot_available": False}, "unavailable"), ({"slots": [{"time": "20:00"}], "slot_available": False}, "unavailable"),
                               ({"availability_status": "date_only"}, "unknown"), ({"availability_status": "unsupported"}, "unknown")):
            row = self.seen(**answer)
            self.assertEqual((row["available"], row["availability_status"], row["action"]), (False, status, "keep_watching"), answer)

    def test_a_request_needs_the_users_word(self):
        row = self.seen(availability_status="request_only")
        self.assertEqual((row["available"], row["action"]), (False, "ask_user_to_send_request"))


    def test_a_refusal_is_not_worked_around_through_the_list(self):
        from tabetai.providers.transport.errors import status_error

        def run(error):
            with TemporaryDirectory() as tmp, patch.dict("os.environ", {"TABETAI_CACHE_DIR": tmp}), \
                    patch("tabetai.providers.adapters.booking.booking_check", side_effect=error), \
                    patch("tabetai.providers.adapters.tabelog.search", return_value={"results": []}) as listed, \
                    patch("tabetai.providers.adapters.tabelog.TabelogCatalog.availability_slots", return_value=[]), \
                    redirect_stdout(io.StringIO()):
                path = str(Path(tmp, "w.json"))
                main(["waitlist", "--file", path, "add", "--name", "見本亭", "--url", TABELOG, "--date", "2099-01-15", "--time", "19:00"])
                main(["waitlist", "--file", path, "check"])
                return listed.called
        self.assertFalse(run(status_error("", 403, "no", None)))
        self.assertTrue(run(OSError("slow")))


class AllPlatformsTest(TestCase):
    def seen(self, providers, **found):
        return _compared({"providers": providers, "available_providers": [], **found}, {"url": TABELOG})

    def test_every_platform_waits_for_its_own_opening(self):
        closed = {"status": "ok", "seats": {"state": "not_open_yet"}}
        full = {"status": "ok", "seats": {"state": "unavailable"}}
        row = self.seen({"tabelog": closed, "hotpepper": closed}, not_open_yet={"tabelog": "2098-11-30", "hotpepper": "2098-12-31"})
        self.assertEqual((row["availability_status"], row["open_until"]), ("not_open_yet", "2098-12-31"))
        self.assertNotIn("unchecked_providers", row)
        row = self.seen({"tabelog": closed, "hotpepper": closed}, not_open_yet={"tabelog": None, "hotpepper": "2098-12-31"})
        self.assertEqual((row["availability_status"], row["open_until"]), ("not_open_yet", "2098-12-31"))
        row = self.seen({"tabelog": full, "hotpepper": closed}, not_open_yet={"hotpepper": "2098-12-31"})
        self.assertEqual((row["availability_status"], row["not_open_yet"]), ("unavailable", {"hotpepper": "2098-12-31"}))

    def test_a_request_on_any_platform_is_offered(self):
        row = self.seen({"tabelog": {"status": "ok", "seats": {"state": "not_checked"}}},
                        choices=[{"provider": "tabelog", "request": True, "form_url": FORM}])
        self.assertEqual((row["request"], row["booking_url"]), (True, FORM))
