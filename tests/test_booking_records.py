"""Each booking stays its own record: which one a command touches, and what a repeat may change."""

import io
import json
import os
import subprocess
import sys
from argparse import Namespace
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.workspace import bookings
from tabetai.cli import main

TODAY = date(2027, 1, 18)
VISIT = {"name": "見本亭", "date": "2027-01-19", "time": "19:00", "people": 2,
         "provider": "tabelog", "booking_number": "77"}


class Records(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "all.json"

    def run_cmd(self, cmd, source=None, **options):
        booking = None
        if source is not None:
            booking = self.folder / "b.json"
            booking.write_text(json.dumps(source), encoding="utf-8")
        return bookings(Namespace(file=str(self.path), bookings_cmd=cmd, booking_json=booking, **options), today=TODAY)

    def add(self, **fields):
        return self.run_cmd("add", {**VISIT, **fields})

    def rows(self):
        return self.run_cmd("list")["bookings"]

    def numbers(self):
        return [row["booking_number"] for row in self.rows()]


class IdentityTest(Records):
    def test_two_numbers_for_one_slot_are_two_bookings(self):
        self.add()
        self.assertIn("added", self.add(booking_number="78"))
        self.assertEqual(self.numbers(), ["77", "78"])

    def test_one_number_on_two_accounts_is_two_bookings(self):
        self.add(account="mine")
        self.add(account="partner")
        self.assertEqual([row["account"] for row in self.rows()], ["mine", "partner"])

    def test_the_same_receipt_twice_is_one_booking(self):
        first = self.add()["added"]
        again = self.add()["updated"]
        self.assertEqual((again["record_id"], len(self.rows())), (first["record_id"], 1))

    def test_a_receipt_without_a_number_never_replaces_a_numbered_one(self):
        first = self.add()["added"]
        second = self.add(booking_number=None)
        self.assertEqual(self.numbers(), ["77", None])
        self.assertEqual(second["possible_duplicates"], [first["record_id"]])

    def test_the_same_request_without_a_number_twice_is_one_booking(self):
        self.add(booking_number=None, status="requested")
        self.add(booking_number=None, status="requested")
        self.assertEqual(self.numbers(), [None])

    def test_an_unknown_platform_is_kept_apart_and_reported(self):
        first = self.add(provider=None)["added"]
        second = self.add()
        self.assertEqual(second["possible_duplicates"], [first["record_id"]])
        self.assertEqual(len(self.rows()), 2)

    def test_a_number_read_as_an_integer_is_the_same_number(self):
        self.add(booking_number=77)
        self.assertIn("updated", self.add())


class ReplayTest(Records):
    def test_an_old_receipt_does_not_reopen_a_cancelled_booking(self):
        self.add(status="confirmed")
        self.run_cmd("update", booking_number="77", status="cancelled")
        self.assertEqual(self.add(status="confirmed")["updated"]["status"], "cancelled")

    def test_an_accepted_request_is_confirmed_by_its_receipt(self):
        self.add(status="requested")
        self.assertEqual(self.add(status="confirmed")["updated"]["status"], "confirmed")

    def test_a_shorter_receipt_keeps_what_was_known_and_the_sent_reminder(self):
        self.add(phone="03-0000-0000", reminder_day_before=True)
        self.run_cmd("reminders", mark=True)
        again = self.add()["updated"]
        self.assertEqual((again["phone"], again["reminder"]["sent_on"]), ("03-0000-0000", "2027-01-18"))

    def test_an_old_receipt_does_not_undo_a_change_and_says_what_differs(self):
        shown = self.add()["added"]
        self.run_cmd("update", id=shown["record_id"], date="2027-01-21")
        again = self.add(phone="03-0000-0000")
        self.assertEqual((again["updated"]["date"], again["updated"]["phone"]), ("2027-01-21", "03-0000-0000"))
        self.assertEqual(again["not_changed"], ["date"])

    def test_a_replaced_number_is_not_added_again(self):
        self.add()
        self.run_cmd("update", {"booking_number": "90", "datetime": "2027-01-20 18:30"}, booking_number="77")
        self.assertIn("unchanged", self.add())
        (row,) = self.rows()
        self.assertEqual((row["booking_number"], row["date"], row["time"]), ("90", "2027-01-20", "18:30"))

    def test_a_change_cannot_take_the_number_of_another_booking(self):
        self.add()
        self.add(booking_number="78")
        with self.assertRaisesRegex(ValueError, "nothing changed"):
            self.run_cmd("update", {"booking_number": "78"}, booking_number="77")
        self.assertEqual(self.numbers(), ["77", "78"])


class SelectionTest(Records):
    def test_receipt_cannot_override_the_selected_record_or_version(self):
        row = self.add()["added"]
        before = self.path.read_bytes()
        for source in ({"record_id":"other"}, {"version":row["version"] + 1}):
            with self.assertRaises(ValueError):
                self.run_cmd("update", {**source, "status":"cancelled"}, id=row["record_id"])
            self.assertEqual(self.path.read_bytes(), before)

    def test_an_id_selects_one_record_and_leaves_the_others_alone(self):
        self.add()
        second = self.add(booking_number="78")["added"]
        before = self.rows()[0]
        self.run_cmd("update", id=second["record_id"], status="cancelled")
        self.assertEqual(self.rows()[0], before)
        self.assertEqual(self.rows()[1]["status"], "cancelled")

    def test_a_record_changed_since_it_was_shown_is_left_alone(self):
        shown = self.add()["added"]
        self.run_cmd("update", id=shown["record_id"], people=3)
        for cmd, options in (("update", {"status": "cancelled"}), ("remove", {})):
            with self.assertRaisesRegex(ValueError, "changed since"):
                self.run_cmd(cmd, id=shown["record_id"], version=shown["version"], **options)
        self.assertEqual([(row["people"], row["status"]) for row in self.rows()], [(3, "confirmed")])

    def test_a_sent_reminder_does_not_make_a_shown_record_stale(self):
        shown = self.add()["added"]
        self.run_cmd("reminders", mark=True)
        self.run_cmd("update", id=shown["record_id"], version=shown["version"], people=3)
        self.assertEqual(self.rows()[0]["people"], 3)

    def test_a_list_position_changes_nothing_and_names_the_record(self):
        shown = self.add()["added"]
        for cmd in ("update", "remove"):
            with self.assertRaisesRegex(ValueError, shown["record_id"]):
                self.run_cmd(cmd, index=1, status="cancelled")
        self.assertEqual(self.rows()[0]["status"], "confirmed")

    def test_a_reminder_is_marked_for_the_records_named(self):
        self.add()
        second = self.add(booking_number="78")["added"]
        self.run_cmd("reminders", mark=True, ids=[second["record_id"]])
        self.assertEqual([row["booking_number"] for row in self.run_cmd("reminders")["reminders"]], ["77"])
        with self.assertRaisesRegex(ValueError, "no booking"):
            self.run_cmd("reminders", mark=True, ids=["b-unknown"])


class OldFileTest(Records):
    def old_file(self, *rows):
        base = {**VISIT, "status": "confirmed"}
        base.pop("provider")
        self.path.write_text(json.dumps({"bookings": [{**base, **row} for row in rows]}), encoding="utf-8")

    def test_records_without_ids_keep_one_id_through_reads_and_the_first_save(self):
        self.old_file({}, {}, {"booking_number": "78", "name": "別の店"})
        ids = [row["record_id"] for row in self.rows()]
        self.assertEqual((len(set(ids)), ids), (3, [row["record_id"] for row in self.rows()]))
        self.run_cmd("update", id=ids[2], status="cancelled")
        self.assertEqual([row["record_id"] for row in self.rows()], ids)

    def test_one_of_two_old_copies_can_still_be_cancelled(self):
        self.old_file({}, {})
        wanted = self.rows()[1]["record_id"]
        self.run_cmd("update", id=wanted, status="cancelled")
        self.assertEqual({row["record_id"]: row["status"] for row in self.rows()}[wanted], "cancelled")

    def test_a_check_counts_what_is_unsure_and_writes_nothing(self):
        self.old_file({}, {"provider": "tabelog"}, {"booking_number": "78", "name": "別の店"})
        before = self.path.read_bytes()
        found = self.run_cmd("check")
        self.assertEqual((found["count"], found["without_id"], len(found["possible_duplicates"])), (3, 3, 1))
        self.assertEqual(self.path.read_bytes(), before)


class ConcurrentTest(Records):
    def test_bookings_saved_at_once_are_all_kept(self):
        count = 6
        code = ("import json,sys; from argparse import Namespace as N; from tabetai.application.workspace import bookings\n"
                "sys.stdin.readline()\n"
                "for i in range(5): bookings(N(file=sys.argv[1], bookings_cmd='add', booking_json=None, name='Shop',"
                " date='2027-01-19', booking_number=f'{sys.argv[2]}-{i}'))")
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
        writers = [subprocess.Popen([sys.executable, "-c", code, str(self.path), str(n)], env=env, text=True,
                                    stdin=subprocess.PIPE, stderr=subprocess.PIPE) for n in range(count)]
        for writer in writers:
            writer.stdin.write("\n")
            writer.stdin.flush()
        self.assertEqual([writer.communicate(timeout=30)[1] for writer in writers], [""] * count)
        self.assertEqual(len(self.rows()), count * 5)


class CommandTest(Records):
    PAGE = "https://tabelog.com/tokyo/A1301/A130101/13000001/"

    def main(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            main(["bookings", "--file", str(self.path), *argv])
        return json.loads(out.getvalue())

    def test_a_shown_id_and_version_select_the_record_on_the_command_line(self):
        shown = self.add()["added"]
        self.main("reminders", "--mark", "--id", shown["record_id"])
        done = self.main("update", "--id", shown["record_id"], "--version", "1", "--status", "cancelled")["updated"]
        self.assertEqual((done["status"], done["version"]), ("cancelled", 2))
        self.assertEqual(self.main("check")["count"], 1)
        self.assertEqual(self.main("remove", "--id", shown["record_id"])["count"], 0)

    def test_an_old_record_learns_its_platform_from_its_page_before_it_is_compared(self):
        row = {**VISIT, "status": "confirmed", "url": self.PAGE}
        row.pop("provider")
        self.path.write_text(json.dumps({"bookings": [row]}), encoding="utf-8")
        self.main("update", "--booking-number", "77", "--booking-json", self.receipt(booking_number="90"))
        receipt = self.receipt(**VISIT, url=self.PAGE)
        self.assertIn("unchanged", self.main("add", "--booking-json", receipt))
        self.assertEqual(self.numbers(), ["90"])

    def test_a_change_on_the_same_platform_keeps_the_account_and_another_platform_drops_it(self):
        shown = self.add(account="mine")["added"]
        for page, account in ((self.PAGE, "mine"), ("https://www.hotpepper.jp/strJ000000001/", None)):
            changed = self.main("update", "--id", shown["record_id"], "--booking-json", self.receipt(url=page))
            self.assertEqual(changed["updated"]["account"], account)

    def receipt(self, **fields):
        path = self.folder / "receipt.json"
        path.write_text(json.dumps(fields), encoding="utf-8")
        return str(path)
