"""Source-checked runtime advisory inputs are bounded, draft, and exact-hash linked."""
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.knowledge.catalog import KnowledgeCatalog, ROOT as CATALOG_ROOT
from tabetai.knowledge.db_schema import canonical_bytes
from tabetai.storage.food_knowledge import validate_record

AUTH = ROOT / "editorial/food-authoring"
EXPECTED = {
    "jp": {
        "p8-tokyo-ozoni-new-year": ("dish_variant:ozoni", "occasion:new_year", "place:jp:_:tokyo"),
    },
    "kr": {
        "p8-apple-chuseok": ("ingredient:apple", "occasion:kr_chuseok", "place:kr"),
        "p8-pear-chuseok": ("ingredient:pear", "occasion:kr_chuseok", "place:kr"),
    },
    "tw": {
        "p8-tainan-mango-harvest": ("ingredient:mango", (4, 5, 6, 7, 9), "place:tw:_:tainan"),
        "p8-taipei-strawberry-harvest": ("ingredient:strawberry", (1, 2, 3, 4, 12), "place:tw:_:taipei"),
    },
    "us": {
        "p8-pumpkin-pie-thanksgiving": ("dish_variant:pumpkin_pie", "occasion:us_thanksgiving", "place:us"),
    },
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(row):
    return sha256(canonical_bytes(row)).hexdigest()


class FoodProvisionalEvidenceTest(unittest.TestCase):
    def test_exact_draft_admission_receipts_and_source_rights(self):
        catalog = KnowledgeCatalog(CATALOG_ROOT)
        total, all_sources = 0, set()
        for market, scenarios in EXPECTED.items():
            draft = read(AUTH / "regional-candidates" / f"{market}.json")
            admission = read(AUTH / "provisional-claims" / f"{market}.json")
            claims = {c["id"]: c for c in draft["claims"] if ":p8-" in c["id"]}
            sources = {s["id"]: s for s in draft["sources"]}
            prefix = f"claim:regional:{market}:"
            self.assertEqual(admission["status"], "provisional")
            self.assertEqual(admission["market"], market.upper())
            self.assertEqual(set(claims), {prefix + tail for tail in scenarios})
            receipts = {r["claim_id"]: r for r in admission["claims"]}
            self.assertEqual(set(receipts), set(claims))
            self.assertEqual(len(receipts), len(admission["claims"]))
            for tail, (subject, obj, place) in scenarios.items():
                with self.subTest(claim=tail):
                    c, r = claims[prefix + tail], receipts[prefix + tail]
                    total += 1
                    self.assertEqual(validate_record("claim", c), [])
                    self.assertEqual(c["review_status"], "draft")
                    self.assertEqual(c["confidence"], "tentative")
                    self.assertEqual(c["basis"], "source_statement")
                    self.assertTrue(c["exceptions"])
                    for key in ("reviewer", "reviewed_at", "verified_at"):
                        self.assertIsNone(c[key])
                    self.assertEqual(c["subject"], subject)
                    self.assertIsNotNone(catalog.by_ref(subject))
                    self.assertEqual(c["scope"]["region_ids"], [place])
                    self.assertEqual(c["scope"]["conditions"], [])
                    self.assertIsNone(c["scope"]["year"])
                    if isinstance(obj, tuple):
                        self.assertEqual(c["predicate"], "seasonal_window")
                        self.assertEqual(c["value"]["season_type"], "harvest")
                        self.assertEqual(c["value"]["supply"], "local_fresh")
                        self.assertEqual(c["value"]["months"], list(obj))
                        self.assertEqual(c["scope"]["months"], list(obj))
                    else:
                        self.assertEqual(c["predicate"], "contextual_affinity")
                        self.assertEqual(c["value"], {"kind": "entity_ref", "entity_id": obj})
                        self.assertEqual(c["scope"]["months"], [])
                    self.assertEqual(r["claim_sha256"], digest(c))
                    self.assertEqual(set(r["source_sha256"]), set(c["source_ids"]))
                    self.assertEqual(len(r["rights"]), 1)
                    evidence = r["rights"][0]
                    s = sources[evidence["source_id"]]
                    all_sources.add(s["id"])
                    self.assertEqual(validate_record("source", s), [])
                    self.assertEqual(r["source_sha256"][s["id"]], digest(s))
                    self.assertRegex(s["content_hash"], r"^[0-9a-f]{64}$")
                    self.assertEqual(s["kind"], "official")
                    self.assertEqual(s["rights"]["status"], "redistribution_approved")
                    self.assertEqual(evidence["terms_url"], s["rights"]["terms_url"])
                    self.assertEqual(evidence["evidence"], s["rights"]["attribution"])
                    self.assertIn(evidence["basis"], ("open_license", "public_domain"))
                    self.assertEqual(r["checked_at"], s["rights"]["checked_at"])
                    checked = datetime.fromisoformat(r["checked_at"].replace("Z", "+00:00"))
                    expiry = datetime.fromisoformat(r["valid_until"].replace("Z", "+00:00"))
                    retrieved = datetime.fromisoformat(s["retrieved_at"].replace("Z", "+00:00"))
                    self.assertLessEqual(retrieved, checked)
                    self.assertEqual(expiry - checked, timedelta(days=365))
                    self.assertTrue(all(e["locator"] for e in c["evidence"]))
        self.assertEqual(total, 6)
        self.assertEqual(len(all_sources), 4)

    def test_no_duplicate_candidate_triples_or_p5_promotions(self):
        for market in EXPECTED:
            draft = read(AUTH / "regional-candidates" / f"{market}.json")
            by_triple = {}
            for row in draft["claims"]:
                key = canonical_bytes([row["subject"], row["predicate"], row["value"], row["scope"]])
                previous = by_triple.setdefault(key, row["id"])
                self.assertEqual(previous, row["id"], f"duplicate: {row['id']}")
                if ":p5-" in row["id"]:
                    self.assertEqual(row["review_status"], "draft")
                    self.assertIsNone(row["reviewer"])


if __name__ == "__main__":
    unittest.main()
