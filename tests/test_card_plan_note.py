"""What a card says beside its recommended plan is true of that plan."""
import os
import subprocess
import sys
import unittest
from argparse import Namespace
from pathlib import Path

from tabetai.presentation.muse.recommendation import _render_card

ARGS = Namespace(lang="zh-TW", date=None, time=None, people=2, budget=None, meal=None, genre="steak")


def card(courses, **row):
    row = {"id": "1", "name": "Sample Grill", "rating": 3.6, "reviews": 300, "url": "https://tabelog.com/tokyo/A1/A2/1/",
           "area_genre": "Ginza / Steak", "available_times": [], **row}
    return _render_card(1, row, {"courses": courses}, courses[0] if courses else None, ARGS, "")


class PlanNoteTest(unittest.TestCase):
    LUNCH = {"name": "ステーキランチ", "price_jpy": 7000}

    def note(self, html):
        """The recommended plan alone. The pills above it and the menu below it are about the whole place."""
        return html[html.index("¥7,000"):html.index('class="menuwrap"')]

    def test_free_drinks_of_another_plan_are_not_said_of_this_one(self):
        party = {"name": "宴会プラン 飲み放題付き", "price_jpy": 9000}
        self.assertNotIn("喝到飽", self.note(card([self.LUNCH, party])))
        self.assertIn("喝到飽", self.note(card([{**self.LUNCH, "name": "ランチ 飲み放題付き"}, party])))

    def test_another_plan_is_listed_only_in_the_menu(self):
        html = card([self.LUNCH, {"name": "11/27起【晚餐】熟成牛套餐", "price_jpy": 9000}])
        self.assertNotIn("熟成牛套餐", self.note(html))
        self.assertEqual(html.count("熟成牛套餐"), 1)

    def test_the_card_shows_the_match_score_it_is_given(self):
        photo = {"photo_url": "https://img.example/a.jpg"}
        self.assertIn("推薦度 87", card([self.LUNCH], score=87.4, **photo))
        self.assertNotIn("推薦度", card([self.LUNCH], **photo))

    def test_the_same_card_is_the_same_bytes_in_every_run(self):
        code = ("import sys; sys.path[:0] = sys.argv[1:]; from test_card_plan_note import card, PlanNoteTest as T; import hashlib;"
                "print(hashlib.sha256(card([T.LUNCH, {'name': 'Dinner', 'price_jpy': 9000}]).encode()).hexdigest())")
        here = Path(__file__).resolve().parent
        runs = {subprocess.run([sys.executable, "-c", code, str(here), str(here.parent / "src")], check=True, text=True,
                               capture_output=True, env={**os.environ, "PYTHONHASHSEED": seed}).stdout for seed in "12"}
        self.assertEqual(len(runs), 1)

    def test_heat_keeps_its_slot_when_nothing_measures_it(self):
        self.assertIn("熱度", card([self.LUNCH]))
        missing = card([self.LUNCH], rating=None, reviews=None, unrated=True)
        self.assertIn('>熱度</span><span class="st-v">—</span>', missing)
        self.assertNotIn(">平均<", missing)  # nobody states a spend: no empty cell

    def test_a_card_leads_with_a_photo_and_offers_only_real_times(self):
        def shown(days):
            info = {"courses": [], "hero_photo_urls": ["https://img.example/a.jpg", "https://img.example/b.jpg"]}
            return _render_card(1, {"id": "1", "name": "Sample Grill", "url": "https://p.example/1", "area_genre": ""},
                                info, None, ARGS, "", availability_7d=days, show_booking=True)

        closed, seated = (shown([{"date": "2099-01-05", "times": times}]) for times in ([], ["19:00"]))
        self.assertLess(closed.index("background-image:url('https://img.example/a.jpg"), closed.index("background-image:url('https://img.example/b.jpg"))
        self.assertNotIn("可訂時段", closed)
        self.assertIn('aria-label="可訂時段"', seated)
        self.assertNotIn(">可訂時段<", seated)  # the calendar is open, with no button above it

    def test_a_place_too_far_to_walk_shows_kilometres(self):
        far, near = (card([], area_genre=f"Kita Sta. {metres}m / Cafe") for metres in (4117, 1900))
        self.assertIn("4.1 km", far)
        self.assertNotIn("51分鐘", far)
        self.assertIn("24分鐘", near)

    def test_a_card_says_that_nothing_is_sold_online(self):
        args = Namespace(**{**vars(ARGS), "date": "2099-01-05", "time": "19:00"})
        row = {"id": "1", "name": "Sample Grill", "url": "https://p.example/1", "area_genre": ""}
        day = {"date": "2099-01-05", "times": [], "status": "unsupported", "reason": "no_online_booking"}
        html = _render_card(1, row, {"courses": []}, None, args, "", availability_7d=[day])
        self.assertIn("不可網路訂位", html)


if __name__ == "__main__":
    unittest.main()
