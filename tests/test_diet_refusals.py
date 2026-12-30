"""A diet that a shop refuses is not a diet that it serves, and a dated course is sold on its dates."""
from pathlib import Path
import sys
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.domain.course_rules import exclusion
from tabetai.domain.ranking import _pick_menu_fallback
from tabetai.domain.signals.preferences import _pref_matches, _veg_info


def serves(remarks, *reviews):
    info = {"remarks": remarks, "reviews_recent": [{"excerpt": text} for text in reviews]}
    veg = _veg_info(info)["has_vegetarian"]
    assert veg == bool(_pref_matches(info, None, ["vegetarian"]))
    return veg


class DietTest(TestCase):
    def test_a_refusal_is_not_an_offer(self):
        for text in ("※我們不接受素食者和對麩質過敏者的預約", "※我們提供素食菜單（不過所有料理皆使用鰹魚高湯）",
                     "ベジタリアン対応はできません", "ヴィーガンの方はお断りしております", "We cannot serve vegan guests"):
            self.assertFalse(serves(text), text)
        self.assertFalse(serves("※我們不接受素食者的預約", "素食選項非常棒"))

    def test_an_offer_stays_one(self):
        for text in ("可應對素食者及純素食者", "ベジタリアン対応可", "plenty of vegetarian options", "有滿多素食選項，還有特別標示哪些是沒有番茄口味",
                     "ヴィーガンメニューあり。生ものはできません", "精進料理。魚の出汁は使いません"):
            self.assertTrue(serves(text), text)

    def test_one_guest_does_not_speak_for_the_shop(self):
        self.assertFalse(serves(None, "it is shrimp dumplings, not vegetarian."))
        self.assertTrue(serves("素食套餐", "it is shrimp dumplings, not vegetarian."))

    def test_halal_follows_the_same_rule(self):
        self.assertFalse(_pref_matches({"remarks": "ハラール対応はできません"}, None, ["halal"]))
        self.assertTrue(_pref_matches({"remarks": "ハラール対応"}, None, ["halal"]))


class DatedCourseTest(TestCase):
    def test_dates_in_the_name_limit_the_course(self):
        for name in ("僅限12/28～1/3！【年末年初「梅」套餐】", "12月28日〜1月3日限定コース", "僅限12/28/～1/3！【松】"):
            for day, reason in (("2026-12-30", None), ("2027-01-02", None), ("2027-01-16", "date"), ("2026-12-01", "date")):
                self.assertEqual(exclusion({"name": name}, day, "20:00", 2), reason, (name, day))

    def test_a_course_is_over_after_its_last_day(self):
        for name in ("～12/31止【期間限定】輕午餐套餐", "【12月31日まで】冬のコース", "12/31(木)まで 限定コース", "2026/12/31まで"):
            for day, reason in (("2026-12-31", None), ("2026-12-20", None), ("2027-01-20", "date")):
                self.assertEqual(exclusion({"name": name}, day, "12:00", 2), reason, (name, day))
        for name in ("12/31までのご予約で1杯無料", "21:00まで飲み放題", "ラストオーダー22:30まで"):
            self.assertIsNone(exclusion({"name": name}, "2027-01-20", "12:00", 2), name)

    def test_other_dates_say_nothing(self):
        self.assertIsNone(exclusion({"name": "【12/28～1/3を除く】宴会コース"}, "2027-01-16", "20:00", 2))
        self.assertIsNone(exclusion({"name": "2名～4名限定コース"}, "2027-01-16", "20:00", 2))

    def test_sashimi_is_no_meal(self):
        self.assertIsNone(_pick_menu_fallback({"menu": [{"name": "熊本直送馬肉刺身", "price_jpy": 2618}]}, "dinner", None, 3000))
        self.assertIsNotNone(_pick_menu_fallback({"menu": [{"name": "刺身定食", "price_jpy": 2000}]}, "dinner", None, 3000))
