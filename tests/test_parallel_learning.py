"""Single-source draft learning, explicit lexical admission, no core promotion."""
from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]
from parallel_learning import (DEPTH, OPTIONAL, SHARDS, baseline, digest, load_shards, merge_drafts, project_names, validate)
from sync_food_names import compile_names
from food_authoring_registry import load_authoring
from tabetai.application.food.world import resolve
from tabetai.domain.market_food import BUNDLED
from tabetai.storage.food_catalog import lexical_matches
from tabetai.knowledge.catalog import bundled_catalog
from tabetai.storage.food_index import fold, normalize

CLOCK = "2027-01-01T03:00:00Z"


class ParallelLearningTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = load_authoring(ROOT)
        cls.shards, cls.hashes = load_shards(ROOT, inputs=cls.inputs)
        cls.base = compile_names(ROOT, include_parallel=False, inputs=cls.inputs)["entities"]
        cls.records = baseline(ROOT, CLOCK, inputs=cls.inputs)
        cls.core = cls.inputs.core["entities"]
        cls.report = validate(cls.shards, cls.records, cls.core, cls.base)
        cls.selection = json.loads(cls.inputs.projection_path.read_text(encoding="utf-8"))

    def test_exact_pinned_selection_and_old_vocabulary_preserved(self):
        self.assertEqual(set(self.hashes), SHARDS.keys() | OPTIONAL.keys() | DEPTH.keys())
        self.assertEqual({k: self.report[k] for k in ("shards", "sources", "entities", "lexical", "claims", "proposed_mappings")},
                         {"shards": 11, "sources": 194, "entities": 232, "lexical": 378, "claims": 366,
                          "proposed_mappings": 136})
        self.assertEqual(len(self.report["source_duplicates"]), 20)
        self.assertTrue(all(x["same_group"] for x in self.report["source_duplicates"]))
        self.assertFalse(self.report["claim_duplicates"])
        self.assertEqual(len(self.report["holds"]), 56)
        self.assertEqual(len(self.selection["accepted_rows"]), 247)
        prior = [r for r in self.selection["accepted_rows"] if r["shard_id"] not in DEPTH]
        self.assertEqual(len(prior), 71)
        self.assertEqual(digest(prior), "0587c9edf21edb0ba9c3adae01ca4eabf6430016bbd706104e721061730114c2")
        self.assertEqual(len(self.selection["reference_rows"]), 30)
        self.assertEqual(self.selection["base_names_sha256"], digest(self.base))
        self.assertEqual(self.selection["shard_sha256"], self.hashes)
        self.assertEqual(self.selection["holds"], self.report["holds"])
        installed = bundled_catalog().lexical_records()
        self.assertEqual(installed, project_names(ROOT, self.base, shards=self.shards, hashes=self.hashes,
                                                  report=self.report, inputs=self.inputs))
        self.assertEqual(len(self.base), 3217)
        self.assertEqual(len(installed), 3341)
        self.assertEqual(len(set(installed) - set(self.base)), 124)
        self.assertEqual(len([k for k in self.base if self.base[k] != installed[k]]), 18)
        self.assertEqual(set(self.base) - set(installed), set())
        for key, old in self.base.items():
            new = installed[key]
            self.assertTrue(all(new["labels"].get(lang) == label for lang, label in old["labels"].items()))
            self.assertTrue(all(new["aliases"].get(lang, [])[:len(aliases)] == aliases
                                for lang, aliases in old["aliases"].items()))
        def forms(entities):
            out = defaultdict(set)
            for id, e in entities.items():
                for name in (*e["labels"].values(), *(n for names in e["aliases"].values() for n in names)):
                    if name:
                        out[normalize(name)].add(id)
                        out[fold(name)].add(id)
            return out
        previous, current = forms(self.base), forms(installed)
        self.assertEqual({name: current[name] for name in previous}, previous)

    def test_tampered_projection_cannot_admit_held_name(self):
        with TemporaryDirectory() as path:
            checkout = Path(path)
            target = checkout / "selected.json"
            inputs = SimpleNamespace(projection_path=target)
            for key, entity in (("us-west-midwest", "dish_variant:keweenaw_pasty"),
                                ("tw-south-east-islands", "dish_variant:water_lily_stems"),
                                ("tw-depth-20270101", "dish_variant:tainan_beef_soup"),
                                ("kr-depth-20270101", "dish_variant:sundaegukbap")):
                shard = next(s for s in self.shards if s["shard_id"] == key)
                held = next(r for r in shard["ledger"]["lexical"] if r["entity_id"] == entity and
                            r["action"] != "existing" and
                            (key != "kr-depth-20270101" or r["locale"] == "en"))
                manifest = deepcopy(self.selection)
                manifest["accepted_rows"].append({"shard_id": key, "row_sha256": digest(held)})
                target.write_text(json.dumps(manifest))
                with patch("parallel_learning.baseline", return_value=self.records):
                    with self.assertRaisesRegex(ValueError, "ambiguous or held"):
                        project_names(checkout, self.base, shards=self.shards, hashes=self.hashes,
                                      core_entities=self.core, inputs=inputs)
            target.unlink()
            with self.assertRaisesRegex(ValueError, "Missing/invalid"):
                project_names(checkout, self.base, shards=self.shards, hashes=self.hashes,
                              report=self.report, inputs=inputs)

    def test_candidate_core_is_used_for_projection_validation(self):
        # A proposed parent is checked against the incoming compiler core,
        # never the old generated/installed assets. The authority's original
        # core remains unchanged for the following clean projection.
        parent = next(m["proposed_parent"] for shard in self.shards for m in shard["mapping_candidates"]
                      if m["proposed_parent"] is not None)
        candidate = {key: row for key, row in self.core.items() if key != parent}
        with self.assertRaisesRegex(ValueError, "Invalid proposed mapping"):
            compile_names(ROOT, core_entities=candidate, inputs=self.inputs)
        self.assertEqual(compile_names(ROOT, core_entities=self.core, inputs=self.inputs)["entities"],
                         bundled_catalog().lexical_records())

    def test_all_selected_names_actual_resolve_while_holds_remain_draft(self):
        rows = {(s["shard_id"], digest(r)): (s, r) for s in self.shards for r in s["ledger"]["lexical"]}
        for ref in self.selection["accepted_rows"]:
            s, r = rows[(ref["shard_id"], ref["row_sha256"])]
            self.assertEqual(lexical_matches([r["name"]])[r["name"]], [r["entity_id"]])
            match, = resolve(BUNDLED, s["ledger"]["market"], [r["name"]], r["locale"])["matches"]
            ref_row = bundled_catalog().by_ref(r["entity_id"])
            candidates = match["candidates"] or [match["entity"]]
            candidate = next(c for c in candidates if c["id"] == ref_row["canonical_id"])
            self.assertIn(r["entity_id"], {ref["id"] for ref in candidate["matched_refs"]})
            self.assertTrue(any(ref["evidence"] == "names_only" for ref in candidate["matched_refs"]))
            self.assertTrue(candidate["name"])
            if candidate["evidence"] == "names_only" and match["entity"]:
                self.assertNotIn("recipe", match["entity"])
        for held in self.selection["holds"]:
            self.assertNotIn(held["entity_id"], lexical_matches([held["name"]])[held["name"]])
        self.assertEqual(BUNDLED.revision, 8)
        self.assertEqual(len(BUNDLED.entities), 226)

    def test_quarantine_merge_deduplicates_sources_not_claims_or_review(self):
        records = deepcopy(self.records)
        report = merge_drafts(ROOT, records, self.core, self.base, inputs=self.inputs)
        self.assertEqual(len(records["source"]) - len(self.records["source"]), 174)
        self.assertEqual(len(records["entity"]) - len(self.records["entity"]), 232)
        self.assertEqual(len(records["claim"]) - len(self.records["claim"]), 366)
        self.assertEqual(report["proposed_mappings"], 136)
        new_ids = {r["id"] for r in records["claim"]} - {r["id"] for r in self.records["claim"]}
        for row in records["claim"]:
            if row["id"] not in new_ids:
                continue
            self.assertEqual(row["review_status"], "draft")
            self.assertIsNone(row["verified_at"])
            self.assertIsNone(row["reviewer"])
            self.assertIsNone(row["reviewed_at"])
        source_ids = {r["id"] for r in records["source"]}
        for row in report["source_duplicates"]:
            self.assertIn(row["same_url_as"], source_ids)
            self.assertNotIn(row["source_id"], source_ids)
        example = next(r for r in records["claim"] if r["id"].startswith("claim:parallel:us-west-midwest")
                       and r["evidence_group"] == "source:regional:us:depth-san-francisco-burrito")
        self.assertIn("source:regional:us:depth-san-francisco-burrito", example["source_ids"])
        source = next(r for r in records["source"] if r["id"].startswith("source:parallel:kr-menu-800-labels"))
        self.assertEqual(source["rights"]["status"], "redistribution_approved")
        self.assertEqual(source["content_hash"], "ea232cbba70390ba60844deda334912727eb0628df76ef7ceced6ecda5276938")
        self.assertEqual(len(next(s for s in self.shards if s["shard_id"] == "kr-menu-800-labels")["ledger"]["lexical"]), 8)


if __name__ == "__main__":
    unittest.main()
