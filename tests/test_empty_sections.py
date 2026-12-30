"""Empty-section rule + short section labels (摘要/推薦).

A block with no real information is omitted entirely: no lone title,
empty box, or placeholder. Tabelog "No Menu" places (no course/menu
item fetched, only a budget figure) get no Recommended box and no
Menu button; the budget shows as approximate budget in the meta line.
"""
import argparse
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.localization.i18n import I18N
from tabetai.presentation.muse.recommendation import _render_card


def _args(lang="zh-TW"):
    return argparse.Namespace(lang=lang, budget=None, time="20:00",
                              date="2026-12-22", genre="ramen", prefer=None,
                              allergy=None, avoid=None, no_raw=False,
                              prefer_view=False)


def _card(course=None, info_extra=None, summary="**招牌菜**好吃。", lang="zh-TW"):
    r = {"name": "中華 銀座亭", "rating": 3.65, "reviews": 2301,
         "url": "https://tabelog.com/tw/x/", "budget_lunch_low": 999,
         "available_times": [], "photo_url": "https://example.com/a.jpg",
         "area_genre": "東銀座/中餐", "distance_m": 401}
    info = {"hero_photo_url": "https://example.com/a.jpg",
            "address": "東京都中央区銀座7-11-10",
            "telephone": "+81-3-3571-6450", "access": "銀座站步行8分鐘",
            "menu_url": "https://tabelog.com/tw/x/dtlmenu/",
            "courses": [], "lunch_menu": [], "menu": [],
            "reviews_recent": [{"title": "t", "rating": 4.0, "excerpt": "好吃"}],
            "reservation_policy": "無法預約"}
    info.update(info_extra or {})
    html = _render_card(2, r, info, course, _args(lang), "reason",
                        review_summary=summary, availability_7d=[])
    return re.sub(r"<style.*?</style>", "", html, flags=re.S)


class EmptySectionTest(unittest.TestCase):
    def test_no_menu_no_recommended_box_no_menu_button(self):
        html = _card(course=None)
        self.assertNotIn('class="m-rec"', html)
        self.assertNotIn('class="menuwrap"', html)
        self.assertIn("預算約¥999", html)  # budget moves to meta line
        self.assertIn(">評價<", html)
        self.assertNotIn("評論摘要", html)
        self.assertNotIn("推薦套餐", html)

    def test_a_card_without_a_photo_keeps_its_rank_and_score(self):
        from tabetai.presentation.muse.recommendation import _hero_section
        block = _hero_section([], 3, [], {"score": 61.4}, _args())
        self.assertIn(">#3<", block)
        self.assertIn("61</span>", block)
        self.assertNotIn("background-image", block)

    def test_times_after_midnight_name_the_next_day(self):
        from tabetai.presentation.muse.recommendation import _clock_label
        self.assertEqual([_clock_label(t) for t in ("23:45", "24:00", "25:15")], ["23:45", "00:00 +1", "01:15 +1"])

    def test_hero_uses_direct_image_no_proxy(self):
        # Chat widgets pre-fetch <img>; tblg/wsrv downloads fail there and
        # blank the hero. Hero must be a CSS background (loads in client),
        # never hidden on error.
        html = _card()
        self.assertNotIn("wsrv.nl", html)
        self.assertIn("background-image:url('https://example.com/a.jpg')", html)
        self.assertNotIn("this.style.display='none'\" src=\"https://example.com/a.jpg", html)

    def test_with_course_shows_recommended_box(self):
        html = _card(course={"name": "中華拉麵", "price_jpy": 1200})
        self.assertIn('class="m-rec">推薦<', html)
        self.assertNotIn('class="menuwrap"', html)  # the course is not listed twice
        self.assertNotIn("預算約", html)

    def test_menu_items_show_menu_button(self):
        html = _card(info_extra={"menu": [{"name": "麻婆春雨丼飯",
                                           "price_jpy": 1300}]})
        self.assertIn('class="menuwrap"', html)

    def test_no_summary_no_placeholder(self):
        html = _card(summary=None)
        self.assertNotIn("待摘要", html)
        html = _card(summary=None, info_extra={"reviews_recent": []})
        self.assertNotIn('class="revsum"', html)

    def test_invalid_phone_row_omitted(self):
        html = _card(info_extra={"telephone": "不明の為情報お待ちしております"})
        self.assertNotIn("不明", html)

    def test_short_labels_all_languages(self):
        self.assertEqual(I18N["zh-TW"]["revsum"], "評價")
        self.assertEqual(I18N["zh-TW"]["plan"], "推薦")
        self.assertEqual(I18N["en"]["revsum"], "Reviews")
        self.assertEqual(I18N["en"]["plan"], "Recommended")
        self.assertEqual(I18N["ja"]["revsum"], "評価")
        self.assertEqual(I18N["ja"]["plan"], "おすすめ")
        self.assertEqual(I18N["ko"]["revsum"], "평가")
        self.assertEqual(I18N["ko"]["plan"], "추천")


if __name__ == "__main__":
    unittest.main()
