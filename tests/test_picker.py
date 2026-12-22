"""Date/time/party picker generator tests.

Wayne (2026-12-22): missing date/time/party must be collected with a
picker widget, not a plain-text question — and the picker must stay
small and delicate (max-width 300px, 28px day cells), not full-bleed.
"""
import sys
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.localization.i18n import I18N
from tabetai.presentation.muse.picker import render_picker, write_picker

TODAY = date(2026, 12, 23)
LANGS = ("zh-TW", "zh-CN", "en", "ja", "ko")


class PickerTest(unittest.TestCase):
    def test_controls_and_state_bridge(self):
        html = render_picker("zh-TW", today=TODAY)
        for marker in ('data-tabetai-picker="1"', 'id="pk-grid"',
                       'id="pk-time"', 'id="pk-people"',
                       'id="pk-prev"', 'id="pk-next"',
                       "window.hatchWidget.getState",
                       "window.hatchWidget.setState",
                       "hatch-widget-state",
                       'value="11:00"', 'value="19:00"', 'value="22:00"',
                       '<option value="9"', "9+"):
            self.assertIn(marker, html, marker)
        # State shape is exactly {date, time, people}, defaults seeded.
        self.assertIn('defaults={date:"2026-12-24",time:"19:00",people:2}',
                      html)
        self.assertIn("v.date=state.date;v.time=state.time;"
                      "v.people=state.people;", html)

    def test_past_dates_disabled_in_japan_time(self):
        html = render_picker("en", today=TODAY)
        self.assertIn('TODAY="2026-12-23"', html)
        self.assertIn('iso<TODAY?" disabled"', html)
        self.assertIn("view<=minMonth", html)
        # A past default date falls back to tomorrow.
        html = render_picker("en", date="2026-12-01", today=TODAY)
        self.assertIn('date:"2026-12-24"', html)

    def test_compact_spec(self):
        html = render_picker("en", today=TODAY)
        self.assertIn("max-width:300px", html)
        self.assertIn("margin:0 auto", html)
        self.assertIn(".pk-day{height:28px", html)
        self.assertNotIn("aspect-ratio", html)
        # Liquid glass (Wayne 2026-12-22), demo-site token family.
        for marker in ("backdrop-filter:blur(20px) saturate(1.55)",
                       "rgba(255,255,255,.64)", "rgba(72,68,65,.58)",
                       'html[data-theme="dark"]',
                       "prefers-color-scheme:dark",
                       "linear-gradient(180deg,#2f7a56,#235c43)"):
            self.assertIn(marker, html, marker)

    def test_i18n_labels_all_languages(self):
        for lang in LANGS:
            html = render_picker(lang, today=TODAY)
            self.assertIn(I18N[lang]["picker_title"], html, lang)
            self.assertIn(I18N[lang]["picker_lunch"], html, lang)
            self.assertIn(I18N[lang]["picker_dinner"], html, lang)
            self.assertIn(I18N[lang]["picker_nine_note"], html, lang)

    def test_preselected_values_and_clamps(self):
        html = render_picker("ja", date="2027-01-05", time="12:00",
                             people=9, today=TODAY)
        self.assertIn('date:"2027-01-05"', html)
        self.assertIn('<option value="12:00" selected>', html)
        self.assertIn('<option value="9" selected>9+</option>', html)
        html = render_picker("ja", time="03:00", people=99, today=TODAY)
        self.assertIn('time:"19:00"', html)
        self.assertIn("people:9}", html)

    def test_write_picker_cli_entry(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "picker.html"
            result = write_picker(SimpleNamespace(
                lang="ko", date=None, time=None, people=2, out=str(out)))
            self.assertEqual(result["picker_html"], str(out))
            self.assertEqual(result["state_keys"],
                             ["date", "time", "people"])
            self.assertIn(I18N["ko"]["picker_title"],
                          out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
