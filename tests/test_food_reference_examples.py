"""Explicit source example retrieval stays separate from culinary identity and safety."""
from copy import deepcopy
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]
from tabetai.application.food.world import resolve
from tabetai.domain.market_food import vocabulary_for
from tabetai.knowledge.catalog import bundled_catalog, KnowledgeCatalog, CatalogError
from tabetai.knowledge.db_schema import REFERENCE_CONTEXT_PREFIX
from tabetai.knowledge.reference_examples import validate_row
from food_authoring_registry import load_authoring
from parallel_learning import digest, load_shards
from food_reference_examples import selected_examples


class ReferenceExamplesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = bundled_catalog()
        cls.inputs = load_authoring(ROOT)
        shards, hashes = load_shards(ROOT, inputs=cls.inputs)
        selection = json.loads(cls.inputs.projection_path.read_text())
        cls.selected = selected_examples(selection, shards)

    def answer(self, market, term, *, enabled=True, catalog=None):
        catalog = catalog or self.catalog
        book = vocabulary_for(catalog, market)
        return resolve(book, market, [term], "en", catalog=catalog,
                       reference_examples=enabled)["matches"][0]

    def test_all_selected_exact_names_and_ids(self):
        seen = set()
        for shard, row in self.selected:
            with self.subTest(id=row["entity_id"]):
                seen.add(row["market"])
                for term in (row["source_name"], row["entity_id"]):
                    base = self.answer(row["market"], term, enabled=False)
                    result = self.answer(row["market"], term)
                    self.assertEqual(result["status"], "resolved")
                    examples = result.pop("reference_examples")
                    self.assertEqual(result, base)
                    selected = next(e for e in examples if e["row_sha256"] == digest(row))
                    validate_row(selected, runtime=True)
                    for key, value in row.items():
                        self.assertEqual(selected[key], value)
                    self.assertEqual(selected["summary_basis"], "independently_authored_source_example")
                    self.assertEqual(selected["dietary_status"], "unverified")
                    self.assertTrue(selected["requires_menu_check"])
                    source_rows = {s["id"]: s for s in shard["ledger"]["sources"]}
                    for src in selected["source_refs"]:
                        self.assertEqual(src["source_record_sha256"], digest(source_rows[src["source_id"]]))
                    self.assertNotIn("recipe", result["entity"])
                self.assertFalse(self.answer("CN", row["entity_id"])["reference_examples"])
        self.assertEqual(seen, {"JP", "US", "KR", "TW"})

    def test_generic_alias_ambiguous_unknown_and_default_stay_without_examples(self):
        for market, term in (("US", "什錦飯"), ("JP", "炸串"), ("TW", "火鍋"), ("US", "nonsense-qz571")):
            self.assertEqual(self.answer(market, term)["reference_examples"], [])
        with patch.object(self.catalog, "reference_examples", side_effect=AssertionError("unexpected extra point read")):
            self.assertNotIn("reference_examples", self.answer("US", "Jambalaya", enabled=False))
        self.assertFalse(any(k.startswith(REFERENCE_CONTEXT_PREFIX) for k in self.catalog.context()))

    def test_distinct_korean_and_japanese_clam_soups(self):
        kr = self.answer("KR", "재첩국")
        self.assertEqual(kr["entity"]["id"], "dish_variant:jaecheop_guk")
        self.assertEqual(len(kr["reference_examples"]), 1)
        jp = self.answer("JP", "しじみ汁")
        self.assertEqual(jp["entity"]["id"], "dish_variant:shijimi_jiru")
        self.assertEqual(jp["reference_examples"], [])
        book = vocabulary_for(self.catalog, "JP")
        localized = resolve(book, "JP", ["しじみ汁"], "ko", catalog=self.catalog)["matches"][0]["entity"]
        self.assertTrue(localized["name_fallback"])
        self.assertNotEqual(localized["name"], "재첩국")
        clam = self.answer("KR", "재첩")
        self.assertEqual(clam["entity"]["id"], "ingredient:shijimi")
        self.assertEqual(clam["reference_examples"], [])
        self.assertEqual(self.answer("KR", "dish_variant:shijimi_jiru")["reference_examples"], [])

    def test_external_preview_must_not_authorize_source_projection(self):
        pkg = ROOT / "src/tabetai/knowledge"
        preview = KnowledgeCatalog.from_bytes((pkg / "food-manifest.json").read_bytes(),
                                              (pkg / "food.db").read_bytes(), expected_channel="bundled")
        try:
            for _, row in self.selected[:2]:
                self.assertEqual(self.answer(row["market"], row["source_name"], catalog=preview)["reference_examples"], [])
        finally:
            preview.close()

    def test_exact_selection_and_row_digest_reject_tampering(self):
        shards, _ = load_shards(ROOT, inputs=self.inputs)
        data = json.loads(self.inputs.projection_path.read_text())
        selected = deepcopy(data)
        selected["reference_rows"][0]["row_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            selected_examples(selected, shards)
        selected = deepcopy(data)
        selected["reference_rows"].append(selected["reference_rows"][0])
        with self.assertRaises(ValueError):
            selected_examples(selected, shards)
        _, row = self.selected[0]
        runtime, = [e for e in self.answer(row["market"], row["entity_id"])["reference_examples"]
                    if e["row_sha256"] == digest(row)]
        for mutate in (
            lambda r: r.update(method="unattested method"),
            lambda r: r.update(dietary_status="safe"),
            lambda r: r["source_refs"][0].update(checked_at=None),
            lambda r: r["source_refs"][0].update(terms_url="file:///private"),
        ):
            candidate = deepcopy(runtime)
            mutate(candidate)
            with self.assertRaises(CatalogError):
                validate_row(candidate, runtime=True)
