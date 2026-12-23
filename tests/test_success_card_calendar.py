"""Success card calendar: paired-device only (Wayne 2026-12-22).

No Apple hosted .ics, no Google button, no .ics attachment, no
subscription feed. Card shows a status line: added (+ calendar name)
or the pairing/permission prompt. All data fictional.
"""
import argparse
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.presentation.muse.receipt import render_success_card

SKILL = "\n".join((ROOT / "integrations/muse" / name).read_text(encoding="utf-8")
                  for name in ("SKILL.md", "references/recommendation.md", "references/booking.md"))
DESIGN = (ROOT / "integrations/muse/DESIGN.md").read_text(encoding="utf-8")
FLOW = (ROOT / "integrations/muse/FLOW.md").read_text(encoding="utf-8")

BASE = {
    "name": "燒肉範例 銀座店", "rating": "3.66",
    "datetime": "2027-02-01 18:00（日本時間）",
    "party_seat": "2 人・吧台・禁菸",
    "course": "最佳品嚐套餐 15 道 ¥6,000／人",
    "total": "¥12,000（含稅）", "booking_number": "TEST123456",
    "cancellation": "前一天取消 50%（¥6,000）\n當天取消 100%（¥12,000）",
    "change_policy": "可改日期／時間／人數，費用未顯示",
    "address": "東京都中央区銀座1-1-1 範例大樓 3F",
    "phone": "+81-3-0000-0000",
    "notes": ["建議提早 10 分鐘抵達"],
}


def _render(b, lang="zh-TW"):
    return render_success_card(argparse.Namespace(lang=lang), dict(b))


class SuccessCardCalendarTest(unittest.TestCase):
    def test_added_status_line_no_buttons(self):
        html = _render(dict(BASE, calendar_added=True,
                            calendar_name="Example Calendar"))
        self.assertIn("已加入行事曆", html)
        self.assertIn("Example Calendar", html)
        for gone in (">Apple<", ">Google<", ">Outlook<",
                     "calendar.google.com/calendar/render",
                     "BEGIN:VCALENDAR", "webcal://", "ms-outlook://",
                     "data:text/calendar", "new Blob", "<script"):
            self.assertNotIn(gone, html)

    def test_not_added_prompt_line_no_buttons(self):
        html = _render(BASE)
        self.assertIn("尚未加入行事曆", html)
        self.assertIn("Devices", html)
        self.assertNotIn(">Apple<", html)
        self.assertNotIn(">Google<", html)
        self.assertNotIn("BEGIN:VCALENDAR", html)

    def test_legacy_calendar_fields_ignored(self):
        # Old .ics/Google fields must not resurrect buttons.
        html = _render(dict(BASE, apple_url="https://example.com/x.ics",
                            calendar={"google": "https://example.com/g"},
                            calendar_feed_url="https://example.com/feed.ics"))
        self.assertNotIn("example.com/x.ics", html)
        self.assertNotIn("example.com/feed.ics", html)
        self.assertIn("尚未加入行事曆", html)

    def test_change_policy_row_red(self):
        html = _render(BASE)
        self.assertIn("變更規定", html)
        self.assertIn("可改日期／時間／人數，費用未顯示", html)

    def test_untranslated_kana_rejected(self):
        with self.assertRaises(ValueError):
            _render(dict(BASE, course="たべごろ套餐 15 品"))
        with self.assertRaises(ValueError):
            _render(dict(BASE, dining_duration="混雜時 2 小時制"))
        html = _render(dict(BASE, course="最佳品嚐套餐 15 道"))
        self.assertIn("最佳品嚐套餐 15 道", html)

    def test_booking_number_header_badge_not_row(self):
        html = _render(BASE)
        self.assertIn("position:absolute;top:14px;right:14px", html)
        self.assertNotIn(">訂位編號</span>", html)
        self.assertIn(">TEST123456</b>", html)

    def test_booker_name_row(self):
        html = _render(dict(BASE, booker_name="Example User"))
        self.assertIn("訂位人", html)
        self.assertNotIn("訂位人", _render(BASE))

    def test_docs_device_only(self):
        # FLOW owns the policy, the booking reference the call parameters.
        for marker in ("calendar.events.create", "If several match, ask",
                       "calendar.search", "never persisted"):
            self.assertIn(marker, SKILL, marker)
        flow = " ".join(FLOW.split())
        for marker in ("paired device, the only calendar path", "hitl_denied",
                       "do not add another", "or attach an .ics",
                       "Muse Settings > Devices", "If the event cannot be found, say so"):
            self.assertIn(marker, flow, marker)
        self.assertIn("Calendar status line only", DESIGN)
        self.assertIn("Muse Settings > Devices", " ".join(DESIGN.split()))
        self.assertNotIn("calendar_feed.py", SKILL)
        self.assertFalse((ROOT / "src/tabetai/calendar/feed.py").exists())
        self.assertFalse((ROOT / "integrations/muse/bin/calendar_feed.py").exists())


if __name__ == "__main__":
    unittest.main()
