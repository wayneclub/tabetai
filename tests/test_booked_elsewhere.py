"""After a booking on any platform: which platform holds it, and whether the restaurant has accepted it."""

import argparse
import io
import json
import sys
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.workspace import bookings
from tabetai.cli import main
from tabetai.presentation.muse.receipt import render_success_card

TODAY = date(2027, 1, 18)
VISIT = {"name": "見本亭", "date": "2027-01-19", "time": "19:00", "people": 2, "booking_number": "77"}
HOTPEPPER = "https://www.hotpepper.jp/strJ000000001/"
CARD = {"name": "見本亭", "datetime": "2027-01-19 19:00", "party_size": 2, "visit_time": "19:00", "v_points_earn_eligible": True}


def card(lang="zh-TW", **fields):
    return render_success_card(argparse.Namespace(lang=lang), {**CARD, **fields})


class CardTest(TestCase):
    def test_a_request_is_not_shown_as_booked(self):
        for lang, booked, asked in (("zh-TW", "已確認", "等店家確認"), ("en", ">Confirmed<", "waiting for the restaurant"),
                                    ("ja", "予約確定", "お店の確認待ち"), ("ko", "예약 확정", "매장 확인 대기"), ("zh-CN", "已确认", "等店家确认")):
            page = card(lang, status="requested")
            self.assertNotIn(booked, page)
            self.assertIn(asked, page)
            self.assertIn(booked, card(lang))

    def test_points_belong_to_tabelog(self):
        self.assertIn("100", card(provider="tabelog"))
        self.assertNotIn("V 點", card(provider="hotpepper"))
        self.assertNotIn("V 點", card(provider="ikyu", v_points_earned=100))


class RecordTest(TestCase):
    def setUp(self):
        self.dir = TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = str(Path(self.dir.name, "all.json"))

    def run_cmd(self, cmd, source=None, **options):
        booking = None
        if source:
            booking = Path(self.dir.name, "b.json")
            booking.write_text(json.dumps(source), encoding="utf-8")
        return bookings(argparse.Namespace(file=self.path, bookings_cmd=cmd, booking_json=booking, **options), today=TODAY)

    def test_two_platforms_may_use_one_number(self):
        self.run_cmd("add", {**VISIT, "provider": "tabelog"})
        self.run_cmd("add", {**VISIT, "name": "別の店", "provider": "hotpepper"})
        self.assertEqual(self.run_cmd("list")["count"], 2)

    def test_one_visit_booked_twice_keeps_both_so_one_can_be_cancelled(self):
        self.run_cmd("add", {**VISIT, "provider": "tabelog"})
        self.run_cmd("add", {**VISIT, "booking_number": "88", "provider": "opentable"})
        self.assertEqual(self.run_cmd("list")["count"], 2)
        self.run_cmd("add", {**VISIT, "provider": "tabelog", "people": 3})
        self.assertEqual(self.run_cmd("list")["count"], 2)

    def test_a_request_waits_for_an_answer_and_then_gets_its_reminder(self):
        self.run_cmd("add", {**VISIT, "provider": "hotpepper", "status": "requested"})
        self.assertEqual(self.run_cmd("list", upcoming=True)["count"], 1)  # a second booking would clash
        due = self.run_cmd("reminders")
        self.assertEqual((due["count"], [row["name"] for row in due["waiting"]]), (0, ["見本亭"]))
        self.run_cmd("update", booking_number="77", status="confirmed")
        due = self.run_cmd("reminders")
        self.assertEqual((due["count"], due["waiting"]), (1, []))

    def test_a_move_to_another_platform_does_not_keep_the_old_one(self):
        self.run_cmd("add", {**VISIT, "provider": "opentable", "provider_id": "opentable:1"})
        entry = self.run_cmd("update", {"url": HOTPEPPER, "booking_number": "88"}, booking_number="77")["updated"]
        self.assertEqual((entry["provider"], entry["provider_id"]), (None, None))


class CommandTest(TestCase):
    def run_main(self, booking, *argv):
        out = io.StringIO()
        with TemporaryDirectory() as tmp:
            path, page = Path(tmp, "b.json"), Path(tmp, "card.html")
            path.write_text(json.dumps(booking), encoding="utf-8")
            with redirect_stdout(out):
                if argv:
                    main(["bookings", "--file", str(Path(tmp, "all.json")), "add", "--booking-json", str(path)])
                    return json.loads(out.getvalue())
                main(["success-card", "--booking-json", str(path), "--out", str(page), "--lang", "zh-TW"])
            return page.read_text(encoding="utf-8")

    def test_the_card_names_the_platform_that_holds_the_booking(self):
        self.assertRegex(self.run_main({**CARD, "url": HOTPEPPER}), r"平台</span></span><b[^>]*>.*?<span>Hot Pepper<")
        self.assertRegex(self.run_main({**CARD, "provider": "opentable"}), r"平台</span></span><b[^>]*>.*?<span>OpenTable<")
        self.assertRegex(self.run_main({**CARD, "provider": "official_site"}), r"平台</span></span><b[^>]*><span[^>]*><span>餐廳官網<")
        self.assertNotIn("V 點", self.run_main({**CARD, "url": HOTPEPPER}))
        self.assertNotIn("訂位平台", self.run_main({**CARD, "url": "https://example.com/"}))

    def test_the_record_learns_the_platform_from_its_page(self):
        self.assertEqual(self.run_main({**VISIT, "url": HOTPEPPER}, "add")["added"]["provider"], "hotpepper")
        self.assertIsNone(self.run_main({**VISIT, "url": "https://example.com/"}, "add")["added"]["provider"])
