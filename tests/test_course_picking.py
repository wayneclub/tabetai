"""Course picking / value scoring regressions from the Shinjuku yakiniku run:
a yakitori skewer, a drink-only plan, and lunch-priced value scoring must
not win a dinner yakiniku recommendation."""
import os, sys
import unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from types import SimpleNamespace
from tabetai.domain.ranking import (
    _is_drink_or_seat_only, _pick_course, _pick_menu_fallback, _score_ctx, _score_parts, course_meal)
from tabetai.localization.translate import render_access


class CoursePickingTest(unittest.TestCase):
    def test_menu_fallback_skewers_only_returns_none(self):
        info = {"menu": [{"name": "皮", "price_jpy": 300}, {"name": "雞肉", "price_jpy": 350}]}
        assert _pick_menu_fallback(info, "dinner", None) is None

    def test_drink_only_course_not_picked_over_set(self):
        courses = [{"name": "超便宜無限暢飲（3小時）", "price_jpy": 1470},
                   {"name": "常規套餐（含無限暢飲）", "price_jpy": 5000},
                   {"name": "黑毛和牛上等拌飯", "price_jpy": 2500}]
        assert _pick_course(courses, "dinner", None)["price_jpy"] == 5000

    def test_dinner_value_uses_dinner_budgets(self):
        pool = [{"rating": 3.4, "budget_lunch_low": 1000, "budget_dinner": "JPY 4,000"},
                {"rating": 3.4, "budget_lunch_low": 2000, "budget_dinner": "JPY 6,000"}]
        assert _score_ctx(pool, "dinner")["price_median"] == 6000

    def test_the_category_label_decides_the_cuisine_not_the_name(self):
        args = SimpleNamespace(genre="yakiniku", time="19:00", budget=None)
        for label, expected in (("新宿/焼肉", 1.0), ("新宿/焼き鳥", 0.0)):
            r = {"name": "爐端燒鳥 鶏彩", "rating": 3.42, "reviews": 450,
                 "area_genre": label, "available_times": ["19:00"]}
            parts = _score_parts(r, args, 3000, {"mean_rating": 3.3, "prices": [3000]})
            self.assertEqual(parts["genre_match"], expected, label)

    def test_access_broken_fragments_cleaned(self):
        out = render_access("地鐵新宿三丁目站步行1分鐘；（、車站步行5分鐘", "zh-TW")
        assert "（" not in out and "車、" not in out
        out2 = render_access("新宿站（南口）步行7分鐘；（460米）南新宿站步行6分鐘", "zh-TW")
        assert "460" not in out2

    def test_drinks_with_separately_ordered_food_are_not_the_course(self):
        for drinks in ("料理は当日ご注文！！単品飲み放題コース1650円", "【単品注文でもOK！】100分飲み放題1419円"):
            courses = [{"name": drinks, "price_jpy": 1650}, {"name": "焼肉食べ放題コース", "price_jpy": 3300}]
            self.assertEqual(_pick_course(courses, "dinner", None)["price_jpy"], 3300, drinks)

    def test_food_courses_that_include_drinks_stay_courses(self):
        for name in ("【国産焼肉★全120品食べ放題】（+1650円で飲み放題付）", "単品も選べる全8品 飲み放題付コース",
                     "単品追加OK 焼肉食べ放題＋飲み放題", "2時間飲み放題付き宴会コース"):
            self.assertFalse(_is_drink_or_seat_only(name), name)

    def test_a_course_for_the_other_meal_is_recognised_by_its_name(self):
        for name, meal in (("【ランチタイム限定】焼肉食べ放題", "lunch"), ("午餐套餐", "lunch"), ("Prefix Lunch", "lunch"),
                           ("ディナー限定コース", "dinner"), ("ランチ・ディナー共通コース", None), ("特選コース", None)):
            self.assertEqual(course_meal(name), meal, name)


if __name__ == "__main__":
    unittest.main()
