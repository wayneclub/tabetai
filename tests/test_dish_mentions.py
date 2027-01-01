"""Dishes that guests name, read from real reviews of each market."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.storage.dish_mentions import card_dishes, dish_line, named_dishes


def names(texts, ratings=(), lang="zh-TW", **rest):
    return {x.get("labels", {}).get(lang, x["name"]): x["mentions"] for x in named_dishes(texts, ratings, **rest)}


class NamedDishesTest(unittest.TestCase):
    def test_a_known_dish_is_found_in_every_market_language(self):
        self.assertEqual(names(["우삼겹이랑 된장찌개 맛있어요"])["韓式大醬湯"], 1)
        self.assertEqual(names(["The fish and chips were superb"]), {"炸魚薯條": 1})
        self.assertEqual(names(["薄皮鮮蝦餃 蝦餃皮薄餡靚", "蝦餃好食"]), {"蝦餃": 2})
        self.assertEqual(names(["The best Pad Thai in town", "ผัดไทยอร่อยค่ะ"]), {"泰式炒河粉": 2})

    def test_ambiguous_chicken_rice_is_a_raw_review_mention(self):
        row, = named_dishes(["Best chicken rice ever"])
        self.assertEqual(row["name"], "chicken rice")
        self.assertNotIn("food_id", row)
        self.assertNotIn("labels", row)

    def test_the_shops_own_menu_line_is_found_without_size_and_mark(self):
        menu = [{"name": "👍설레임 삼겹살(180g)"}, {"name": "미나리삼겹살(170g)"}, {"name": "야채곱창"}, {"name": "Sides"}]
        found = named_dishes(["미나리삼겹살 시켜먹었음", "야채곱창 먹었는데", "sides were cold"], menu=menu)
        self.assertEqual([x["name"] for x in found], ["미나리삼겹살(170g)", "야채곱창"])
        self.assertEqual(dish_line("👍설레임 삼겹살(180g)"), "설레임 삼겹살")

    def test_a_menu_alone_recommends_nothing(self):
        self.assertEqual(named_dishes(["사장님이 친절하세요"], menu=[{"name": "김치찌개"}]), [])

    def test_one_review_counts_once_and_the_longest_name_wins(self):
        self.assertEqual(names(["醬油拉麵很香，醬油拉麵必點"]), {"醬油拉麵": 1})

    def test_the_rating_is_split_and_a_dish_of_only_bad_visits_is_left_out(self):
        found = named_dishes(["蝦餃好", "蝦餃一般", "燒賣很差"], [5, 2, 1])
        self.assertEqual([(x["mentions"], x["positive"], x["mixed"]) for x in found], [(2, 1, 1)])

    def test_a_dish_that_was_not_eaten_a_shop_name_and_a_cuisine_do_not_count(self):
        self.assertEqual(names(["배불러서 김치찌개를 못 먹어서 아쉽"]), {})
        self.assertEqual(names(["Golden Pizza is friendly"], shop=("Golden Pizza",)), {})
        self.assertEqual(names(["喜歡廣東料理和飲茶"]), {})

    def test_an_everyday_word_is_not_a_dish(self):
        self.assertEqual(names(["친절하게 구워 주시고 맛있어요", "가격 차이가 없고 누가 먹어도", "선데이 브런치"]), {})
        self.assertEqual(len(names(["吃八寸披薩，前菜普通"])), 1)
        self.assertEqual(names(["食事の最中に席を移動、クルマで行ける、また来るかしら"]), {})
        self.assertEqual(names(["The savory broth"]), {})

    def test_unregistered_thai_word_can_be_observed_on_its_own_menu_without_identity(self):
        rows = named_dishes(["ข้าวมันไก่อร่อย"], menu=[{"name": "ข้าวมันไก่"}])
        row, = rows
        self.assertEqual(row["name"], "ข้าวมันไก่")
        self.assertNotIn("food_id", row)
        self.assertNotIn("labels", row)

    def test_a_chinese_word_is_not_shown_as_the_japanese_dish_of_that_spelling(self):
        self.assertEqual(named_dishes(["山東煎餅很香"])[0]["written"], "煎餅")
        from tabetai.presentation.muse.recommendation import _dish_name
        tea, = named_dishes(["乌龙茶好喝"])
        self.assertEqual(_dish_name(tea, "zh-TW"), "乌龙茶")
        self.assertNotIn("food_id", tea)
        self.assertNotIn("labels", tea)

    def test_stored_thai_label_of_the_same_identity_combines_review_mentions(self):
        row, = named_dishes(["Pad Thai was superb", "ผัดไทยอร่อยค่ะ"])
        self.assertEqual(row["food_id"], "pad_thai")
        self.assertEqual(row["mentions"], 2)
        self.assertEqual(row["labels"]["zh-TW"], "泰式炒河粉")

    def test_the_card_keeps_them_beside_what_google_reviews_praise(self):
        from argparse import Namespace
        from tabetai.presentation.muse.recommendation import _must_order_section
        info = {"reviews_recent": [{"rating": 5, "excerpt": "蝦餃好"}],
                "google": {"dish_mentions": [{"name": "おでん", "mentions": 1, "positive": 1, "mixed": 0}]}}
        html = _must_order_section("", info, {"provider": "openrice", "name": "A", "url": "https://x.example/"}, {},
                                   Namespace(lang="zh-TW"))
        self.assertIn("<span>蝦餃</span>", html)
        self.assertIn("<span>關東煮</span>", html)

    def test_google_reviews_join_once(self):
        info = {"reviews_recent": [{"rating": 5, "excerpt": "蝦餃好"}],
                "google": {"items": [{"rating": 5, "original_text": "蝦餃讚"}]}}
        self.assertEqual(card_dishes({"provider": "openrice", "name": "A", "url": "https://x.example/"}, info)[0]["mentions"], 2)
        self.assertEqual(card_dishes({"provider": "google_maps", "name": "A", "url": "https://www.google.com/maps/place/a"},
                                     info)[0]["mentions"], 1)


if __name__ == "__main__":
    unittest.main()
