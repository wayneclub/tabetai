"""Date/time/party picker generator tests.

Wayne (2026-12-22) chose the orange liquid-glass design: glass card,
circular days, time-slot popover, people stepper, orange CTA — with
full five-language support. Typed answers stay equally acceptable.
"""
import html as html_lib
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
PICKER_KEYS = ("picker_title", "picker_date", "picker_time",
               "picker_people", "picker_lunch", "picker_dinner",
               "picker_nine_note", "picker_prev_month",
               "picker_next_month", "picker_selected", "picker_meta",
               "picker_time_title", "picker_cta_idle", "picker_cta",
               "picker_people_format", "picker_people_one",
               "picker_people_minus", "picker_people_plus",
               "picker_confirm_title", "picker_confirm_summary",
               "picker_edit", "picker_loading")


class PickerTest(unittest.TestCase):
    def test_controls_popover_stepper_cta_and_state_bridge(self):
        html = render_picker("zh-TW", today=TODAY, name="範例食堂",
                             rating=3.63)
        for marker in ('data-tabetai-picker="1"', 'id="pk-grid"',
                       'id="pk-time-trigger"', 'id="pk-popover"',
                       'id="pk-slots"', 'id="pk-minus"', 'id="pk-plus"',
                       'id="pk-cta"', 'id="pk-prev"', 'id="pk-next"',
                       "範例食堂", "&#9733; 3.63",
                       "window.hatchWidget.getState",
                       "window.hatchWidget.setState",
                       "hatch-widget-state",
                       'data-time="', '"11:00"', '"19:00"', '"22:00"',
                       "state.confirmed=true", 'id="pk-confirm"',
                       'id="pk-edit"', "showConfirm",
                       "transform:scale(.94)", "transform:scale(.985)",
                       "v.confirmed=state.confirmed",
                       "state.confirmed_at=Date.now()",
                       "v.confirmed_at=state.confirmed_at",
                       'id="pk-spinner"', "@keyframes pk-spin",
                       "picker_loading", "查位子中…",
                       "10000-age", "settleConfirm"):
            self.assertIn(marker, html, marker)
        # No dropdowns anymore: popover slots + stepper replace them.
        self.assertNotIn("<select", html)
        # No date preselected by default: CTA starts idle.
        self.assertIn('defaults={date:""||null,time:"19:00",people:2,'
                      'confirmed:false,confirmed_at:null}', html)
        self.assertIn('class="pk-cta idle"', html)
        # No external assets ship in the widget.
        for banned in ("cdn.tailwindcss", "fonts.googleapis",
                       "fonts.gstatic", "http://", "https://"):
            self.assertNotIn(banned, html, banned)

    def test_past_dates_disabled_and_today_dot(self):
        html = render_picker("en", today=TODAY)
        self.assertIn('TODAY="2026-12-23"', html)
        self.assertIn('iso<TODAY?" disabled"', html)
        self.assertIn("view<=minMonth", html)
        self.assertIn("pk-dot", html)
        # A past preselected date is dropped (CTA back to idle).
        html = render_picker("en", date="2026-12-01", today=TODAY)
        self.assertIn('date:""||null', html)

    def test_liquid_glass_design_tokens(self):
        html = render_picker("en", today=TODAY)
        for marker in ("max-width:388px", "border-radius:32px",
                       "backdrop-filter:blur(40px) saturate(1.9)",
                       "rgba(255,255,255,.68)", "rgba(28,30,36,.64)",
                       'html[data-theme="dark"]',
                       "prefers-color-scheme:dark",
                       "linear-gradient(135deg,#ff8a3d,#ff6314)",
                       "linear-gradient(135deg,#ff853d,#ff6314 55%,#eb5008)",
                       "blur(36px) saturate(2)",
                       "aspect-ratio:1/1"):
            self.assertIn(marker, html, marker)

    def test_i18n_parity_and_labels_all_languages(self):
        key_sets = {lang: {k for k in I18N[lang]
                           if k.startswith("picker_")} for lang in LANGS}
        for lang in LANGS:
            self.assertEqual(key_sets[lang], set(PICKER_KEYS), lang)
            for key in PICKER_KEYS:
                self.assertTrue(I18N[lang][key].strip(), (lang, key))
            html = render_picker(lang, today=TODAY)
            for key in ("picker_meta", "picker_time_title",
                        "picker_cta_idle", "picker_cta",
                        "picker_people_format", "picker_nine_note",
                        "picker_prev_month", "picker_next_month",
                        "picker_people_minus", "picker_people_plus",
               "picker_confirm_title", "picker_confirm_summary",
               "picker_edit"):
                self.assertIn(html_lib.escape(I18N[lang][key]), html, (lang, key))
            # Without a restaurant name the localized title is the header.
            self.assertIn(I18N[lang]["picker_title"], html, lang)

    def test_preselected_values_and_clamps(self):
        html = render_picker("ja", date="2027-01-05", time="12:00",
                             people=9, today=TODAY)
        self.assertIn('date:"2027-01-05"', html)
        self.assertIn('time:"12:00"', html)
        self.assertIn("people:9,", html)
        html = render_picker("ja", time="03:00", people=99, today=TODAY)
        self.assertIn('time:"19:00"', html)
        self.assertIn("people:12,", html)
        html = render_picker("ja", people=0, today=TODAY)
        self.assertIn("people:2,", html)

    def test_write_picker_cli_entry(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "picker.html"
            result = write_picker(SimpleNamespace(
                lang="ko", date=None, time=None, people=2, out=str(out),
                name="範例食堂", rating=3.63))
            self.assertEqual(result["picker_html"], str(out))
            self.assertEqual(result["state_keys"],
                             ["date", "time", "people", "confirmed"])
            text = out.read_text(encoding="utf-8")
            self.assertIn(I18N["ko"]["picker_meta"], text)
            self.assertIn("範例食堂", text)


if __name__ == "__main__":
    unittest.main()
