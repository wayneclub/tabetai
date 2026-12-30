"""A label counts the same in every language that Tabelog prints it in."""
from argparse import Namespace
from unittest import TestCase

from tabetai.domain.labels import in_language, in_traditional, traditional
from tabetai.domain.ranking import _genre_class, _genre_tokens, printed_labels
from tabetai.domain.regional import FoodIntent
from tabetai.domain.signals.diet import (_allergy_warnings, _avoid_booking_note_ja, _avoid_info, _avoid_list,
                                         _raw_info)
from tabetai.storage.food_catalog import food_catalog


class LabelTest(TestCase):
    def test_every_language_is_judged_by_one_label(self):
        features, aliases, _ = food_catalog()
        for genre, labels in {
            "sushi": ("寿司", "스시(초밥)"), "ramen": ("拉面", "라멘(라면)"), "unagi": ("Unagi (Eel)",),
            "shabu": ("Shabu shabu (Japanese hotpot)",), "gyoza": ("Dumpling",), "dimsum": ("Dim sum & Yum cha",), "okonomiyaki": ("Okonomiyaki (Japanese savory pancake)",),
            "tonkatsu": ("돈까스",), "tea": ("홍차숍",), "seafood": ("해물", "Seafood"), "crab": ("게",), "hamburg_steak": ("汉堡肉", "함바그"),
        }.items():
            for label in labels:
                row = {"area_genre": "Namba Sta. 136m / " + label}
                self.assertTrue(FoodIntent(genre, features, aliases, {}).matches(row), (genre, label))

    def test_the_traveller_still_sees_the_label_of_the_page(self):
        row = {"name": "x", "area_genre": "난바역 136m / 야키니쿠, 내장구이"}
        self.assertEqual(_genre_tokens(row), ["燒肉", "內臟類"])
        self.assertEqual(printed_labels(row), ["야키니쿠", "내장구이"])
        verdict = _genre_class(row, "yakiniku")
        self.assertEqual((verdict["strict_ok"], verdict["primary"], verdict["tokens"]), (True, "야키니쿠", ["야키니쿠", "내장구이"]))

    def test_other_words_stay_as_they_are(self):
        self.assertEqual([traditional(w) for w in ("和食", "焼肉", "見本")], ["和食", "焼肉", "見本"])
        self.assertEqual(in_traditional(None), "")


    def test_a_kind_of_food_named_in_english_is_shown_in_the_guests_language(self):
        for label, chinese, korean in (("Sichuan", "四川料理", "사천 요리"), ("Steak house", "牛排", "스테이크"), ("Modern British, Restaurant", "英國料理", "영국 요리"),
                                       ("Udon noodle", "烏龍麵", "우동"), ("Restaurant", "", ""), ("Izakaya", "居酒屋", "이자카야")):
            self.assertEqual((in_language(label, "zh-TW"), in_language(label, "ko")), (chinese, korean), label)
        self.assertEqual(in_language("Sichuan, Restaurant", "en"), "Sichuan")
        self.assertEqual([in_language(word, "zh-TW") for word in ("創意料理", "Kaiseki")], ["創意料理", "Kaiseki"])


class DietTest(TestCase):
    def test_an_allergy_is_seen_in_a_label_of_any_language(self):
        for cuisine in ("해물, 게", "Seafood, Crab", "海鲜, 螃蟹"):
            levels = {w["allergen"]: w["level"] for w in _allergy_warnings({"cuisine": cuisine}, None, ["shrimp", "crab"])}
            self.assertEqual(levels, {"shrimp": "category", "crab": "direct"}, cuisine)
        self.assertEqual(_raw_info({"area_genre": "난바역 / 스시(초밥)"})["level"], "primary")

    def test_an_avoided_food_is_found_on_a_japanese_menu(self):
        def level(asked, dish):
            found, = _avoid_info({"name": "x"}, {"menu": [{"name": dish}]}, None, _avoid_list(Namespace(avoid=asked)))
            return found["label"], found["level"]

        for asked, dish in {"螃蟹": "カニ味噌", "花生": "ピーナッツ和え", "內臟": "ホルモン焼き", "香菜": "パクチーサラダ", "起司": "チーズ",
                            "鰻魚": "うなぎ", "생선": "焼き魚", "eel": "鰻の蒲焼", "liver": "レバー"}.items():
            self.assertEqual(level(asked, dish), (asked, "present"))
        self.assertEqual(level("liver", "We deliver fresh food"), ("liver", "none"))
        self.assertEqual(level("eel", "Feel at home"), ("eel", "none"))

    def test_the_note_to_the_restaurant_is_in_japanese(self):
        self.assertEqual(_avoid_booking_note_ja(Namespace(avoid="螃蟹,內臟,cheese,beef")),
                         "かに・ホルモン・チーズ・牛肉は食べられません。ほかの食材の料理でお願いいたします。")
