"""Canonical identity and spelling metadata from the single authoring source."""
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "src")]
from food_authoring_registry import load_authoring
from food_identity_registry import (APPROVED_CROSSWALK_SHA256, FOLDED, NORMALIZED,
                                    generate_identity_registry)
from sync_food_names import compile_names
from tabetai.storage.food_index import fold, normalize


class FoodIdentityRegistryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = load_authoring(ROOT)
        cls.names = compile_names(ROOT, inputs=cls.inputs)
        cls.registry = cls.generate(cls.names)

    @classmethod
    def generate(cls, names):
        return generate_identity_registry(cls.inputs.core, names, cls.inputs.crosswalk,
                                          source_digest=cls.inputs.source_digest)

    def test_exact_approved_relationship_and_raw_evidence_tiers(self):
        r = self.registry
        self.assertEqual(r["counts"], {"canonical_entities": 3322, "references": 3477, "core_entities": 226,
                                      "lexical_refs": 3251, "approved_same": 155, "normalized_ambiguities": 108,
                                      "menu_labels": 1179, "menu_blocked": 76, "lookup_edges": 24019,
                                      "normalized_edges": 22870, "folded_edges": 22635, "name_rows": 23983})
        self.assertEqual(r["status"], "search_only")
        self.assertEqual(r["source_digest"], self.inputs.source_digest)
        self.assertEqual(r["crosswalk_status"], "approved")
        self.assertEqual(r["crosswalk_approval_sha256"], APPROVED_CROSSWALK_SHA256)
        entities = {row[0]: row for row in r["entity_rows"]}
        refs = {row[1]: row for row in r["ref_rows"]}
        self.assertEqual(set(refs), set(self.inputs.core["entities"]) | set(self.names["entities"]))
        self.assertEqual([row[1] for row in r["ref_rows"][:226]], list(self.inputs.core["entities"]))
        self.assertEqual([row[1] for row in r["ref_rows"][226:]], sorted(self.names["entities"]))
        related = {entities[pk][1]: (old_pk, value) for pk, old_pk, value in r["relation_rows"]}
        same = {row["old"]: ident for ident, row in self.inputs.crosswalk["foods"].items()
                if row["relation"] == "same"}
        for ident, row in self.inputs.core["entities"].items():
            ref = refs[ident]
            self.assertEqual(ref[3], "search_only")
            self.assertEqual(ref[4], row)
            self.assertEqual(entities[ref[2]][1], ident)
            binding = self.inputs.crosswalk["foods"][ident]
            old_pk, original = related[ident]
            self.assertEqual(original, binding)
            self.assertEqual(old_pk, refs[binding["old"]][0] if binding["old"] else None)
            if binding["old"] and binding["relation"] != "same":
                self.assertNotEqual(entities[refs[binding["old"]][2]][1], ident)
            for different in binding.get("different", []):
                self.assertNotEqual(entities[refs[different][2]][1], ident)
        for ident, row in self.names["entities"].items():
            ref = refs[ident]
            self.assertEqual(ref[3], "names_only")
            self.assertEqual(ref[4], row)
            self.assertEqual(entities[ref[2]][1], same.get(ident, ident))
        self.assertEqual(entities[refs["dish_variant:beef_noodle_soup"][2]][1], "dish_variant:beef_noodle_soup")
        self.assertEqual(entities[refs["dish_family:yakiniku"][2]][1], "yakiniku")

    def test_lookup_bits_complete_and_global_ambiguity_not_overridden(self):
        entities = {row[0]: row[1] for row in self.registry["entity_rows"]}
        expected = defaultdict(int)
        form_ids = defaultdict(set)
        for ref_pk, ident, canonical_pk, tier, row, _ in self.registry["ref_rows"]:
            aliases = row["aliases"] if tier == "search_only" else [word for words in row["aliases"].values() for word in words]
            for text in [*row["labels"].values(), *aliases]:
                expected[normalize(text), ref_pk] |= NORMALIZED
                expected[fold(text), ref_pk] |= FOLDED
                form_ids[normalize(text)].add(entities[canonical_pk])
        result = {(form, ref_pk): flags for form, ref_pk, flags in self.registry["lookup_rows"]}
        self.assertEqual(result, expected)
        self.assertEqual(set(result.values()), {NORMALIZED, FOLDED, NORMALIZED | FOLDED})
        self.assertEqual(self.registry["ambiguities"], {form: sorted(ids) for form, ids in form_ids.items() if len(ids) > 1})
        self.assertEqual(self.registry["ambiguities"]["燒肉"], ["grilled_meat", "yakiniku"])
        self.assertEqual(self.registry["ambiguities"]["牛肉麵"], ["beef_noodle_soup", "dish_variant:beef_noodle_soup"])
        self.assertNotIn("beef_noodle_soup", form_ids)  # stable IDs resolve via reference table

    def test_menu_scope_blocks_cross_identity_but_not_exact_linked_legacy_labels(self):
        core_pks = {row[1]: row[0] for row in self.registry["entity_rows"] if row[2] == "search_only"}
        menu = {(pk, locale): eligible for pk, locale, eligible in self.registry["menu_rows"]}
        self.assertEqual(set(menu), {(core_pks[ident], locale) for ident, row in self.inputs.core["entities"].items()
                                     for locale in row["labels"]})
        self.assertEqual(menu[core_pks["grilled_meat"], "zh-TW"], 0)
        self.assertEqual(menu[core_pks["beef_noodle_soup"], "zh-TW"], 0)
        self.assertEqual(menu[core_pks["americano"], "en"], 1)
        refs = {row[1]: row for row in self.registry["ref_rows"]}
        self.assertIn("Iced coffee", refs["beverage:americano"][4]["aliases"]["en"])
        self.assertNotIn("Iced coffee", refs["americano"][4]["labels"].values())
        self.assertNotIn("Iced coffee", refs["americano"][4]["aliases"])
        # Only an explicitly tagged, exact current strict label is a menu
        # candidate. A lookup-capable legacy alias cannot become a new source
        # or target translation even when its approved identity maps to core.
        self.assertEqual(refs["americano"][4]["labels"]["en"], "Americano")
        self.assertEqual(refs["beverage:americano"][3], "names_only")

    def test_new_same_locale_or_untagged_collision_blocks_but_other_locale_does_not(self):
        for locale, expected in (("en", 0), ("und", 0), ("ja", 1)):
            with self.subTest(locale=locale):
                changed = deepcopy(self.names)
                # Synthetic candidate: Unicode compatibility variants share a
                # normalized search form, not an automatically trusted menu word.
                changed["entities"]["beverage:synthetic_probe"] = {
                    "labels": {locale: "Ａｍｅｒｉｃａｎｏ"}, "aliases": {locale: []}}
                r = self.generate(changed)
                pk = next(row[0] for row in r["entity_rows"] if row[1] == "americano")
                menu = {(p, tag): eligible for p, tag, eligible in r["menu_rows"]}
                self.assertEqual(menu[pk, "en"], expected)
                self.assertEqual(r["ambiguities"]["americano"], ["americano", "beverage:synthetic_probe"])
                self.assertEqual(next(row[3] for row in r["ref_rows"] if row[1] == "beverage:synthetic_probe"), "names_only")

    def test_unapproved_map_and_review_status_cannot_promote(self):
        crosswalk = deepcopy(self.inputs.crosswalk)
        crosswalk["foods"]["beef_noodle_soup"]["relation"] = "same"
        with self.assertRaisesRegex(ValueError, "explicit identity review required"):
            generate_identity_registry(self.inputs.core, self.names, crosswalk, source_digest=self.inputs.source_digest)
        names = deepcopy(self.names)
        names["status"] = "reviewed"
        with self.assertRaisesRegex(ValueError, "lexical status"):
            self.generate(names)
        names = deepcopy(self.names)
        names["entities"]["beverage:americano"]["verified_recipe"] = {"safe": True}
        with self.assertRaisesRegex(ValueError, "lexical row"):
            self.generate(names)
        with self.assertRaisesRegex(ValueError, "source digest"):
            generate_identity_registry(self.inputs.core, self.names, self.inputs.crosswalk, source_digest="unverified")

    def test_sort_order_is_deterministic_without_reauthoring_payloads(self):
        shuffled = deepcopy(self.names)
        shuffled["entities"] = dict(reversed(list(shuffled["entities"].items())))
        for row in shuffled["entities"].values():
            row["labels"] = dict(reversed(list(row["labels"].items())))
            row["aliases"] = dict(reversed(list(row["aliases"].items())))
        second = self.generate(shuffled)
        self.assertEqual(self.registry, second)
        self.assertEqual([list(row[4]["labels"]) for row in self.registry["ref_rows"]],
                         [list(row[4]["labels"]) for row in second["ref_rows"]])
        payload = next(row[4] for row in second["ref_rows"] if row[1] == "beverage:americano")
        payload["labels"]["en"] = "synthetic mutation"
        self.assertEqual(self.names["entities"]["beverage:americano"]["labels"]["en"], "Americano")


if __name__ == "__main__":
    unittest.main()
