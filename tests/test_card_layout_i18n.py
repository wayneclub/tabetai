"""Multi-language card layout rules (2026-12-21 QA at 390/358px in
zh-TW/zh-CN/en/ja/ko): long translated pills/labels wrap instead of
overflowing or squeezing, favorites table scrolls with sticky labels,
and booking records are private even without a name."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.localization.i18n import I18N

CSS = (ROOT / "src/tabetai/presentation/muse/card.css").read_text(encoding="utf-8")
COMPARE = (ROOT / "src/tabetai/presentation/muse/compare.py").read_text(encoding="utf-8")
FAVORITES = (ROOT / "src/tabetai/presentation/muse/templates/favorites.html").read_text(encoding="utf-8")
DESIGN = (ROOT / "integrations/muse/DESIGN.md").read_text(encoding="utf-8")
SKILL = "\n".join((ROOT / "integrations/muse" / name).read_text(encoding="utf-8")
                  for name in ("SKILL.md", "references/recommendation.md", "references/booking.md"))
README = (ROOT / "README.md").read_text(encoding="utf-8")


class CardLayoutI18nTest(unittest.TestCase):
    def test_pills_wrap_never_overflow(self):
        pill = CSS.split(".pill{", 1)[1].split("}", 1)[0]
        self.assertIn("white-space:normal", pill)
        self.assertIn("overflow-wrap:anywhere", pill)
        self.assertIn("max-width:100%", pill)
        self.assertNotIn("white-space:nowrap", pill)
        # compare-card inline pills follow the same rule
        self.assertIn("flex:0 1 auto;max-width:100%;white-space:normal", COMPARE)

    def test_info_label_basis_fits_english(self):
        self.assertIn(".ilabel{flex:0 0 72px;overflow-wrap:anywhere;", CSS)

    def test_short_english_labels(self):
        # Long labels squeezed/wrapped in the fixed label column.
        self.assertEqual(I18N["en"]["cancellation_policy"], "Cancellation")
        self.assertEqual(I18N["en"]["change_policy"], "Changes")
        self.assertEqual(I18N["en"]["rec_degree"], "Score")

    def test_favorites_table_scrolls_with_sticky_labels(self):
        self.assertIn("overflow-x:auto", FAVORITES)
        self.assertIn("position:sticky;left:0", FAVORITES)
        self.assertIn("overflow-wrap:anywhere", FAVORITES)

    def test_design_documents_multilanguage_qa(self):
        self.assertIn("Multi-language layout QA", DESIGN)
        self.assertIn("390px", DESIGN)
        self.assertIn("358px", DESIGN)

    def test_booking_records_private_even_without_name(self):
        for doc in (DESIGN, SKILL, README):
            flat = " ".join(doc.split())
            self.assertTrue("Booking records are private" in flat
                            or "Your booking records are private" in flat)
        for doc in (DESIGN, SKILL):
            flat = " ".join(doc.split())
            self.assertTrue("even without a name" in flat
                            or "even with no name" in flat, flat[:200])


if __name__ == "__main__":
    unittest.main()
