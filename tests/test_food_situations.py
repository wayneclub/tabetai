"""A wish such as "late at night" gives dishes to look for abroad, never a fact about a restaurant."""
import json
from pathlib import Path
import re
import unittest

from tabetai.application.food.world import suggestions
from tabetai.domain import food_situations
from tabetai.domain.cuisines import CUISINES
from tabetai.domain.market_food import BUNDLED
from tabetai.domain.regional_profiles import concerns, profile
from tabetai.domain.signals.preferences import _PREF_DEFS
from tabetai.providers.geography.tabelog_areas import PREFECTURES
from tabetai.storage.food_catalog import names_of
from tests.test_food_guide import guide

DATA = json.loads((Path(food_situations.__file__).resolve().parents[1] /
                   "knowledge/food-situations.json").read_text(encoding="utf-8"))
MARKETS = ("TW", "KR", "US")
WISHES = set(DATA["situations"]) - {"sweet_break"}  # Abroad the dessert topic answers it.


def ask(market, topic, area=None, **more):
    return suggestions(BUNDLED, {"market": market, "area": area}, "zh-TW", topic=topic, **more)


def ids(result):
    return [row["id"] for row in result["directions"]]


class SituationTest(unittest.TestCase):
    def test_every_wish_has_directions_in_each_market(self):
        self.assertEqual(set(DATA["markets"]), set(BUNDLED.markets) - {"JP"})  # Japan has its own table.
        for market in MARKETS:
            self.assertEqual(set(DATA["markets"][market]), WISHES)
            for wish in WISHES:
                self.assertGreaterEqual(len(ids(ask(market, wish))), 2, (market, wish))

    def test_other_countries_answer_the_common_wishes(self):
        common = {"group", "date", "solo", "budget", "quick", "with_children", "with_elders", "special", "with_drinks"}
        for market, wishes in DATA["markets"].items():
            self.assertLessEqual(common, set(wishes), market)
            self.assertLessEqual(set(wishes), WISHES, market)
            for wish in wishes:
                self.assertTrue(ids(ask(market, wish)), (market, wish))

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
        for market, wishes in DATA["markets"].items():
            for dish in wishes["with_children"]:
                self.assertFalse(BUNDLED.features(dish) & {"alcohol", "spicy", "raw", "coffee"}, dish)
            for dish in (*wishes.get("light", ()), *wishes.get("tired", ())):
                self.assertFalse(BUNDLED.features(dish) & {"rich", "spicy", "alcohol"}, dish)
            self.assertTrue(all("spicy" in BUNDLED.features(d) for d in wishes.get("spicy", ())) or market == "TW")

    def test_exclusions_still_win(self):
        for market in DATA["markets"]:
            for wish in WISHES:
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

    def test_a_wish_that_no_listed_dish_suits_stays_open(self):
        self.assertEqual(ask("FR", "想吃辣")["status"], "no_match")
        self.assertTrue(ids(ask("FR", "暖胃")))


PAGE = (Path(__file__).resolve().parents[1] / "integrations/muse/FOOD-TOPOLOGY.md").read_text(encoding="utf-8")
ROWS = {"Light": ["light"], "Warming": ["warming"], "Hot or muggy": ["hot_day"], "Tired": ["tired"], "Rich": ["rich"],
        "Spicy": ["spicy"], "With drinks": ["with_drinks"], "Group": ["group"], "With children": ["with_children"],
        "With older": ["with_elders"], "Date or": ["date"], "High-end": ["special"], "Alone": ["solo"],
        "Cheap": ["budget", "quick"], "Late at night": ["late_night"], "A break": ["sweet_break"]}


