"""What a card says beside its recommended plan is true of that plan."""
import unittest
from argparse import Namespace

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

    def test_a_date_or_a_meal_is_no_label(self):
        html = self.note(card([self.LUNCH, {"name": "11/27起【晚餐】熟成牛套餐", "price_jpy": 9000}]))
        self.assertIn("熟成牛套餐", html)
        self.assertNotIn(">11<", html)

    def test_heat_is_left_out_when_nothing_measures_it(self):
        self.assertIn("熱度", card([self.LUNCH]))
        self.assertNotIn("熱度", card([self.LUNCH], rating=None, reviews=None, unrated=True))

    def test_a_card_leads_with_a_photo_and_offers_only_real_times(self):
        def shown(days):
            info = {"courses": [], "hero_photo_urls": ["https://img.example/a.jpg", "https://img.example/b.jpg"]}
            return _render_card(1, {"id": "1", "name": "Sample Grill", "url": "https://p.example/1", "area_genre": ""},
                                info, None, ARGS, "", availability_7d=days)

        closed, seated = (shown([{"date": "2099-01-05", "times": times}]) for times in ([], ["19:00"]))
        self.assertIn('class="hero" style="height:168px;background-image:url(\'https://img.example/a.jpg', closed)
        self.assertNotIn("可訂時段", closed)
        self.assertIn("可訂時段", seated)


if __name__ == "__main__":
    unittest.main()
