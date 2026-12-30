"""A vegetarian is shown places with vegetarian food, not the best rated grill."""

import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

from tabetai.application.dietary import apply_memory, built_around, dishes
from tabetai.domain.course_rules import pick_course
from tabetai.domain.cuisines import dish_names
from tabetai.providers.adapters import tabelog
from test_mixed_search import Search, Seller, listed
from unittest.mock import patch


def asked(**more):
    return Namespace(**{**dict(allergy=None, avoid=None, no_raw=False, prefer=None, prefer_vegetarian=True, genre=None), **more})


def place(labels, name="店"):
    return {"name": name, "area_genre": "渋谷 100m / " + labels}


class DietTest(unittest.TestCase):
    def test_a_place_that_is_all_meat_or_fish_is_left_out(self):
        for labels in ("燒肉, 內臟料理", "燒肉, 內臟類, 韓國料理", "壽司", "涮涮鍋, 壽喜燒", "雞肉串燒", "鰻魚"):
            self.assertTrue(built_around(place(labels), asked()), labels)
        for labels in ("義大利料理, 咖啡店", "居酒屋 (酒館), 餃子", "印度料理", "豆腐料理"):
            self.assertFalse(built_around(place(labels), asked()), labels)

    def test_it_stays_when_the_user_named_the_cuisine_or_it_says_vegan(self):
        self.assertFalse(built_around(place("燒肉"), asked(genre="yakiniku")))
        self.assertFalse(built_around(place("壽司", "Vegan Sushi Tokyo"), asked()))
        self.assertFalse(built_around(place("燒肉"), asked(prefer_vegetarian=False)))

    def test_the_host_sees_which_dishes_hold_meat_or_fish(self):
        info = {"menu": [{"name": "和牛カルビ"}, {"name": "鮭の塩焼き"}, {"name": "野菜カレー"}]}
        found = dishes(info, asked())
        self.assertEqual(found["no_conflict_found"], ["野菜カレー"])
        self.assertEqual(set(found["conflict"]), {"和牛カルビ", "鮭の塩焼き"})


class SearchTest(Search):
    GRILL = [listed(i, 4.0, 2000, "燒肉") for i in range(3)]
    OTHERS = [listed(i, 3.7, 500, f"料理{i}") for i in range(3, 9)]
    VEGAN = listed(20, 3.2, 40, "居酒屋 (酒館), 餃子", name="純素居酒屋")
    SWEETS = listed(22, 3.4, 200, "甜甜圈", name="Vegan 甜甜圈")
    LOOSE = listed(21, 3.2, 40, "拉麵", name="黃金之鹽拉麵")

    def names(self, **more):
        self.keywords = []

        def search(_, query):
            self.keywords.append(query.keyword)
            rows = [self.VEGAN, self.LOOSE, self.SWEETS] if query.keyword == "ヴィーガン" else self.GRILL + self.OTHERS
            return [dict(r) for r in rows]

        with patch.object(tabelog.TabelogCatalog, "search", search):
            return [r["name"] for r in self.search([], Seller("fifth", {}), **more)]

    def test_a_vegetarian_place_leads_though_few_have_rated_it(self):
        found = self.names(prefer_vegetarian=True, meal="dinner")
        self.assertEqual(found[0], "純素居酒屋")
        self.assertFalse({r["name"] for r in self.GRILL} & set(found))
        self.assertNotIn("黃金之鹽拉麵", found[:1])

    def test_a_sweet_shop_is_no_dinner(self):
        self.assertNotIn("Vegan 甜甜圈", self.names(prefer_vegetarian=True, meal="dinner"))
        self.assertIn("Vegan 甜甜圈", self.names(prefer_vegetarian=True))

    def test_nobody_else_pays_for_that_search(self):
        found = self.names()
        self.assertNotIn("ヴィーガン", self.keywords)
        self.assertNotIn("純素居酒屋", found)


class HalalTest(Search):
    HALAL = listed(30, None, None, "拉麵", name="HALAL RAMEN TOKYO")
    LOOSE = listed(31, 3.2, 40, "拉麵", name="香香麻辣湯")

    def test_places_that_call_themselves_halal_lead_even_unrated(self):
        def search(_, query):
            others = [listed(i, 3.8, 500, f"料理{i}") for i in range(3, 9)]
            return [dict(r) for r in ([self.HALAL, self.LOOSE] if query.keyword in ("ハラール", "ハラル") else others)]

        with patch.object(tabelog.TabelogCatalog, "search", search):
            found = [r["name"] for r in self.search([], Seller("fifth", {}), prefer="halal")]
        self.assertEqual(found[0], "HALAL RAMEN TOKYO")
        self.assertNotIn("香香麻辣湯", found)

    def test_one_platform_alone_leads_with_them_too(self):
        def search(_, query):
            others = [listed(i, 3.8, 500, f"料理{i}") for i in range(3, 9)]
            return [dict(r) for r in ([self.HALAL] if query.keyword in ("ハラール", "ハラル") else others)]

        with patch.object(tabelog.TabelogCatalog, "search", search):
            found = [r["name"] for r in self.search([], prefer="halal")]
        self.assertEqual(found[0], "HALAL RAMEN TOKYO")

    def test_a_saved_need_looks_for_halal_and_refuses_pork(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "saved.json")
            path.write_text(json.dumps([{"type": "religious_ethical", "ingredient": "halal", "person": "user"}]))
            args = asked(prefer_vegetarian=False)
            apply_memory(args, path)
        self.assertEqual((args.prefer, args.avoid), ("halal", "pork"))
        self.assertFalse(built_around(place("Halal", "HALAL DINING"), args))


