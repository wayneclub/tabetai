"""What a card says in the guest's words: script, links, and each review once."""
import unittest
from argparse import Namespace

from tabetai.domain.regional import FoodIntent
from tabetai.localization.i18n import in_traditional_script
from tabetai.presentation.muse.recommendation import _own_page, _review_section


class CardWordsTest(unittest.TestCase):
    def test_simplified_text_is_converted_line_by_line(self):
        self.assertEqual(in_traditional_script("这里是弘大意面店\nネギ炒め大将\n采用特制酱料，老板推荐，然后放松"),
                         "這裡是弘大義大利麵店\nネギ炒め大将\n採用特製醬料，老闆推薦，然後放鬆")
        self.assertEqual(in_traditional_script("皇后公里松板"), "皇后公里松板")

    def test_a_name_that_says_the_cuisine_counts_under_a_wide_label(self):
        ramen = FoodIntent("ramen", {}, {}, {})
        for name, kind, matches in (("Akiba Ramen", "日本料理", True), ("Curry Club", "日本料理", False), ("Steak & Ramen", "ステーキ", False)):
            self.assertEqual(ramen.matches({"name": name, "cuisine": kind, "area_genre": f"KL / {kind}"}), matches, name)

    def test_a_link_is_called_a_menu_only_when_it_is_one(self):
        args = Namespace(lang="zh-TW")
        for url, label in (("https://www.facebook.com/shop", "Facebook"), ("http://instagram.com/shop", "Instagram"),
                           ("https://shop.example/", "餐廳官網")):
            self.assertEqual(_own_page(url, args), label)

    def test_a_review_that_google_repeats_is_shown_once(self):
        args = Namespace(lang="en", genre=None, muse_assist=True)
        info = {"reviews_recent": [{"rating": 5, "excerpt": "Great noodles, and friendly staff."}],
                "google": {"rating": 5, "reviews": 2, "items": [{"rating": 5, "text": "Great noodles, and friendly staff!"},
                                                                {"rating": 4, "text": "Slow but good."}]}}
        page = _review_section(info, None, args, {"name": "Shop", "provider": "google_maps"}, "", None, False)
        self.assertEqual((page.count("Great noodles"), page.count("Slow but good")), (1, 1))


if __name__ == "__main__":
    unittest.main()
