"""Evidence inventory and reviewer queue never admit a culinary assertion."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "src")]
from food_learning_quality import (PILOT, identity_gap, identity_inventory, learning_report, pilot_report,
                                   provisional_inventory, trend_inventory)


class FoodLearningQualityTest(unittest.TestCase):
    def test_full_report_reconciles_current_database_hash_and_all_gap_rows(self):
        report = learning_report("2027-01-02T08:45:00Z", queue_limit=4)
        self.assertEqual(report["scope"], "knowledge_inventory_not_accuracy")
        runtime = report["runtime"]["kfpi_exact_typed"]
        gaps = report["learning"]["kfpi_identity_gaps"]
        self.assertEqual(sum(gaps["counts"].values()), runtime["rows"])
        self.assertEqual(gaps["review_queue_count"], runtime["rows"] - runtime["unique_typed"])
        self.assertLessEqual(len(gaps["review_queue"]), 4)
        self.assertTrue(all(row["review_status"] == "pending" for row in gaps["review_queue"]))
        self.assertEqual(report["knowledge_quality"]["candidate_packet"]["human_reviewed_cases"], 0)
        self.assertEqual(report["learning"]["source_pilot"]["runtime_admissions"], 0)
        for counts in report["knowledge_quality"]["provisional_by_market"].values():
            self.assertEqual(counts["total"], counts["current"] + counts["expired"] + counts["not_yet_valid"])

    def test_identity_categories_deduplicate_same_canonical_and_separate_search(self):
        typed = {"id": "dish_variant:x", "canonical_id": "x", "tier": "names_only"}
        search = {"id": "x", "canonical_id": "x", "tier": "search_only"}
        other = {"id": "ingredient:y", "canonical_id": "y", "tier": "names_only"}
        self.assertEqual(identity_gap([typed, search]), "unique_typed")
        self.assertEqual(identity_gap([search, other]), "search_only")
        self.assertEqual(identity_gap([other]), "other_identity")
        self.assertEqual(identity_gap([]), "no_exact_identity")
        self.assertEqual(identity_gap([typed, {**typed, "id": "beverage:y", "canonical_id": "y"}]), "ambiguous_typed")

    def test_prior_candidate_is_not_present_identity_and_review_queue_pages_stay_distinct(self):
        class Catalog:
            def lookup(self, name, **options):
                self.options = options
                return []
        catalog = Catalog()
        reference = {"rows": [{"item_code": "001", "native_name": "A", "row": 4, "status": "unmatched"},
                              {"item_code": "002", "native_name": "B", "row": 5, "status": "ambiguous_identity"}]}
        first = identity_inventory(catalog, reference, queue_limit=1)
        second = identity_inventory(catalog, reference, queue_limit=1, queue_offset=1)
        self.assertEqual(catalog.options, {"locale": "ko", "folded": False})
        self.assertEqual(first["counts"]["no_exact_identity"], 2)
        self.assertEqual(first["review_queue"][0]["item_code"], "002")
        self.assertEqual(second["review_queue"][0]["item_code"], "001")
        self.assertEqual(first["review_queue_count"], second["review_queue_count"])
        with self.assertRaises(ValueError):
            identity_inventory(catalog, {"rows": reference["rows"] * 2})

    def test_expired_and_future_provisional_are_not_current_and_empty_market_is_zero(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE context(name TEXT PRIMARY KEY,payload TEXT)")
        values = [{"admission": {"checked_at": "2027-01-02T00:00:00Z", "valid_until": "2027-01-03T00:00:00Z"}},
                  {"admission": {"checked_at": "2026-01-01T00:00:00Z", "valid_until": "2027-01-02T00:00:00Z"}},
                  {"admission": {"checked_at": "2027-01-03T00:00:00Z", "valid_until": "2027-01-04T00:00:00Z"}}]
        db.execute("INSERT INTO context VALUES (?,?)", ("provisional_context:KR", json.dumps({"records": values})))
        now = datetime(2027, 1, 2, tzinfo=timezone.utc)
        result = provisional_inventory(db, now)
        self.assertEqual(result["KR"], dict(total=3, current=1, expired=1, not_yet_valid=1))
        self.assertEqual(result["JP"], dict(total=0, current=0, expired=0, not_yet_valid=0))

    def test_zero_trend_rows_are_not_missing_data(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE context(name TEXT PRIMARY KEY,payload TEXT)")
        for market, learned, expires, trends in [("US", "2026-12-01", "2027-02-01", []),
                                                 ("KR", "2026-11-01", "2026-12-20", [{}])]:
            db.execute("INSERT INTO context VALUES (?,?)", ("food_trends_" + market.lower(),
                       json.dumps(dict(market=market, learned=learned, expires=expires, trends=trends))))
        result = trend_inventory(db, datetime(2027, 1, 2, tzinfo=timezone.utc))
        self.assertEqual((result["US"]["status"], result["US"]["rows"]), ("current", 0))
        self.assertEqual((result["KR"]["status"], result["KR"]["rows"]), ("expired", 1))
        self.assertEqual((result["TW"]["status"], result["TW"]["rows"]), ("missing", None))

    def test_unobserved_source_cannot_have_finding_or_fabricated_review(self):
        self.assertEqual(pilot_report()["source_attempts"], 5)
        for field, value in (("finding", "An unsupported factual conclusion"),
                             ("independent_review", "Invented reviewer"),
                             ("content_sha256", "1" * 64), ("claim_sha256", "0" * 64)):
            with self.subTest(field=field), TemporaryDirectory() as folder:
                data = json.loads(PILOT.read_text(encoding="utf-8"))
                row = next(r for r in data["observations"] if "failed" in r["observation"])
                row[field] = value
                target = Path(folder) / "pilot.json"
                target.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaises(ValueError):
                    pilot_report(target)

    def test_malformed_time_or_unbounded_reviewer_query_is_rejected(self):
        for date, limit, offset in [("2027-01-02T08:45:00", 0, 0), ("2027-01-02T08:45:00Z", 41, 0),
                                    ("2027-01-02T08:45:00Z", 0, 1)]:
            with self.assertRaises(ValueError):
                learning_report(date, queue_limit=limit, queue_offset=offset)
