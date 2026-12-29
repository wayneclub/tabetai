"""A wish such as "late at night" gives dishes to look for abroad, never a fact about a restaurant."""
import json
from pathlib import Path
import unittest

from tabetai.application.food.world import suggestions
from tabetai.domain import food_situations
from tabetai.domain.market_food import BUNDLED
from tabetai.domain.regional_profiles import concerns, profile

DATA = json.loads((Path(food_situations.__file__).resolve().parents[1] /
                   "knowledge/food-situations.json").read_text(encoding="utf-8"))
MARKETS = ("TW", "KR", "US")


def ask(market, topic, area=None, **more):
    return suggestions(BUNDLED, {"market": market, "area": area}, "zh-TW", topic=topic, **more)


def ids(result):
    return [row["id"] for row in result["directions"]]


class SituationTest(unittest.TestCase):
    def test_every_wish_has_directions_in_each_market(self):
        self.assertEqual(set(DATA["markets"]), set(MARKETS))
        for market in MARKETS:
            self.assertEqual(set(DATA["markets"][market]), set(DATA["situations"]))
            for wish in DATA["situations"]:
                self.assertGreaterEqual(len(ids(ask(market, wish))), 2, (market, wish))

    def test_dishes_come_from_the_checked_local_list(self):
        for market, wishes in DATA["markets"].items():
            for wish, dishes in wishes.items():
                self.assertEqual(len(dishes), len(set(dishes)), (market, wish))
                self.assertLessEqual(set(dishes), set(BUNDLED.markets[market]["picks"]), (market, wish))
                for dish in dishes:
                    self.assertTrue(profile(dish), dish)  # Its allergens are known, so exclusions work.

    def test_a_word_means_one_wish_and_is_not_a_food(self):
        seen = {}
        for wish, row in DATA["situations"].items():
            for word in (wish, *row["words"]):
                self.assertEqual(seen.setdefault(word.casefold(), wish), wish, word)
                self.assertNotIn(word.casefold(), BUNDLED.index, word)

    def test_readers_words_find_the_wish(self):
        for word, wish in (("宵夜", "late_night"), ("야식", "late_night"), ("带小孩", "with_children"),
                           ("帶小孩", "with_children"), ("約會", "date"), ("一個人", "solo"), ("聚餐", "group"),
                           ("清爽", "light"), ("Late Night", "late_night"), ("下酒", "with_drinks")):
            self.assertEqual(food_situations.identify(word), wish, word)
        self.assertIsNone(food_situations.identify("牛肉麵"))

    def test_unfit_dishes_stay_out(self):
        for market in MARKETS:
            wishes = DATA["markets"][market]
            for dish in wishes["with_children"]:
                self.assertFalse(BUNDLED.features(dish) & {"alcohol", "spicy", "raw", "coffee"}, dish)
            for dish in (*wishes["light"], *wishes["tired"]):
                self.assertFalse(BUNDLED.features(dish) & {"rich", "spicy", "alcohol"}, dish)
            self.assertTrue(all("spicy" in BUNDLED.features(d) for d in wishes["spicy"]) or market == "TW")

    def test_exclusions_still_win(self):
        for market in MARKETS:
            for wish in DATA["situations"]:
                for key, unwanted in (("no_pork", "pork"), ("shellfish", "shellfish"), ("beef", "beef")):
                    result = ask(market, wish, rules=[{"key": key, "hard": True}])
                    self.assertTrue(result["requires_menu_check"])
                    for dish in ids(result):
                        self.assertNotIn(unwanted, BUNDLED.features(dish) | concerns(dish), (market, wish, key))

    def test_the_answer_says_what_to_confirm(self):
        result = ask("KR", "宵夜")
        self.assertEqual(result["situation"], {"id": "late_night", "scope": "typical_dish", "confirm": "opening_hours"})
        self.assertNotIn("situation", ask("KR", "coffee"))

    def test_the_city_comes_first_and_other_topics_are_unchanged(self):
        self.assertEqual(ids(ask("TW", "solo", "嘉義"))[0], "turkey_rice")
        self.assertEqual(ids(ask("KR", "清爽", "首爾"))[0], "juk")
        self.assertEqual(ids(ask("US", "約會", "紐約"))[0], "steak")
        self.assertTrue(ids(ask("KR", "咖啡")))

    def test_a_market_without_wishes_answers_as_before(self):
        self.assertEqual(ask("FR", "宵夜")["status"], "no_match")
        self.assertTrue(ids(ask("FR", "暖胃")))
