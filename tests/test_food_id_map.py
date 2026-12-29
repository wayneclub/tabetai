"""The approved map between the two food ID sets. No search reads it yet."""
import json
from pathlib import Path
import unittest

from tabetai.domain.market_food import BUNDLED, _fold
from tabetai.storage.food_catalog import _entities, names_of

ROOT = Path(__file__).resolve().parents[1]
MAP = json.loads((ROOT / "docs/development/food-id-map.json").read_text(encoding="utf-8"))
FOODS = MAP["foods"]


class FoodIdMapTest(unittest.TestCase):
    def test_every_food_is_classified_against_a_real_id(self):
        self.assertEqual(set(FOODS), set(BUNDLED.entities))
        for key, row in FOODS.items():
            self.assertIn(row["relation"], {"same", "narrower", "broader", "related", "none"}, key)
            self.assertEqual(row["old"] is None, row["relation"] == "none", key)
            for old in filter(None, (row["old"], *row.get("different", ()))):
                self.assertIn(old, _entities(), key)
            self.assertNotIn(row["old"], row.get("different", ()), key)
            self.assertTrue(row["relation"] in ("same", "none") or row["note"], key)

    def test_an_old_id_is_the_same_as_one_food_only(self):
        same = [row["old"] for row in FOODS.values() if row["relation"] == "same"]
        self.assertEqual(len(same), len(set(same)))

    def test_every_shared_name_was_judged(self):
        names = {}
        for old, item in _entities().items():
            for name in (*item["labels"].values(), *(n for group in item["aliases"].values() for n in group)):
                names.setdefault(_fold(name), set()).add(old)
        for key, food in BUNDLED.entities.items():
            shared = {old for name in (*food["labels"].values(), *food["aliases"]) for old in names.get(_fold(name), ())}
            shared |= {old for old in _entities() if old.split(":")[-1] == key}
            self.assertLessEqual(shared, {FOODS[key]["old"], *FOODS[key].get("different", ())}, key)

    def test_lookalikes_stay_apart(self):
        for key, old in (("popcorn_chicken", "dish_variant:taiwan_jipai"), ("juk", "dish_family:zosui"),
                         ("naengmyeon", "dish_variant:morioka_reimen"), ("dakgalbi", "dish_variant:dakgalbi")):
            self.assertIn(old, FOODS[key]["different"])

    def test_popcorn_chicken_is_not_a_cutlet(self):
        for asked in ("鹽酥雞", "鹹酥雞", "盐酥鸡", "塩酥鶏"):
            names, _ = names_of(asked)
            self.assertIn("鹽酥雞", names, asked)
            self.assertFalse({"雞排", "大雞排", "ジーパイ", "지파이"} & set(names), asked)
        self.assertNotIn("鹽酥雞", names_of("雞排")[0])

    def test_no_code_reads_the_map_yet(self):
        self.assertEqual(MAP["status"], "approved")
        for path in (ROOT / "src").rglob("*.py"):
            self.assertNotIn("food-id-map", path.read_text(encoding="utf-8"), path)


if __name__ == "__main__":
    unittest.main()
