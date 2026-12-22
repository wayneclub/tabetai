"""Success card: Apple via hosted https .ics link (apple_url) with
.ics attachment backup, Google plain https; Outlook removed (https
never opens the app, scheme links blocked by the Muse app -- web
compose link in chat on request only), change-policy row, no
untranslated kana, long values right-aligned, short policy phrases."""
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
    "calendar_event": {
        "title": "燒肉範例 銀座店",
        "start_utc": "20270201T090000Z", "end_utc": "20270201T110000Z",
        "description": "訂位編號 TEST123456", "location": "東京都中央区",
        "uid": "TEST123456@tabetai"},
    "notes": ["建議提早 10 分鐘抵達"],
}


def _render(b, lang="zh-TW"):
    return render_success_card(argparse.Namespace(lang=lang), dict(b))


class SuccessCardCalendarTest(unittest.TestCase):
    def test_calendar_buttons_all_https(self):
        # Both plain https target=_blank: scheme links
        # (webcal/ms-outlook) are blocked by the Muse app, and
        # Outlook is removed (https never opens the app).
        html = _render(dict(BASE, apple_url="https://example.com/booking-test.ics"))
        for label in (">Apple<", ">Google<"):
            self.assertIn(label, html)
        self.assertNotIn(">Outlook<", html)
        self.assertNotIn("outlook.live.com", html)
        self.assertIn('href="https://example.com/booking-test.ics" target="_blank" rel="noopener"', html)
        self.assertNotIn("webcal://", html)
        self.assertNotIn("ms-outlook://", html)
        self.assertIn('href="https://calendar.google.com/calendar/render', html)
        # No dead in-card JS downloads anywhere.
        self.assertNotIn("navigator.share", html)
        self.assertNotIn("new Blob", html)
        self.assertNotIn("data:text/calendar", html)
        self.assertNotIn('href="data:', html)
        self.assertNotIn("BEGIN:VCALENDAR", html)
        self.assertNotIn("<script", html)
        # No explanatory text under the buttons.
        self.assertNotIn("Microsoft 365", html)
        self.assertNotIn("outlook.office.com", html)
        self.assertNotIn(".ics 附件", html)
        self.assertNotIn("訂閱同步尚未設定", html)
        self.assertNotIn("需先登入該帳號", html)

    def test_apple_without_url_honest_muted_state(self):
        # No apple_url: Apple button present but muted, pointing at
        # the attachment below; never a dead Blob/data/share button.
        html = _render(BASE)
        self.assertIn("Apple \u2193", html)
        self.assertIn("opacity:.55", html)
        self.assertNotIn("new Blob", html)
        self.assertNotIn('href="data:', html)
        self.assertNotIn("<script", html)
        self.assertNotIn(">Outlook<", html)
        self.assertIn('href="https://calendar.google.com/calendar/render', html)

    def test_legacy_data_uri_apple_converted(self):
        import base64
        ics = "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"
        b = dict(BASE)
        b.pop("calendar_event")
        b["calendar"] = {
            "apple": "data:text/calendar;charset=utf-8;base64,"
                     + base64.b64encode(ics.encode()).decode(),
            "google": "https://example.com/g"}
        html = _render(b)
        self.assertNotIn('href="data:', html)
        self.assertIn("Apple \u2193", html)  # muted, attachment is the path

    def test_apple_https_feed_when_configured(self):
        b = dict(BASE, calendar_feed_url="https://example.com/feed-x.ics")
        html = _render(b)
        self.assertIn('href="https://example.com/feed-x.ics"', html)
        self.assertNotIn("webcal://", html)
        self.assertNotIn("自動同步", html)  # no hint text under buttons
        self.assertIn(">Apple<", html)  # real https URL earns a button
        self.assertNotIn('href="data:', html)

    def test_google_link_format_no_outlook(self):
        html = _render(BASE)
        self.assertIn("calendar.google.com/calendar/render?action=TEMPLATE", html)
        self.assertIn("dates=20270201T090000Z%2F20270201T110000Z", html)
        self.assertIn("stz=Asia%2FTokyo", html)
        # Outlook removed: https never opens the app and the
        # app scheme is blocked by the Muse app, never on the card.
        self.assertNotIn(">Outlook<", html)
        self.assertNotIn("outlook.live.com", html)
        self.assertNotIn("ms-outlook://", html)
        self.assertNotIn("outlook.office.com", html)
        self.assertNotIn("Microsoft 365", html)
        self.assertNotIn("需先登入該帳號", html)

    def test_no_feed_honest_fallback(self):
        html = _render(BASE)
        # No fake subscription link and no on-card explanation;
        # setup guidance belongs in chat.
        self.assertNotIn("訂閱同步尚未設定", html)
        self.assertNotIn("webcal://", html)

    def test_partial_calendar_fails_loudly(self):
        b = dict(BASE)
        b.pop("calendar_event")
        b["calendar"] = {"google": "https://example.com/g"}
        with self.assertRaises(ValueError) as cm:
            _render(b)
        self.assertIn("apple", str(cm.exception))

    def test_change_policy_row_red(self):
        html = _render(BASE)
        self.assertIn("變更規定", html)
        self.assertIn("可改日期／時間／人數，費用未顯示", html)

    def test_untranslated_kana_rejected(self):
        b = dict(BASE, course="たべごろ套餐 15 品")
        with self.assertRaises(ValueError):
            _render(b)
        # Japanese kanji wording is not Chinese either (混雜時2小時制)
        with self.assertRaises(ValueError):
            _render(dict(BASE, dining_duration="混雜時 2 小時制"))
        with self.assertRaises(ValueError):
            _render(dict(BASE, notes=["混雑時は2時間制です"]))
        # Japanese dish counter is not Chinese: 15品 -> 15道
        with self.assertRaises(ValueError):
            _render(dict(BASE, course="最佳品嚐套餐 15 品 ¥6,000／人"))
        with self.assertRaises(ValueError):
            _render(dict(BASE, party_seat="2 名様・吧台"))
        html = _render(BASE)
        self.assertIn("最佳品嚐套餐 15 道", html)
        self.assertNotIn("吃得剛好", html)
        html = _render(dict(BASE, dining_duration="客滿時限 2 小時"))
        self.assertIn("客滿時限 2 小時", html)
        self.assertNotIn("混雜", html)

    def test_all_rows_right_aligned_long_values_wrap(self):
        html = _render(BASE)
        self.assertIn("overflow-wrap:anywhere", html)
        self.assertIn("前一天取消 50%（¥6,000）<br>當天取消", html)
        # uniform alignment: no left-stacked long values
        self.assertNotIn("text-align:left", html.split("</style>",1)[-1])  # rows only, not shared card CSS
        self.assertGreaterEqual(html.count("text-align:right"), 8)

    def test_booking_number_header_badge_not_row(self):
        html = _render(BASE)
        self.assertIn("position:absolute;top:14px;right:14px", html)
        # number only, no label text (label truncated the number);
        # full number shows, no ellipsis cap, not repeated as a row
        self.assertNotIn(">訂位編號</span>", html)
        self.assertIn(">TEST123456</b>", html)
        self.assertNotIn("text-overflow:ellipsis", html)
        self.assertNotIn("max-width:112px", html)

    def test_booker_name_row(self):
        html = _render(dict(BASE, booker_name="Example User"))
        self.assertIn("訂位人", html)
        self.assertIn("Example User", html)
        # omitted when unobtainable, no empty row
        self.assertNotIn("訂位人", _render(BASE))

    def test_docs_rules(self):
        self.assertIn("change fee is disclosed before booking", SKILL)
        self.assertIn("Apple = https hosted .ics link", SKILL)
        self.assertIn("plain https link to a", DESIGN)
        self.assertIn("scheme links (`webcal://`, `ms-outlook://`) are blocked by the Muse app", SKILL)
        self.assertIn("blocked by the Muse app's", DESIGN)
        self.assertIn("never converted to webcal", SKILL)
        self.assertIn("expires in about 48 hours", SKILL)
        self.assertIn("expires in about 48 hours", DESIGN)
        self.assertIn("anyone with the link can download", SKILL)
        self.assertIn("always kept as backup", SKILL)
        self.assertIn("honest muted state", SKILL)
        self.assertIn("Outlook is removed from the card", SKILL)
        self.assertIn("Outlook is removed from the card", DESIGN)
        self.assertIn("never opens the Outlook app", SKILL)
        self.assertIn("offer the https web compose deeplink in chat", SKILL)
        self.assertIn("two equal-width buttons", SKILL)
        self.assertIn("Never ship an `ms-outlook://` button", SKILL)
        self.assertIn("every row aligns identically", DESIGN)
        self.assertIn("short phrases only", DESIGN)
        self.assertIn("`data:` URI and JS Blob downloads blocked", SKILL)
        self.assertIn("JS Blob download blocked", DESIGN)
        self.assertIn("JS Blob downloads blocked", SKILL)
        self.assertIn("webcal://", SKILL)
        self.assertIn("webcal://", DESIGN)
        # .ics attachment is the default; subscription optional advanced
        self.assertIn(".ics file attachment directly under the card", SKILL)
        self.assertIn("optional advanced only", SKILL)
        self.assertIn("never ask where to host a feed", SKILL)
        self.assertIn("subscription hosting is optional", DESIGN)
        # change/cancel calendar sync by permission, else remind
        self.assertIn("writable calendar connector/permission", SKILL)
        self.assertIn("explicitly remind them to tap it to update", SKILL)
        self.assertIn("explicitly remind them to delete the old event", SKILL)
        self.assertIn("number only, no label text", DESIGN)
        self.assertIn("No explanatory text under the calendar buttons", SKILL)
        self.assertIn("explanations belong in chat", DESIGN)


if __name__ == "__main__":
    unittest.main()
