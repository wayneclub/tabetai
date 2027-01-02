"""P5 public diagnostics and draft evidence must remain frozen and non-promoted."""
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
from food_culture_audit import (AUTHORING, PACK, identity_counts, measure_runtime,
                                validate_pack)
from tabetai.storage.food_knowledge import validate_record


class FoodCultureEvidenceTest(unittest.TestCase):
    def test_frozen_public_candidate_counts_and_source_separation(self):
        result = validate_pack()
        self.assertEqual(result, {"valid": True, "cases": 16, "operator_groups": 16,
                                  "candidate_claims": 70, "candidate_sources": 20,
                                  "human_reviewed_cases": 0,
                                  "draft_claims_with_reference_only_sources": 70})

    def test_no_review_attestation_or_schema_violation(self):
        total = 0
        for region in ("jp", "kr", "tw", "us"):
            book = json.loads((AUTHORING / "regional-candidates" / f"{region}.json").read_text())
            for kind, rows in (("source", book["sources"]), ("entity", book["entities"]),
                               ("claim", book["claims"])):
                for row in rows:
                    is_candidate = ":p5-" in row["id"] or (
                        kind == "entity" and any(":p5-" in x for x in row["source_ids"]))
                    if not is_candidate:
                        continue
                    self.assertEqual(validate_record(kind, row), [], row["id"])
                    if kind == "entity":
                        self.assertEqual(row["review_status"], "draft")
                    if kind == "claim":
                        total += 1
                        self.assertIsNone(row["reviewer"])
                        self.assertIsNone(row["reviewed_at"])
                        self.assertIsNone(row["verified_at"])
        self.assertEqual(total, 70)

    def test_hash_change_rejected(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "pack"
            copytree(PACK, path)
            (path / "review-packet.md").write_text("untracked edit", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                validate_pack(path)

    def test_source_family_leak_rejected_even_on_different_subdomain_and_path(self):
        with TemporaryDirectory() as folder:
            author = Path(folder)
            (author / "source.json").write_text(json.dumps(
                {"url": "https://test.komeda.co.jp/another"}))
            with self.assertRaisesRegex(ValueError, "overlaps knowledge"):
                validate_pack(authoring=author)

    def test_authoring_claim_edit_requires_new_review_packet(self):
        with TemporaryDirectory() as folder:
            author = Path(folder)
            copytree(AUTHORING / "regional-candidates", author / "regional-candidates")
            file = author / "regional-candidates" / "jp.json"
            data = json.loads(file.read_text())
            row = next(x for x in data["claims"] if ":p5-" in x["id"])
            row["exceptions"] = ["Untracked changed text."]
            file.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "inventory mismatch"):
                validate_pack(authoring=author)

    def test_typed_denominator_includes_unknown_and_ambiguity(self):
        class Catalog:
            def lookup(self, term, *, locale, folded):
                self_args.append((term, locale, folded))
                return {
                    "known": [{"id": "dish_variant:a", "canonical_id": "a", "tier": "names_only"}],
                    "ambiguous": [{"id": "dish_variant:a", "canonical_id": "a", "tier": "names_only"},
                                  {"id": "beverage:b", "canonical_id": "b", "tier": "names_only"}],
                    "search": [{"id": "search_key", "canonical_id": "search_key", "tier": "search_only"}],
                    "unknown": [],
                }[term]
        self_args = []
        counts = identity_counts(Catalog(), ["known", "ambiguous", "search", "unknown"], "ko")
        self.assertEqual(counts, {"rows": 4, "unique_typed": 1, "ambiguous_typed": 1,
                                  "no_typed_match": 2, "search_only_without_typed": 1})
        self.assertTrue(all(locale == "ko" and folded is False for _, locale, folded in self_args))

    def test_snapshot_measurement_when_catalog_hash_unchanged(self):
        observed = json.loads((PACK / "coverage.json").read_text())["observed_exact_typed_runtime"]
        current = measure_runtime()
        self.assertEqual(current["kfpi_exact_typed"]["rows"], 800)
        for counts in [current["kfpi_exact_typed"], *current["curated_exact_typed"].values()]:
            self.assertEqual(counts["rows"], counts["unique_typed"] + counts["ambiguous_typed"]
                             + counts["no_typed_match"])
        # Another independently verified catalog revision can improve membership;
        # never freeze old success rates as a test expectation for a new DB.
        if current["catalog_db_sha256"] == observed["catalog_db_sha256"]:
            self.assertEqual(current, observed)


if __name__ == "__main__":
    unittest.main()
