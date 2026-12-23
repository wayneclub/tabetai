"""Booking defaults to seat-only (僅訂座位 / 席のみ予約); the card's
recommended course is reference only and is booked only when the user
explicitly wants a course pre-booked (or the restaurant is course-only).
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOOKING = " ".join((ROOT / "integrations/muse/references/booking.md").read_text(encoding="utf-8").split())
FLOW = (ROOT / "integrations/muse/FLOW.md").read_text(encoding="utf-8")
DESIGN = (ROOT / "integrations/muse/DESIGN.md").read_text(encoding="utf-8")
REC = (ROOT / "src/tabetai/application/recommendation/publication.py").read_text(encoding="utf-8")


class SeatOnlyDefaultTest(unittest.TestCase):
    def test_booking_rule(self):
        self.assertIn("Seat-only by default", BOOKING)
        self.assertIn("席のみ予約", BOOKING)
        self.assertIn("explicitly says they want to pre-book a course", BOOKING)
        self.assertIn("reference only", BOOKING)
        self.assertIn("no seat-only option", BOOKING)
        # seat-only cancellation terms checked specifically
        self.assertIn("seat-only （席のみ） policy", BOOKING)
        # applies to pick-for-me, waitlist, change
        self.assertIn("pick-for-me auto-booking, waitlist auto-booking", BOOKING)
        self.assertIn("course → seat-only", BOOKING)
        # final confirmation states seat-only vs course
        self.assertIn("seat-only by default", FLOW)

    def test_design_rule(self):
        self.assertIn("reference only", DESIGN)
        self.assertIn("seat-only", DESIGN)

    def test_summary_default_field(self):
        self.assertIn('"booking_plan_default": "seat_only"', REC)
        self.assertIn('"recommended_plan"', REC)


if __name__ == "__main__":
    unittest.main()
