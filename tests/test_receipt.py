"""Receipt contract. Muse handles personal calendar events."""
import argparse
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.presentation.muse.receipt import render_success_card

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


class ReceiptTest(unittest.TestCase):
    def test_only_yen_amounts_have_a_yen_sign(self):
        from tabetai.presentation.muse.receipt import _money_icon
        self.assertEqual([_money_icon(text) for text in ("¥11,000", "11,000円", "€102", "CN¥300", None)],
                         ["yen", "yen", "bill", "bill", "bill"])

    def test_muse_state_does_not_change_receipt(self):
        legacy = dict(BASE, calendar_added=True, calendar_name="Example Calendar",
                      apple_url="https://example.com/x.ics", calendar_id="demo")
        self.assertEqual(_render(legacy), _render(BASE))
        for text in ("行事曆", "Example Calendar", "BEGIN:VCALENDAR", "example.com/x.ics", "hatchWidget"):
            self.assertNotIn(text, _render(legacy))

    def test_change_policy_row_red(self):
        html = _render(BASE)
        self.assertIn('<span>變更</span>', html)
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
        self.assertIn("class=\"rcpt-num-row\"", html)
        self.assertIn("class=\"rcpt-status", html)
        self.assertNotIn(">訂位編號</span>", html)
        self.assertIn(">TEST123456</span>", html)

    def test_guest_contact_row_optional(self):
        self.assertNotIn("聯絡方式", _render(BASE))
        html = _render(dict(BASE, guest_phone="0912-345-678", guest_email="guest@example.com"))
        self.assertIn("聯絡方式", html)
        self.assertIn("0912-345-678 · guest@example.com", html)

    def test_booker_name_row(self):
        html = _render(dict(BASE, booker_name="Example User"))
        self.assertIn("訂位人", html)
        self.assertNotIn("訂位人", _render(BASE))
