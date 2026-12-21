"""Course picking / value scoring regressions from the Shinjuku yakiniku run:
a yakitori skewer, a drink-only plan, and lunch-priced value scoring must
not win a dinner yakiniku recommendation."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from types import SimpleNamespace
from tabetai.domain.ranking import _pick_course, _pick_menu_fallback, _score_ctx, _score_parts
from tabetai.localization.translate import render_access


def test_menu_fallback_skewers_only_returns_none():
    info = {"menu": [{"name": "皮", "price_jpy": 300}, {"name": "雞肉", "price_jpy": 350}]}
    assert _pick_menu_fallback(info, "dinner", None) is None


def test_drink_only_course_not_picked_over_set():
    courses = [{"name": "超便宜無限暢飲（3小時）", "price_jpy": 1470},
               {"name": "常規套餐（含無限暢飲）", "price_jpy": 5000},
               {"name": "黑毛和牛上等拌飯", "price_jpy": 2500}]
    assert _pick_course(courses, "dinner", None)["price_jpy"] == 5000


def test_dinner_value_uses_dinner_budgets():
    pool = [{"rating": 3.4, "budget_lunch_low": 1000, "budget_dinner": "JPY 4,000"},
            {"rating": 3.4, "budget_lunch_low": 2000, "budget_dinner": "JPY 6,000"}]
    assert _score_ctx(pool, "dinner")["price_median"] == 6000


def test_genre_conflict_yakitori_partial_match():
    args = SimpleNamespace(genre="yakiniku", time="19:00", budget=None)
    r = {"name": "爐端燒鳥 鶏彩", "rating": 3.42, "reviews": 450,
         "area_genre": "新宿/焼肉", "available_times": ["19:00"]}
    assert _score_parts(r, args, 3000, {"mean_rating": 3.3, "prices": [3000]})["genre_match"] == 0.3


def test_access_broken_fragments_cleaned():
    out = render_access("地鐵新宿三丁目站步行1分鐘；（、車站步行5分鐘", "zh-TW")
    assert "（" not in out and "車、" not in out
    out2 = render_access("新宿站（南口）步行7分鐘；（460米）南新宿站步行6分鐘", "zh-TW")
    assert "460" not in out2
