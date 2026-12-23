"""A cuisine said in the traveller's own words is searched and matched."""
from pathlib import Path
import sys
import io
from contextlib import redirect_stdout
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai import cli
from tabetai.domain.cuisines import CUISINES, cuisine_id, japanese_word
from tabetai.domain.regional import FoodIntent
from tabetai.providers.adapters.tabelog import _search_filters
from tabetai.storage.food_catalog import food_catalog


class CuisineNameTest(unittest.TestCase):
    def test_words_in_each_language_become_one_cuisine(self):
        for wanted, words in {
            "tempura": ["天婦羅", "天ぷら", "Tempura", "튀김"],
            "unagi": ["鰻魚", "鰻魚飯", "うなぎ", "eel"],
            "curry": ["咖哩", "咖喱", "カレー"],
            "okonomiyaki": ["大阪燒", "御好燒", "お好み焼き"],
            "yakiniku": ["燒肉", "焼肉", "yakiniku"],
            "gyutan": ["牛舌", "牛タン"],
            "washoku": ["日本料理", "和食", "japanese"],
        }.items():
            for word in words:
                self.assertEqual(cuisine_id(word), wanted, word)

    def test_unknown_words_are_kept_for_the_caller(self):
        self.assertEqual(cuisine_id("ethiopian"), "ethiopian")
        self.assertIsNone(cuisine_id(None))

    def test_the_search_command_accepts_the_word(self):
        with patch("tabetai.providers.registry.Provider.search", return_value={"results": []}) as search, \
                patch.object(sys, "argv", ["tabelog.py", "search", "--area", "上野", "--genre", "咖哩"]), \
                redirect_stdout(io.StringIO()):
            cli.main()
        self.assertEqual(search.call_args.args[0].genre, "curry")

    def test_text_search_providers_get_japanese(self):
        self.assertEqual(japanese_word("yakiniku"), "焼肉")
        self.assertEqual(japanese_word("鰻魚"), "うなぎ")
        self.assertEqual(japanese_word("焼肉 食べ放題"), "焼肉 食べ放題")

    def test_no_word_names_two_cuisines(self):
        words = [word for name, group in CUISINES.items() for word in (name, *group)]
        self.assertEqual(len(words), len(set(words)))
        for word in words:
            self.assertEqual(cuisine_id(word), next(n for n, g in CUISINES.items() if word == n or word in g))

    def test_filter_uses_the_provider_term(self):
        def params(genre):
            return _search_filters(SimpleNamespace(area="上野", genre=genre))[1]
        self.assertEqual(params("curry")["genre_name"], "curry")
        self.assertEqual(params("buffet")["genre_name"], "viking")
        self.assertEqual(params("gyoza")["genre_name"], "gyouza")

    def test_places_with_the_provider_label_match(self):
        features, aliases, _ = food_catalog()
        for genre, label in {
            "curry": "咖喱", "gyoza": "餃子", "okonomiyaki": "大阪燒", "monjayaki": "文字燒",
            "kushiage": "炸串", "motsunabe": "大腸火鍋", "chinese": "中餐", "hamburg_steak": "漢堡排",
            "hamburger": "漢堡", "bistro": "法式小酒館", "bar": "酒吧", "buffet": "西式自助餐",
            "washoku": "日餐", "dessert": "甜食", "ramen": "拉麵/沾麵", "unagi": "鰻魚",
        }.items():
            intent = FoodIntent(genre, features, aliases, {})
            self.assertTrue(intent.matches({"area_genre": "上野站 1m / " + label}), genre)
            self.assertFalse(intent.matches({"area_genre": "上野站 1m / 蕎麥麵"}), genre)


if __name__ == "__main__":
    unittest.main()