class FewVegetarianPlacesTest(Search):
    MEAT = [listed(i, 3.8 - i * .01, 400, "燒肉") for i in range(20)]

    def names(self, answer, **more):
        asked_for = []

        def search(_, query):
            asked_for.append((query.keyword, query.start_page))
            return [dict(r) for r in answer(query)], query.keyword is None and query.start_page < 3

        with patch.object(tabelog.TabelogCatalog, "search_page", search), \
                patch.object(tabelog.TabelogCatalog, "search", lambda catalog, query: search(catalog, query)[0]):
            found = [r["name"] for r in self.search([], prefer="vegetarian", **more)]
        return found, asked_for

    def test_the_search_reads_on_past_a_page_of_grills(self):
        other = [listed(i, 3.6, 300, "義大利料理") for i in range(30, 36)]
        found, asked_for = self.names(lambda q: [] if q.keyword else self.MEAT if q.start_page == 1 else other, search_pages=3)
        self.assertEqual(len(found), 5)
        self.assertIn((None, 2), asked_for)

    def test_vegetarian_places_few_have_rated_fill_the_list(self):
        few = [listed(i, 3.05, 3, "蔬菜料理, 咖啡廳") for i in range(40, 43)]
        known = listed(50, 3.3, 60, "日本料理", name="精進料理 阿じろ")
        found, _ = self.names(lambda q: ([known] if q.keyword == "精進料理" else few) if q.keyword else self.MEAT)
        self.assertEqual(found[0], "精進料理 阿じろ")
        self.assertEqual(set(found), {"精進料理 阿じろ", *(r["name"] for r in few)})

    def test_an_eel_shop_filed_under_japanese_food_is_left_out(self):
        self.assertTrue(built_around(place("日本料理, 鰻魚, 海鮮", "祇園 鰻 川藤"), asked()))
        self.assertTrue(built_around(place("居酒屋 (酒館), 螃蟹, 海鮮", "Kanizammai"), asked()))
        self.assertFalse(built_around(place("居酒屋 (酒館), 海鮮, 蔬菜料理"), asked()))
        self.assertFalse(built_around(place("日本料理, 鰻魚", "川藤"), asked()))
        self.assertFalse(built_around(place("精進料理, 日本料理", "魚三"), asked()))


class AskedDishTest(unittest.TestCase):
    COURSES = [{"name": "八坂套餐", "price_jpy": 6000, "meal": "dinner"},
               {"name": "【黑毛和牛】壽喜燒套餐", "price_jpy": 8000, "meal": "dinner"}]

    def pick(self, **more):
        return pick_course(self.COURSES, "dinner", None, None, None, None, usual=6000, **more)["price_jpy"]

    def test_the_plan_is_the_one_with_the_asked_dish(self):
        self.assertEqual(self.pick(), 6000)
        self.assertEqual(self.pick(dish=("すき焼き", "壽喜燒")), 8000)
        self.assertEqual(self.pick(dish=("おでん",)), 6000)

    def test_a_cuisine_that_is_one_dish_counts_as_the_dish(self):
        self.assertIn("すき焼き", dish_names("sukiyaki"))
        self.assertEqual(dish_names("izakaya"), ())
        self.assertEqual(dish_names(None), ())

    def test_a_dearer_course_with_the_dish_does_not_break_the_budget(self):
        self.assertEqual(pick_course(self.COURSES, "dinner", 7000, None, None, None, dish=("壽喜燒",))["price_jpy"], 6000)

    def test_what_the_user_cannot_eat_still_comes_first(self):
        self.assertEqual(self.pick(dish=("壽喜燒",), avoid=["beef"]), 6000)


class SavedDietTest(unittest.TestCase):
    def saved(self, ingredient, kind="religious_ethical"):
        args = asked(prefer_vegetarian=False)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "preferences.json"
            path.write_text(json.dumps([{"type": kind, "ingredient": ingredient}]), encoding="utf-8")
            apply_memory(args, path)
        return args

    def test_a_saved_diet_counts_in_any_wording(self):
        for word in ("素食", "吃素", "蛋奶素", "全素", "vegetarian", "vegan"):
            self.assertTrue(self.saved(word).prefer_vegetarian, word)
            self.assertIsNone(self.saved(word).avoid, word)
        for word in ("清真", "halal"):
            self.assertEqual((self.saved(word).prefer, self.saved(word).avoid), ("halal", "pork"), word)
        for word, food in (("不吃牛", "beef"), ("不吃豬肉", "pork"), ("no_pork", "pork"), ("不吃海鮮", "seafood")):
            self.assertEqual(self.saved(word).avoid, food, word)
        self.assertTrue(self.saved("不吃生食").no_raw)

    def test_what_no_search_can_check_is_passed_on(self):
        for word in ("全素", "不喝酒", "五辛"):
            self.assertEqual([row["ingredient"] for row in self.saved(word).saved_needs], [word])
            self.assertIsNone(self.saved(word).avoid, word)


if __name__ == "__main__":
    unittest.main()
