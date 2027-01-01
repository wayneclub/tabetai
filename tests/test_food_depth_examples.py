"""Source-backed regional examples are discovery, never verified exclusion coverage."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

from build_regional_candidate_corpus import load_regional_ledgers, validate_profile_evidence
from food_authoring_registry import load_authoring
from tabetai.application.food.world import resolve, suggestions
from tabetai.domain.market_food import BUNDLED
from tabetai.domain.regional_profiles import _profiles, CatalogProfileView, restriction_eligible
from tabetai.knowledge.catalog import bundled_catalog
from tabetai.storage.food_catalog import lexical_matches
from tabetai.providers.markets import resolve_destination

EXAMPLES = {
    "US": {"tacos": "tacos", "burrito": "burrito", "fried_chicken": "American fried chicken", "donuts": "donuts"},
    "KR": {"gamjatang": "감자탕", "jokbal": "족발", "dakhanmari": "닭한마리"},
    "TW": {"kong_rou_fan": "爌肉飯", "goose_tw": "鵝肉", "milkfish": "虱目魚湯"},
}


def guide(market, topic=None, **options):
    area = options.pop("area", None)
    return suggestions(BUNDLED, resolve_destination(area, market), "zh-TW", topic=topic, **options)


class FoodDepthTest(unittest.TestCase):
    def test_every_new_example_is_guideable_without_claiming_verification(self):
        self.assertEqual(BUNDLED.revision, 8)
        self.assertEqual({m: len(BUNDLED.markets[m]["picks"]) for m in EXAMPLES},
                         {"US": 38, "KR": 44, "TW": 36})
        for market, terms in EXAMPLES.items():
            for key, term in terms.items():
                self.assertIn(key, BUNDLED.markets[market]["picks"])
                for language in ("en", "ja", "ko", "zh-TW", "zh-CN"):
                    match, = resolve(BUNDLED, market, [term], language)["matches"]
                    candidates = match["candidates"] or [match["entity"]]
                    self.assertIn(key, {candidate["id"] for candidate in candidates if candidate})
                    if match["status"] == "ambiguous":
                        self.assertIsNone(match["entity"])
                    elif match["entity"]["evidence"] == "search_only":
                        self.assertEqual(match["entity"]["id"], key)
                        self.assertEqual(match["entity"]["search"], BUNDLED.word(key, market))
                        recipe = match["entity"]["recipe"]
                        self.assertEqual(recipe["language"], "zh-TW")
                        self.assertEqual(recipe["market"], market)
                        self.assertEqual(recipe["scope"], "typical_example")
                        self.assertEqual(recipe["check_scope"], "example_only")
                        self.assertEqual(recipe["dietary_status"], "unverified")
                        self.assertTrue(recipe["confirm_with_venue"])
                    else:
                        self.assertNotIn("recipe", match["entity"])
                result = guide(market, term)
                direction = next(row for row in result["directions"] if row["id"] == key)
                self.assertTrue(result["requires_menu_check"])
                self.assertEqual(direction["recipe"]["market"], market)
                self.assertEqual(direction["recipe"]["scope"], "typical_example")
                self.assertEqual(direction["recipe"]["check_scope"], "example_only")
                self.assertTrue(direction["recipe"]["confirm_with_venue"])

    def test_omitted_concern_never_makes_new_examples_eligible(self):
        for market, cases in EXAMPLES.items():
            local = CatalogProfileView(bundled_catalog(), market)
            for key, term in cases.items():
                self.assertNotIn("nuts", _profiles()[key]["check"])
                self.assertFalse(restriction_eligible(key))
                self.assertFalse(restriction_eligible(key, view=local))
                for view in (None, local):
                    result = guide(market, term, rules=[{"key": "nuts", "hard": True}], profile_view=view)
                    self.assertNotIn(key, [row["id"] for row in result["directions"]])
                    self.assertTrue(result["requires_menu_check"])
                    self.assertEqual(result["dietary_status"], "unverified")
        self.assertTrue(restriction_eligible("hamburger"))   # prior behavior unchanged
        self.assertFalse(restriction_eligible("poke"))       # missing example remains missing

    def test_city_guide_and_topic_priority(self):
        for market, areas, key in (
                ("US", ("Los Angeles", "洛杉磯"), "tacos"),
                ("US", ("San Francisco", "舊金山"), "burrito"),
                ("US", ("San Diego", "聖地牙哥"), "tacos"),
                ("KR", ("Jangchung-dong", "장충동", "Jangchung-dong, Seoul", "장충동, 서울"), "jokbal"),
                ("KR", ("Dongdaemun", "동대문", "Dongdaemun, Seoul", "동대문, 서울"), "dakhanmari"),
                ("TW", ("彰化", "Changhua"), "kong_rou_fan"),
                ("TW", ("新屋", "Xinwu", "斗南", "Dounan", "民雄", "Minxiong", "Dounan, Yunlin", "Xinwu, Taoyuan"), "goose_tw")):
            for area in areas:
                result = guide(market, area=area)
                row = next(row for row in result["directions"] if row["id"] == key)
                self.assertEqual(row["scope"], "city", area)
        cities = BUNDLED.markets["US"]["cities"]
        self.assertEqual(cities["Boston"], cities["波士顿"])
        self.assertEqual(cities["New York"], cities["纽约"])

    def test_exact_semantic_corrections(self):
        for term in ("墨西哥塔可", "墨西哥塔可饼", "taco"):
            self.assertEqual(BUNDLED.identify(term, "US"), "tacos")
            self.assertEqual(lexical_matches([term])[term], ["dish_family:tacos"])
        for term in ("墨西哥捲餅", "墨西哥卷饼", "burrito"):
            self.assertEqual(BUNDLED.identify(term, "US"), "burrito")
            self.assertEqual(lexical_matches([term])[term], ["dish_variant:burrito"])
        for term in ("Mexican food", "墨西哥料理", "メキシコ料理", "멕시코 요리"):
            self.assertNotIn("dish_family:tacos", lexical_matches([term])[term])
        self.assertNotEqual(BUNDLED.identify("雪花冰", "TW"), "shaved_ice")
        self.assertEqual(lexical_matches(["雪花冰"])["雪花冰"], ["dish_variant:snow_ice"])
        self.assertNotEqual(BUNDLED.identify("虱目魚粥", "TW"), "milkfish")
        method = _profiles()["milkfish"]["method"]
        self.assertIn("湯", method)
        self.assertNotIn("煎香", method)
        self.assertNotIn("poke", BUNDLED.markets["US"]["picks"])

    def test_profile_provenance_digest_scope_and_source_fail_closed(self):
        ledgers = load_regional_ledgers(load_authoring(ROOT))
        profiles = deepcopy(_profiles())
        validate_profile_evidence(ledgers, profiles)
        profiles["gamjatang"]["method"] += " changed"
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            validate_profile_evidence(ledgers, profiles)
        profiles = deepcopy(_profiles())
        source_change = deepcopy(ledgers)
        us = next(x for x in source_change if x["market"] == "US")
        us["typical_examples"][0]["source_ids"] = ["source:not-acquired"]
        with self.assertRaisesRegex(ValueError, "source or locator"):
            validate_profile_evidence(source_change, profiles)
        missing = deepcopy(ledgers)
        kr = next(x for x in missing if x["market"] == "KR")
        kr["typical_examples"].pop()
        with self.assertRaisesRegex(ValueError, "Missing typical example"):
            validate_profile_evidence(missing, profiles)


if __name__ == "__main__":
    unittest.main()
