"""Canonical IDs preserve precisely the approved identity relationships."""
from collections import defaultdict
import json
from pathlib import Path
import unittest
import sys

from tabetai.domain.market_food import BUNDLED, _fold
from tabetai.storage.food_catalog import names_of, resolve_identity
from tabetai.knowledge.catalog import KnowledgeCatalog, bundled_catalog
from tabetai.localization.menu_translation import exact_food_label
from tabetai.storage.food_index import normalize
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MAP = json.loads((ROOT / "editorial/food-authoring/crosswalk.json").read_text(encoding="utf-8"))
FOODS = MAP["foods"]


def lexical_records():
    return bundled_catalog().lexical_records()


class FoodIdMapTest(unittest.TestCase):
    def test_every_food_is_classified_against_a_real_id(self):
        self.assertEqual(set(FOODS), set(BUNDLED.entities))
        lexical = lexical_records()
        for key, row in FOODS.items():
            self.assertIn(row["relation"], {"same", "narrower", "broader", "related", "none"}, key)
            self.assertEqual(row["old"] is None, row["relation"] == "none", key)
            for old in filter(None, (row["old"], *row.get("different", ()))):
                self.assertIn(old, lexical, key)
            self.assertNotIn(row["old"], row.get("different", ()), key)
            self.assertTrue(row["relation"] in ("same", "none") or row["note"], key)

    def test_an_old_id_is_the_same_as_one_food_only(self):
        same = [row["old"] for row in FOODS.values() if row["relation"] == "same"]
        self.assertEqual(len(same), len(set(same)))

    def test_every_shared_name_was_judged(self):
        names = {}
        lexical = lexical_records()
        for old, item in lexical.items():
            for name in (*item["labels"].values(), *(n for group in item["aliases"].values() for n in group)):
                names.setdefault(_fold(name), set()).add(old)
        for key, food in BUNDLED.entities.items():
            shared = {old for name in (*food["labels"].values(), *food["aliases"]) for old in names.get(_fold(name), ())}
            shared |= {old for old in lexical if old.split(":")[-1] == key}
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

    def test_only_exact_same_relationships_share_canonical_identity(self):
        catalog = bundled_catalog()
        self.assertEqual(MAP["status"], "approved")
        self.assertEqual(len(catalog.lexical_records()), 3341)
        for core, mapping in FOODS.items():
            self.assertEqual(catalog.by_ref(core)["canonical_id"], core)
            if mapping["old"]:
                old = catalog.by_ref(mapping["old"])
                self.assertEqual(old["canonical_id"] == core, mapping["relation"] == "same")
            for ident in mapping.get("different", ()):
                self.assertNotEqual(catalog.by_ref(ident)["canonical_id"], core)
        for word, expected in (("牛肉麵", {"beef_noodle_soup", "dish_variant:beef_noodle_soup"}),
                               ("燒肉", {"grilled_meat", "yakiniku"}),
                               ("냉면", {"naengmyeon", "dish_variant:morioka_reimen"})):
            self.assertEqual({row["id"] for row in resolve_identity(word)}, expected)


    def test_every_normalized_collision_is_returned_without_a_market_winner(self):
        catalog = bundled_catalog()
        lexical = catalog.lexical_records()
        forms = defaultdict(set)
        for old, item in lexical.items():
            canon = next((core for core, mapping in FOODS.items()
                          if mapping["relation"] == "same" and mapping["old"] == old), old)
            for name in (*item["labels"].values(), *(name for names in item["aliases"].values() for name in names)):
                forms[normalize(name)].add(canon)
        for key, item in BUNDLED.entities.items():
            for name in (*item["labels"].values(), *item["aliases"]):
                forms[normalize(name)].add(key)
        collisions = {name: ids for name, ids in forms.items() if len(ids) > 1}
        self.assertEqual(len(collisions), 108)
        for name, ids in collisions.items():
            self.assertEqual({candidate["id"] for candidate in resolve_identity(name)}, ids, name)
        self.assertEqual(names_of("牛肉麵"), ([], 0))
        self.assertEqual(names_of("燒肉"), ([], 0))

    def test_indexed_menu_directions_match_every_explicit_source_locale(self):
        catalog = bundled_catalog()
        by_locale = defaultdict(set)
        exact_same = {mapping["old"]: core for core, mapping in FOODS.items() if mapping["relation"] == "same"}
        for old, item in catalog.lexical_records().items():
            canon = exact_same.get(old, old)
            for lang, label in item["labels"].items():
                by_locale[(lang, normalize(label))].add(canon)
            for lang, names in item["aliases"].items():
                for name in names:
                    by_locale[(lang, normalize(name))].add(canon)
        for key, item in BUNDLED.entities.items():
            for lang, name in item["labels"].items():
                by_locale[(lang, normalize(name))].add(key)
            for name in item["aliases"]:
                by_locale[("und", normalize(name))].add(key)
        supported = ("en", "ja", "ko", "zh-TW", "zh-CN")
        total = blocked = missing = eligible = directional = directional_blocked = 0
        with patch.object(KnowledgeCatalog, "refs", side_effect=AssertionError("bulk read during exact lookup")), \
             patch.object(KnowledgeCatalog, "lexical_records", side_effect=AssertionError("bulk lexical read")):
            for key, item in BUNDLED.entities.items():
                for source, text in item["labels"].items():
                    candidates = by_locale[(source, normalize(text))] | by_locale[("und", normalize(text))]
                    for target in supported:
                        total += 1
                        expected = item["labels"].get(target) if candidates == {key} else None
                        if candidates != {key}:
                            blocked += 1
                        elif target not in item["labels"]:
                            missing += 1
                        else:
                            eligible += 1
                        if source in supported and target != source and target in item["labels"]:
                            directional += 1
                            directional_blocked += expected is None
                        self.assertEqual(exact_food_label(text, source, target, catalog), expected, (key, source, target))
            # Ordinary canonical name lookup is an index point query, too.
            self.assertEqual(len(resolve_identity("牛肉麵", catalog=catalog)), 2)
        self.assertEqual((total, blocked, missing, eligible), (5895, 380, 39, 5476))
        self.assertEqual((directional, directional_blocked), (4432, 299))

    def test_preview_cannot_self_authorize_a_deterministic_menu_label(self):
        sys.path.insert(0, str(ROOT / "tools"))
        from food_db_compiler import DB_PATH, MANIFEST_PATH, compile_database
        from tests.food_release_fixtures import preview_release_args
        outputs = compile_database(ROOT, **preview_release_args(ROOT))
        with KnowledgeCatalog.from_bytes(outputs[MANIFEST_PATH], outputs[DB_PATH]) as preview:
            self.assertEqual({hit["id"] for hit in resolve_identity("ラーメン", catalog=preview)}, {"ramen"})
            with patch.object(preview, "lookup", side_effect=AssertionError("unauthorized menu lookup")):
                self.assertIsNone(exact_food_label("ラーメン", "ja", "en", preview))
                self.assertIsNone(exact_food_label("牛肉麵", "zh-TW", "en", preview))
        self.assertEqual(exact_food_label("ラーメン", "ja", "en", bundled_catalog()), "ramen")


if __name__ == "__main__":
    unittest.main()
