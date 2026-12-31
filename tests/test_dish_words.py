"""Dishes by the names visitors use, and places that must not be offered."""
from unittest import TestCase

from tabetai.application.search.dish import settle
from tabetai.domain.closing_dates import shut_by_name
from tabetai.domain.market_food import BUNDLED, known_genre, search_word
from tabetai.domain.venue import near_the_rest


class DishWordsTest(TestCase):
    def test_dishes_abroad_are_known_in_five_languages(self):
        for market, words in {"HK": "燒鵝 虾饺 har·gow 粥 エッグタルト 완탕면", "KR": "人參雞湯 醬蟹 一隻雞 冷麵 タッカンマリ 족발", "VN": "越南河粉 フォー 쌀국수 pho",
                              "TW": "魯肉飯 ルーロー飯 마라훠궈", "TH": "打拋豬 ガパオ 팟타이 pad·krapow", "US": "龍蝦捲 tacos ベーグル 랍스터롤"}.items():
            for word in words.split():
                genre = settle(None, word.replace("·", " "), market=market)[0]
                self.assertTrue(known_genre(genre), (market, word, genre))

    def test_the_country_decides_what_a_shared_word_means(self):
        self.assertEqual(settle(None, "冷麵", market="KR")[0], "naengmyeon")
        self.assertEqual(settle(None, "fried chicken", market="KR")[0], "korean_chicken")
        self.assertEqual(settle(None, "fried chicken", market="US")[0], "fried_chicken")

    def test_dumplings_of_a_dim_sum_house_are_looked_for_in_one(self):
        self.assertEqual([search_word(key, "HK") for key in ("har_gow", "siu_mai", "dimsum")], ["點心"] * 3)
        self.assertEqual(settle(None, "點心", market="HK")[0], "dimsum")

    def test_every_dish_has_a_japanese_name(self):
        self.assertEqual([key for key, row in BUNDLED.entities.items() if "ja" not in row["labels"]], [])

    def test_japanese_dishes_in_latin_letters_and_korean(self):
        for word, cuisine in (("oyakodon", "yakitori"), ("Chirashi", "sushi"), ("규카츠", "tonkatsu"), ("sara udon", "champon"), ("寿喜锅", "sukiyaki")):
            self.assertEqual(settle(None, word)[0], cuisine, word)

    def test_japanese_dishes_in_chinese(self):
        for word, cuisine, name in (("素麵", "udon", "そうめん"), ("流水素麵", "udon", "流しそうめん"), ("蕎麥冷麵", "soba", None),
                                    ("海膽飯", "kaisendon", None), ("雞翅", "yakitori", "手羽先"), ("魩仔魚", None, "しらす"), ("山豬", "nabe", None)):
            kind, names = settle(word)
            self.assertEqual(kind, cuisine, word)
            if name:
                self.assertEqual(names[0], name)


class NotOfferedTest(TestCase):
    def test_a_name_that_says_the_shop_is_gone(self):
        for name in ("【閉店】ジャンオク 焼肉", "Cafe A (Permanently closed)", "（已歇業）某某小館", "맛집 (폐업)", "※閉店 そば処", "【移転のため閉店】すし"):
            self.assertTrue(shut_by_name(name), name)

    def test_ordinary_names_stay(self):
        for name in ("Closed Kitchen", "焼肉 【個室】 別邸", "【年末年始も営業】海鮮", "Bar (Close to station)", None):
            self.assertFalse(shut_by_name(name), name)

    def test_a_place_far_from_the_others_is_dropped(self):
        near = [{"geo": {"lat": 34.01 + n / 1000, "lng": -118.49}} for n in range(9)]
        far, unknown = {"geo": {"lat": 34.064, "lng": -118.344}}, {"name": "no position"}
        self.assertEqual(near_the_rest([*near, far, unknown]), [*near, unknown])

    def test_a_list_over_a_wide_region_stays_whole(self):
        wide = [{"geo": {"lat": 34 + n / 5, "lng": -118}} for n in range(10)]
        self.assertEqual(near_the_rest(wide), wide)