class JapanTest(unittest.TestCase):
    def genres(self, wish, place=None):
        return [row["genre"] for row in food_situations.in_japan(wish, place)[1] if "genre" in row]

    def test_the_command_and_the_page_give_the_same_cuisines(self):
        rows = [line for line in PAGE.splitlines() if line.startswith("| ") and "`" in line]
        for start, wishes in ROWS.items():
            row = next(line for line in rows if line.startswith(f"| {start}"))
            page = re.findall(r"`([a-z_]+)`", row.split("--prefer")[0])
            for wish in wishes:
                self.assertEqual(self.genres(wish), page, wish)

    def test_every_chinese_phrase_on_the_page_is_a_topic(self):
        rows = [line for line in PAGE.splitlines() if line.startswith("| ") and "`" in line]
        self.assertEqual(len(rows), len(ROWS))
        for start, wishes in ROWS.items():
            row = next(line for line in rows if line.startswith(f"| {start}"))
            for phrase in re.search(r"（(.+?)）", row)[1].split("、"):
                self.assertIn(food_situations.identify(phrase), {*wishes, "special" if start == "Date or" else None} - {None}, phrase)

    def test_the_example_on_the_page_works(self):
        area, topic = re.search(r"food guide --area (\S+) --topic (\S+)`", PAGE).groups()
        found = guide("--area", area, "--topic", topic)
        self.assertEqual(found["directions"][0]["scope"], "local")

    def test_no_place_loses_a_usual_cuisine(self):
        for place in DATA["japan"]["local"]:
            for wish in DATA["japan"]["wishes"]:
                found = self.genres(wish, place)
                self.assertLessEqual(set(self.genres(wish)), set(found), (place, wish))
                self.assertLessEqual(len(found), len(self.genres(wish)) + 2)

    def test_every_value_can_be_searched(self):
        self.assertEqual(set(DATA["japan"]["wishes"]), set(DATA["situations"]))
        self.assertLessEqual(set(DATA["japan"]["local"]), set(PREFECTURES))
        for wish in DATA["japan"]["wishes"].values():
            self.assertLessEqual(set(wish["genres"]), set(CUISINES))
            self.assertLessEqual(set(wish["prefer"]), set(_PREF_DEFS))
        for place, dishes in DATA["japan"]["local"].items():
            for dish in dishes:
                self.assertIn(dish["genre"], CUISINES)
                self.assertLessEqual(set(dish["fits"]), set(DATA["japan"]["wishes"]))
                if "dish" in dish:
                    # The last two are not in the name list and are searched as written.
                    self.assertTrue(names_of(dish["dish"])[0] or dish["dish"] in ("モーニング", "神戸牛"), (place, dish))

    def test_a_city_leads_with_its_own_dish(self):
        self.assertEqual(food_situations.in_japan("宵夜", "fukuoka")[1][0],
                         {"keyword": "豚骨ラーメン", "scope": "local"})
        self.assertEqual(food_situations.in_japan("宵夜", "hokkaido")[1][0]["keyword"], "味噌ラーメン")
        self.assertEqual(self.genres("宵夜", "gifu"), self.genres("宵夜"))

    def test_what_the_page_says_to_drop_stays_out(self):
        rich = {"yakiniku", "sukiyaki", "tonkatsu", "ramen"}
        for place, dishes in DATA["japan"]["local"].items():
            for dish in dishes:
                self.assertFalse(dish["genre"] in rich and "light" in dish["fits"], (place, dish))
                self.assertFalse(dish["genre"] in ("kaiseki", "omakase") and "late_night" in dish["fits"], (place, dish))
        for place in (None, *DATA["japan"]["local"]):
            self.assertFalse({"yakiniku", "sukiyaki", "tonkatsu", "ramen"} & set(self.genres("清爽", place)), place)
            self.assertFalse({"kaiseki", "omakase"} & set(self.genres("宵夜", place)), place)

    def test_the_command_keeps_the_prose_and_adds_directions(self):
        light = guide("--topic", "light", "--area", "京都")
        self.assertIn("Offer from the light list first", light["text"])
        self.assertEqual(light["directions"][0], {"keyword": "湯豆腐", "scope": "local"})
        self.assertEqual(guide("--topic", "帶小孩")["situation"]["prefer"], ["child_friendly"])
        self.assertNotIn("directions", guide("--topic", "Walk-in"))
