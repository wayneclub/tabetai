"""One slow platform must not hold back the seats of the others."""

import sys
import time
from argparse import Namespace
from pathlib import Path
from threading import Event
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.integration.booking_compare import compare_booking
from tabetai.application.workspace.waitlist import _compared

FACTS = {"name": "見本亭 銀座店", "telephone": "03-0000-1111", "geo": {"lat": 35.67, "lng": 139.76}}


class Shop:
    def __init__(self, name):
        self.url = f"https://{name}.example/1"

    def search(self, query):
        return [{**FACTS, "url": self.url}]

    def detail(self, url, locale="tw"):
        return {**FACTS, "url": self.url}


class PatienceTest(TestCase):
    def setUp(self):
        self.stuck = Event()
        self.addCleanup(self.stuck.set)

    def answer(self, free=True, after=0.0, stuck=False):
        def check(args):
            time.sleep(after)
            if stuck:
                self.stuck.wait(10)
            return {"slot_available": free, "slots": ["19:00"] if free else [], "date": args.date, "people": args.people,
                    "time": args.time, "form_url": "https://form.example/", "form": {}}
        return check

    def compare(self, patience, **checks):
        started = time.monotonic()
        found = compare_booking(
            Namespace(url="https://main.example/1", date="2027-01-19", time="19:00", people=2, locale="tw", area="銀座"),
            providers={name: (Shop(name), check) for name, check in checks.items()}, primary="main", patience=patience)
        return found, time.monotonic() - started

    def test_a_seat_is_not_held_back(self):
        found, took = self.compare((0.2, 5), main=self.answer(), quick=self.answer(), slow=self.answer(stuck=True))
        self.assertEqual([c["provider"] for c in found["choices"]], ["main", "quick"])
        self.assertLess(took, 2)
        slow = found["providers"]["slow"]
        self.assertEqual((slow["status"], slow["state"], slow["slots"]), ("error", "late", []))

    def test_without_a_seat_the_others_get_longer(self):
        found, took = self.compare((0.1, 5), main=self.answer(False), later=self.answer(after=0.4))
        self.assertEqual([c["provider"] for c in found["choices"]], ["later"])
        self.assertLess(took, 2)
        found, took = self.compare((0.1, 0.4), main=self.answer(False), slow=self.answer(stuck=True))
        self.assertEqual((found["choices"], found["providers"]["slow"]["state"]), ([], "late"))
        self.assertLess(took, 2)

    def test_the_asked_platform_is_always_waited_for(self):
        found, _ = self.compare((0.1, 0.2), main=self.answer(after=0.6), quick=self.answer())
        self.assertEqual([c["provider"] for c in found["choices"]], ["main", "quick"])

    def test_a_platform_that_has_the_restaurant_gets_longer(self):
        found, took = self.compare((0.1, 0.1, 3, 3), main=self.answer(), slow=self.answer(after=0.5))
        self.assertEqual([c["provider"] for c in found["choices"]], ["main", "slow"])
        found, _ = self.compare((0.1, 0.1, 0.3, 0.3), main=self.answer(), slow=self.answer(stuck=True))
        slow = found["providers"]["slow"]
        self.assertEqual((slow["state"], slow["url"][:13]), ("late", "https://slow."))  # its page can still be opened

    def test_five_platforms_start_together(self):
        checks = {name: self.answer(after=0.3) for name in ("main", "a", "b", "c", "d")}
        found, took = self.compare((3, 5), **checks)
        self.assertEqual(len(found["choices"]), 5)
        self.assertLess(took, 0.55)

    def test_a_late_platform_is_unchecked_and_never_full(self):
        found, _ = self.compare((0.1, 0.2), main=self.answer(False), slow=self.answer(stuck=True))
        self.assertEqual(_compared(found, {})["unchecked_providers"], {"slow": "late"})
