"""Pages without tables, and shops that take no booking, say so and what to do next."""
import json
import tempfile
from argparse import Namespace
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from tabetai.application.search.availability import vacancy
from tabetai.application.workspace.waitlist import one_platform, waitlist
from tabetai.cli import _Commands

GOOGLE = "https://www.google.com/maps/search/?api=1&query=x&query_place_id=ChIJQXcl6LarQjQRGUMnQ18F0lE"


class NoSeatsTest(TestCase):
    def test_a_page_without_seats_names_the_next_step(self):
        options = Namespace(url=GOOGLE, provider=None, also="all")
        with self.assertRaises(ValueError) as caught:
            _Commands().check_availability(options)
        self.assertIn("Google Maps shows no seats", caught.exception.payload["error"])
        self.assertIn("booking platform", caught.exception.payload["next_step"])
        with self.assertRaises(ValueError) as caught:  # every platform of its country can be asked, once that is known
            _Commands()._booking_check(options)
        self.assertIn("--area", caught.exception.payload["next_step"])

    def test_a_link_no_platform_owns_is_not_sent_to_the_default_one(self):
        with self.assertRaises(ValueError) as caught:
            _Commands().check_availability(Namespace(url="https://maps.app.goo.gl/abc", provider=None))
        self.assertIn("This link shows no seats", caught.exception.payload["error"])

    def test_a_walk_in_shop_is_not_a_failed_check(self):
        catalog = Mock(supports_direct_lookup=True)
        catalog.detail.return_value = {"name": "K", "reservation_policy": "無法預約"}
        catalog.search.side_effect = OSError("down")
        catalog.availability_slots.return_value = []
        found = vacancy(Namespace(name=None, url="u", id="1", area=None, date="2027-01-08", time="19:00", people=2,
                                  locale="tw", days=7), catalog=catalog)
        self.assertEqual((found["availability_status"], found["availability_reason"]), ("unsupported", "walk_in_only"))
        self.assertEqual(len(found["availability_7d"]), 1)

    def test_a_watch_that_can_never_open_is_ended(self):
        entry = Namespace(url="u", date="2099-01-08", time="19:00", people=2)
        for reason, action in (("walk_in_only", "tell_user_and_remove_watch"), ("online_booking_closed", "keep_watching")):
            checked = {"availability_status": "unsupported", "reason": reason, "slots": [], "date": entry.date, "people": 2}
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder, "w.json")
                path.write_text(json.dumps({"waitlist": [{"name": "K", "url": "u", "date": entry.date, "time": "19:00", "people": 2}]}))
                out = waitlist(Namespace(wait_cmd="check", file=path, locale="tw", index=None),
                               check_availability=lambda _: one_platform("p", checked, entry))
            self.assertEqual(out["results"][0]["action"], action)
