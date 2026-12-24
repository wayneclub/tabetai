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
from tabetai.application.dietary import _mentioned
from tabetai.providers.adapters import hotpepper, ikyu, tablecheck, tabelog
from tabetai.providers.adapters.tabelog import _search_filters
from tabetai.storage.food_catalog import dish_names, food_catalog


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

    def test_cuisines_from_the_platforms_own_lists(self):
        def params(genre):
            return _search_filters(SimpleNamespace(area="上野", genre=cuisine_id(genre)))[1]
        for word, name in {"關東煮": "RC0108", "おでん": "RC0108", "法式料理": "french", "西班牙料理": "spain",
                           "越南菜": "RC040202", "章魚燒": "RC010911", "迴轉壽司": "RC010202"}.items():
            self.assertEqual(params(word)["genre_name"], name, word)
        # No such category: the search reads shop names, so the short word inside the parent category.
        self.assertEqual((params("懷石料理")["sw"], params("懷石料理")["genre_name"]), ("懐石", "japanese"))
        self.assertEqual(params("韓國料理")["genre_name"], "korea")
        self.assertNotIn("sw", params("韓國料理"))

    def test_every_platform_code_belongs_to_a_known_cuisine(self):
        for table in (hotpepper._GENRE_PAGES, ikyu._GENRE_FEATURES, tablecheck._CUISINES, tabelog._GENRES, tabelog.GENRE_KEYWORDS):
            self.assertLessEqual(set(table), set(CUISINES))

    def test_dishes_the_platforms_list_are_known(self):
        known = dish_names()
        for name in ("おでん", "ガパオ", "部隊鍋", "羅宋湯", "カルボナーラ", "藁焼き", "打拋飯", "Soup curry"):
            self.assertIn(name, known)
        self.assertEqual(_mentioned(["スパイスが効いた一皿"]), [])
        self.assertEqual(_mentioned(["名物のパイ"]), ["パイ"])

    def test_everyday_japanese_and_yoshoku_dishes_are_known(self):
        known = dish_names()
        for name in """こづゆ しもつかれ 冷汁うどん くさや ぶり大根 へしこ おやき 栗きんとん てこね寿司 ふなずし 岩国寿司
                いきなり団子 ごまだしうどん 筑前煮 きんぴら 南蛮漬け 赤だし 玉子豆腐 葛きり 田作り 幽庵焼き 酒蒸し 松皮造り 野沢菜 茶碗蒸し 若竹煮 桜鍋 柳川鍋 うざく 白焼き 八寸 向付
                ポークソテー チキンカツ カニクリームコロッケ ピラフ チキンライス ミックスフライ ビーフストロガノフ ハムカツ""".split():
            self.assertIn(name, known)

    def test_a_menu_spelling_finds_the_same_dish(self):
        for text in ("カツオのタタキ", "鯖の塩焼", "鶏から揚", "寄せなべ", "だし巻たまご", "みそ汁", "茶わんむし", "焼きとり", "カツ力レー"):
            self.assertEqual(_mentioned([text])[0], text)

    def test_an_ingredient_and_a_way_to_cook_it_make_a_dish(self):
        for text in ("メカジキのソテー", "牛肉とナスの炒め物", "海老と明太子の丼", "いわしの梅しそ焼き", "豚の角煮", "函館丼", "親子重", "えのきバター", "岩魚塩焼き", "焼き帆立", "骨付きラム", "オニオンスライス"):
            self.assertEqual(_mentioned([f"人気は{text}です"]), [text])

    def test_a_chinese_review_keeps_its_dishes_apart(self):
        self.assertEqual(set(_mentioned(["豚骨拉麵和天婦羅都好吃"])), {"豚骨拉麵", "天婦羅"})
        self.assertEqual(set(_mentioned(["推薦牛丼與味噌湯"])), {"牛丼", "味噌湯"})
        self.assertEqual(_mentioned(["這碗丼的份量很大"]), [])

    def test_ordinary_prose_names_no_dish(self):
        for text in ("おもしろい店でもちろん満足", "薄くスライスした", "丁寧かつ繊細", "鶏の専門店で天気もよい", "こんがりきつね色", "肉汁があふれる", "魅力ある店", "とりあえず乾杯", "鶏の量が重い", "干し草の香り", "おいしい丼", "肉の専門店", "鳥居の先", "マグロは新鮮で焼きも良い"):
            self.assertEqual(_mentioned([text]), [], text)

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
