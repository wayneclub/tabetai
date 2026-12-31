"""An allergen is found in the menu languages of every country Tabi searches."""
import argparse
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.domain.food_policy import check_text, constraint
from tabetai.domain.signals import _allergy_warnings
from tabetai.domain.signals.diet import _ALLERGENS

NAMED = {
    "shrimp": "새우튀김|炒虾仁|ต้มยำกุ้ง|Salade de crevettes|Gambas al ajillo|Spaghetti ai gamberi|Garnelen vom Grill|Gỏi tôm|Nasi goreng udang",
    "crab": "간장게장|ปูผัดผงกะหรี่|Salade de crabe|Chilli crab",
    "shellfish": "蚵仔煎|蛤蜊湯|바지락칼국수|Moules frites|Spaghetti alle vongole|หอยทอด",
    "fish": "酸菜鱼|연어덮밥|Saumon grillé|Tonno e fagioli|ปลาเผา|Ikan bakar",
    "peanut": "땅콩소스|Satay chicken|Sauce aux cacahuètes|ถั่วลิสงคั่ว",
    "egg": "계란찜|ไข่เจียว|Œuf mayonnaise|Tortilla de huevos|Spiegelei",
    "milk": "치즈돈까스|奶油義大利麵|Burrata|Quesadilla de queso|Käsespätzle|バターコーン",
    "wheat": "칼국수|小麦面包|Pizza Margherita|Bánh mì",
    "soy": "순두부찌개|豆漿|เต้าหู้ทอด",
    "sesame": "참기름비빔밥|麻油雞|Hummus",
    "nuts": "호두과자|腰果雞丁|Tarte aux noisettes|Pistachio gelato",
    "beef": "한우구이|Bœuf bourguignon|Phở bò|Bistecca alla fiorentina",
    "pork": "삼겹살|滷肉飯|หมูกระทะ|Jamón ibérico|Schweinshaxe",
    "chicken": "삼계탕|ข้าวมันไก่|Poulet rôti|Cơm gà",
    "buckwheat": "메밀국수|Galette de sarrasin",
    "seafood": "오징어볶음|Fruits de mer|花枝丸|새우튀김",
    "crustacean": "랍스터|Homard bleu|小龙虾",
}
OTHER = {
    "egg": ["Grilled eggplant", "ชานมไข่มุก"], "milk": ["Seafood platter", "Butternut squash", "ขนมไทย"],
    "fish": ["Fortune cookie of la Fortuna", "魚香茄子"], "shellfish": ["かき氷", "かき揚げ", "貝果"],
    "chicken": ["Sayur bayam"], "pork": ["Porcini risotto", "หมู่บ้าน"], "nuts": ["Gnocchi"], "wheat": ["좋은 곳이라면 추천"],
}


class LanguageTest(unittest.TestCase):
    def test_a_menu_in_any_language_names_the_allergen(self):
        for allergen, items in NAMED.items():
            rule = constraint("allergy", allergen, source="test")
            for item in items.split("|"):
                with self.subTest(allergen=allergen, item=item):
                    self.check(allergen, rule, item)

    def check(self, allergen, rule, item):
        self.assertEqual(check_text(rule, item)["outcome"], "conflict")
        self.assertEqual([w["level"] for w in _allergy_warnings({"menu": [{"name": item}]}, None, [allergen])], ["direct"])

    def test_a_word_that_only_contains_the_name_is_no_hit(self):
        for allergen, items in OTHER.items():
            rule = constraint("allergy", allergen, source="test")
            for item in items:
                with self.subTest(allergen=allergen, item=item):
                    self.assertNotEqual(check_text(rule, item)["outcome"], "conflict")
                    self.assertEqual(_allergy_warnings({"menu": [{"name": item}]}, None, [allergen]), [])

    def test_a_seafood_label_warns_of_shellfish(self):
        self.assertEqual([w["level"] for w in _allergy_warnings({"categories": ["French", "Seafood"]}, None, ["shellfish"])], ["category"])

    def test_nothing_found_is_never_called_safe(self):
        found = check_text(constraint("allergy", "shrimp", source="test"), "Salade verte")
        self.assertEqual((found["outcome"], found["reason"]), ("requires_confirmation", "not_detected_is_not_safe"))

    def test_every_word_is_long_enough_to_mean_the_food(self):
        for key, (_, _, words, _) in _ALLERGENS.items():
            for word in words:
                with self.subTest(key=key, word=word):
                    self.assertTrue(word.strip() and (not word.isascii() or len(word) > 2))


class SweetShopTest(unittest.TestCase):
    def sweets(self, label, **asked):
        from tabetai.application.recommendation.candidates import _Discovery
        search = _Discovery.__new__(_Discovery)
        search.args = argparse.Namespace(**{"genre": None, "dish": None, "keyword": None, "time": "19:00", "meal": None, **asked})
        return search.only_sweets({"name": "x", "area_genre": f"新宿 / {label}"})

    def test_a_bakery_does_not_lead_dinner(self):
        for label in ("麵包", "蛋糕, 巧克力", "冰淇淋", "意式冰淇淋/冰淇淋", "ジェラート", "Bakery"):
            self.assertTrue(self.sweets(label))
            self.assertTrue(self.sweets(label, time=None))
        for label in ("拉麵", "法式料理, 蛋糕", ""):
            self.assertFalse(self.sweets(label))

    def test_a_cafe_gives_way_only_in_the_evening(self):
        self.assertTrue(self.sweets("咖啡店, 麵包"))
        self.assertTrue(self.sweets("咖啡店", time=None, meal="dinner"))
        self.assertFalse(self.sweets("咖啡店", time="12:00"))
        self.assertFalse(self.sweets("咖啡店", time=None))

    def test_it_stays_when_asked_for_or_between_meals(self):
        self.assertFalse(self.sweets("麵包", genre="bakery"))
        self.assertFalse(self.sweets("麵包", keyword="可頌"))
        self.assertFalse(self.sweets("麵包", time="15:00"))
        self.assertFalse(self.sweets("麵包", time="09:00"))


if __name__ == "__main__":
    unittest.main()
