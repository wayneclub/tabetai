"""A place built around a food the user does not eat must not lead the list."""

import unittest
from argparse import Namespace

from tabetai.application.dietary import built_around
from tabetai.domain.signals import _avoid_info
from test_mixed_search import Search, Seller, listed


def level(food, name="X", cuisine="", menu=()):
    row = {"name": name, "area_genre": "東京 / " + cuisine}
    return _avoid_info(row, {"menu": [{"name": m} for m in menu]}, None, [food])[0]["level"]


class BuiltAroundTest(unittest.TestCase):
    def test_a_shop_that_says_it_uses_none_does_not_have_it(self):
        from tabetai.domain.signals import _avoid_info

        def level(text):
            return _avoid_info({}, {"reviews_recent": [{"title": "", "excerpt": text}]}, None, ["pork"])[0]["level"]

        for text in ("這家店完全不使用豬肉和酒精，僅提供牛肉", "豚肉は一切使用していません。", "豚肉不使用", "No pork, all beef"):
            self.assertEqual(level(text), "none", text)
        for text in ("不使用化學調味料，豬肉很好吃", "豚肉がおいしい。化学調味料不使用", "不吃豬肉的朋友點了雞，我點了豬肉"):
            self.assertEqual(level(text), "present", text)

    def test_every_name_of_a_cuisine_counts(self):
        cases = {
            "beef": ("もつ鍋", "大腸火鍋", "ホルモン", "內臟類", "ハンバーグ", "漢堡排", "ハンバーガー", "涮涮鍋", "牛たん", "シュラスコ", "牛肉料理"),
            "lamb": ("蒙古烤肉", "ジンギスカン"),
            "pork": ("とんかつ", "돈카츠", "餃子"),
            "chicken": ("焼き鳥", "烤雞肉串", "水炊き", "からあげ", "日式炸雞", "雞翅"),
            "fish": ("스시", "ふぐ", "生魚片", "あなご", "鳗鱼饭", "鰻魚"),
        }
        for food, cuisines in cases.items():
            for cuisine in cuisines:
                self.assertEqual(level(food, cuisine=cuisine), "primary", (food, cuisine))

    def test_a_dish_in_the_name_counts(self):
        for name in ("博多牛雜鍋 德永屋 總本店", "博多もつ鍋 徳永屋", "牛かつ もと村", "炸牛排 本店"):
            self.assertEqual(level("beef", name=name), "primary", name)

    def test_other_places_are_left_alone(self):
        for food, name, cuisine in (("beef", "お好み焼き 鶴橋", "お好み焼き"), ("fish", "Wheel of Feeling", "カフェ"),
                                    ("chicken", "とんかつ まい泉", "とんかつ"), ("pork", "鮨 さいとう", "寿司"),
                                    ("lamb", "カフェ", "カフェ")):
            self.assertEqual(level(food, name=name, cuisine=cuisine), "none", name)
        self.assertEqual(level("beef", cuisine="居酒屋", menu=("牛すじ煮込み",)), "present")


class NamedAfterItTest(unittest.TestCase):
    def test_a_side_label_does_not_save_a_place_named_after_the_food(self):
        def refused(name, labels):
            return built_around({"name": name, "area_genre": "祇園 286m / " + labels},
                                Namespace(allergy=None, avoid="beef", no_raw=False, prefer=None))
        self.assertTrue(refused("博多牛雜鍋 德永屋 總本店", "大腸火鍋, 雞翅, 郷土料理"))
        self.assertFalse(refused("德永屋", "大腸火鍋, 雞翅, 郷土料理"))
        self.assertFalse(refused("もつ鍋と海鮮 一慶", "居酒屋 (酒館), 大腸火鍋"))


class RefusedFoodSearchTest(Search):
    HOTPOT = [listed(i, 4.2, 2000, "もつ鍋") for i in range(3)]
    OTHERS = [listed(i, 3.5, 300, f"料理{i}") for i in range(3, 6)]  # too few to fill five cards

    def names(self, rows, **asked):
        return [r["name"] for r in self.search([dict(r) for r in rows], Seller("fifth", {}), **asked)]

    def test_the_main_platform_leaves_such_places_out_too(self):
        found = self.names(self.HOTPOT + self.OTHERS, avoid="beef")
        self.assertFalse({r["name"] for r in self.HOTPOT} & set(found), found)
        self.assertIn(self.HOTPOT[0]["name"], self.names(self.HOTPOT + self.OTHERS))

    def test_a_cuisine_the_user_named_stays(self):
        found = self.names(self.HOTPOT + self.OTHERS, genre="motsunabe", avoid="beef")
        self.assertTrue({r["name"] for r in self.HOTPOT} & set(found))

    def test_the_list_is_not_emptied(self):
        self.assertTrue(self.names(self.HOTPOT, avoid="beef"))


if __name__ == "__main__":
    unittest.main()
