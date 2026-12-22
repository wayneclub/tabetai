"""Booking defaults to seat-only (僅訂座位 / 席のみ予約); the card's
recommended course is reference only and is booked only when the user
explicitly wants a course pre-booked (or the restaurant is course-only).
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = "\n".join((ROOT / "integrations/muse" / name).read_text(encoding="utf-8")
                  for name in ("SKILL.md", "references/recommendation.md", "references/booking.md"))
DESIGN = (ROOT / "integrations/muse/DESIGN.md").read_text(encoding="utf-8")
REC = (ROOT / "src/tabetai/application/recommendation.py").read_text(encoding="utf-8")


class SeatOnlyDefaultTest(unittest.TestCase):
    def test_skill_rule(self):
        self.assertIn("Seat-only by default", SKILL)
        self.assertIn("席のみ予約", SKILL)
        self.assertIn("explicitly says they want to pre-book a course", SKILL)
        self.assertIn("reference only", SKILL)
        self.assertIn("no seat-only option", SKILL)
        # seat-only cancellation terms checked specifically
        self.assertIn("seat-only （席のみ） policy", SKILL)
        # applies to pick-for-me, waitlist, change
        self.assertIn("pick-for-me auto-booking, waitlist auto-booking", SKILL)
        self.assertIn("course → seat-only", SKILL)
        # final confirmation states seat-only vs course
        self.assertIn("seat-only by default", SKILL)

    def test_design_rule(self):
        self.assertIn("reference only", DESIGN)
        self.assertIn("seat-only", DESIGN)

    def test_summary_default_field(self):
        self.assertIn('"booking_plan_default": "seat_only"', REC)
        self.assertIn('"recommended_plan"', REC)


if __name__ == "__main__":
    unittest.main()
