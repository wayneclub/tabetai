"""Unknown card-binding/cancellation wording must not read as a settled
requirement: "whether a card is required ... confirmed at booking",
plain muted text, never red (red = known cancellation policy/fee or
the no-online-booking flag)."""
import argparse
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.localization.i18n import I18N
from tabetai.presentation.muse.recommendation import _render_card

EXPECTED = {
    "zh-TW": "是否需綁卡與取消規定，訂位時確認",
    "en": "Whether a card is required & cancellation confirmed at booking",
    "ja": "カード要否・キャンセル規定は予約時に確認",
    "ko": "카드 필요 여부·취소 규정은 예약 시 확인",
}


def _args(lang):
    return argparse.Namespace(lang=lang, budget=None, time="19:00",
                              date="2026-12-22", genre="yakiniku",
                              prefer=None, allergy=None, avoid=None,
                              no_raw=False, prefer_view=False)


def _card(lang="zh-TW", policy="", show_booking=False):
    r = {"name": "熟成和牛燒肉Aging Beef TOKYO 新宿三丁目店", "rating": 3.45,
         "reviews": 1349, "url": "https://tabelog.com/tw/x/",
         "budget_lunch_low": 6000, "available_times": ["19:00"],
         "photo_url": "https://example.com/a.jpg",
         "area_genre": "新宿三丁目/燒肉", "distance_m": 80}
    info = {"hero_photo_url": "https://example.com/a.jpg",
            "address": "東京都新宿区新宿3-5-4", "telephone": "+81-3-6273-2985",
            "access": "新宿三丁目站步行1分鐘", "courses": [],
            "lunch_menu": [], "menu": [], "reviews_recent": [],
            "reservation_policy": policy}
    html = _render_card(1, r, info, {"name": "套餐", "price_jpy": 6000},
                        _args(lang), "reason", review_summary=None,
                        availability_7d=[], show_booking=show_booking)
    return re.sub(r"<style.*?</style>", "", html, flags=re.S)


class BookingWordingTest(unittest.TestCase):
    def test_unknown_wording_four_languages(self):
        for lang, text in EXPECTED.items():
            self.assertEqual(I18N[lang]["booking_unknown"], text)
            html = _card(lang, show_booking=True)  # booking rows live in the booking flow now
            self.assertIn(text.replace("&", "&amp;"), html)
            # never the old ambiguous phrasing, never red around it
            self.assertNotIn("綁卡・取消規定", html)
            row = re.search(r'class="ival">(.*?)</span></div>', html)
            self.assertNotIn("#c0392b", html.split(text.replace("&", "&amp;"))[0].rsplit("ival", 1)[-1])

    def test_no_online_booking_still_red_once(self):
        html = _card("zh-TW", policy="ネット予約不可")
        self.assertEqual(html.count("不可網路訂位"), 1)
        self.assertIn('color:var(--c-bad);font-weight:700">不可網路訂位', html)
        self.assertNotIn(EXPECTED["zh-TW"], html)

    def test_a_place_without_reservations_says_to_queue(self):
        html = _card("zh-TW", policy="無法預約")
        self.assertIn("現場排隊", html)
        self.assertNotIn("不可網路訂位", html)


if __name__ == "__main__":
    unittest.main()
