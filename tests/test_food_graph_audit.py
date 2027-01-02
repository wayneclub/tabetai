"""Draft topology and source rechecks may not alter canonical knowledge."""
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "src")]
from food_authoring_registry import MARKETS, load_authoring
from food_graph_audit import _load_declared, claim_review_queue, graph_learning_audit, legacy_projection, weak_components
from food_learning_quality import RECHECK, learning_report, pilot_report

NOW = "2027-01-02T11:16:00Z"
DB = ROOT / "src/tabetai/knowledge/food.db"


class FoodGraphAuditTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(DB.as_uri() + "?mode=ro&immutable=1", uri=True)
        self.addCleanup(self.db.close)
        self.inputs = load_authoring()
        self.ledgers = [(_load_declared(self.inputs, path),
                         self.inputs.source_hashes[path.relative_to(self.inputs.root).as_posix()])
                        for path in self.inputs.regional_paths]
        self.now = datetime.fromisoformat(NOW.replace("Z", "+00:00"))

    def test_structural_denominators_exclude_same_none_and_keep_legacy_distinct(self):
        graph, queue = graph_learning_audit(self.db, as_of=self.now)
        identity = graph["identity_projection"]
        self.assertEqual(identity["nodes"], self.db.execute("SELECT count(*) FROM entity").fetchone()[0])
        self.assertEqual(identity["crosswalk_rows"], identity["same_self_rows"] + identity["none_rows"] +
                         identity["nonself_edges"])
        self.assertEqual(sum(identity["edge_counts"].values()), identity["nonself_edges"])
        self.assertEqual(identity["nodes"], identity["connected_nodes"] + identity["isolate_nodes"])
        self.assertEqual(set(identity["guide_pick_crosswalk_by_market"]), set(MARKETS))
        self.assertEqual(set(identity["edge_counts"]) - {"broader", "narrower", "related"}, set())
        legacy = graph["legacy_japan_reference"]
        self.assertEqual(legacy["scope"], "legacy_reference_only")
        self.assertEqual(legacy["raw_edges"] - legacy["unique_triples"], legacy["duplicate_triple_rows"])
        self.assertEqual(sum(legacy["edge_counts"].values()), legacy["unique_triples"])
        self.assertNotEqual(legacy["nodes"], identity["nodes"])
        self.assertEqual(queue["review_queue"], [])

    def test_weak_components_do_not_turn_structure_into_community_or_food_facts(self):
        stats, mapping = weak_components(["a","b","c","d","e"], [("a","b"), ("b","a"), ("b","c"), ("d","d")])
        self.assertEqual(stats["size_histogram"], {"1": 2, "3": 1})
        self.assertEqual(stats["largest_component_nodes"], 3)
        self.assertEqual(stats["nontrivial_components"], 1)
        self.assertEqual(mapping["a"], mapping["c"])
        self.assertNotEqual(mapping["d"], mapping["e"])
        self.assertEqual(stats["scope"], "undirected_structural_reachability_only")
        with self.assertRaises(ValueError):
            weak_components(["a"], [("a","unregistered")])
        graph, _ = graph_learning_audit(self.db, as_of=self.now)
        for key in ("identity_projection", "legacy_japan_reference"):
            row = graph[key]
            components = row["weak_components"]
            sizes = components["size_histogram"]
            self.assertEqual(sum(int(size)*count for size,count in sizes.items()), row["nodes"])
            self.assertEqual(sizes.get("1", 0), row["isolate_nodes"])
            self.assertEqual(sum(sizes.values()), components["components_including_isolates"])
            self.assertEqual(sum(count for size,count in sizes.items() if size != "1"),
                             components["nontrivial_components"])
        identity = graph["identity_projection"]
        # Market pick subsets have a different denominator from the full projection.
        for market, row in identity["guide_pick_crosswalk_by_market"].items():
            with self.subTest(market=market):
                n = row["configured_guide_picks"]
                self.assertEqual(row["crosswalk_connected_picks"]+row["crosswalk_isolated_picks"], n)
                histogram = row["induced_pick_weak_components"]["size_histogram"]
                self.assertEqual(sum(int(size)*count for size,count in histogram.items()), n)
                self.assertLessEqual(row["global_weak_components_touched_by_picks"], n)

    def test_queue_pages_partition_exact_drafts_without_fabricating_reviews(self):
        before = sha256(DB.read_bytes()).hexdigest()
        expected = {claim["id"] for ledger, _ in self.ledgers for claim in ledger["claims"]}
        frozen = {key for key in expected if ":p5-" in key}
        first = claim_review_queue(self.db, self.ledgers, as_of=self.now, limit=40)
        self.assertEqual(first["draft_claims"], len(expected))
        self.assertEqual(first["p5_frozen_claims"], len(frozen))
        self.assertEqual(first["reviewed_claims"], 0)
        self.assertEqual(first["issued_review_receipts"], 0)
        self.assertEqual(first["runtime_admissions"], 0)
        self.assertEqual(sum(m["draft_claims"] for m in first["by_market"].values()), len(expected))
        seen = set()
        raw_claims = {claim["id"]: (claim, digest) for ledger, digest in self.ledgers
                      for claim in ledger["claims"]}
        for offset in range(0, len(expected), 40):
            result = claim_review_queue(self.db, self.ledgers, as_of=self.now, limit=40, offset=offset)
            self.assertEqual(result["queue_sha256"], first["queue_sha256"])
            self.assertEqual(result["draft_claims"], len(expected))
            for row in result["review_queue"]:
                key = row["claim_id"]
                self.assertNotIn(key, seen)
                seen.add(key)
                self.assertIn("independent_review_receipt_required", row["blockers"])
                self.assertFalse(row["runtime_admission"])
                claim, digest = raw_claims[key]
                self.assertEqual(row["ledger_sha256"], digest)
                claim_hash = sha256(json.dumps(claim, ensure_ascii=False, sort_keys=True,
                                               separators=(",", ":")).encode()).hexdigest()
                self.assertEqual(row["claim_sha256"], claim_hash)
                self.assertEqual(row["review_status"], "draft")
                self.assertEqual(row["value"], claim["value"])
                self.assertEqual(row["scope"], claim["scope"])
                self.assertEqual({s["id"] for s in row["source_records"]}, set(claim["source_ids"]))
                self.assertFalse(set(row["unresolved_reference_ids"]) & row["canonical_ref_matches"].keys())
        self.assertEqual(seen, expected)
        self.assertEqual(sha256(DB.read_bytes()).hexdigest(), before)

    def test_priority_uses_validated_recheck_ids_and_always_keeps_draft_status(self):
        report = learning_report(NOW, claim_limit=20)
        rows = report["learning"]["claim_review_queue"]["review_queue"]
        recheck = pilot_report(RECHECK, markets=MARKETS, include_claim_ids=True)
        self.assertGreaterEqual(recheck["source_attempts"], 4)
        self.assertEqual(recheck["raw_acquired"], 0)
        self.assertEqual(recheck["human_reviewed"], 0)
        by_id = {row["claim_id"]: row for row in rows}
        self.assertTrue(set(recheck["claim_ids"]) <= by_id.keys())
        self.assertTrue(all(by_id[key]["priority"] == 0 for key in recheck["claim_ids"]))
        self.assertTrue(all(not by_id[key]["runtime_admission"] for key in recheck["claim_ids"]))
        for field, value in (("url", "https://example.org/not-authored"), ("independent_review", "fake"),
                             ("claim_sha256", "0" * 64)):
            with self.subTest(field=field), TemporaryDirectory() as directory:
                data = json.loads(RECHECK.read_text(encoding="utf-8"))
                data["observations"][0][field] = value
                target = Path(directory) / "recheck.json"
                target.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaises(ValueError):
                    pilot_report(target, markets=MARKETS)

    def test_forged_review_duplicate_id_and_bad_bounds_fail_closed(self):
        for change in ("review", "duplicate", "source"):
            with self.subTest(change=change):
                ledgers = deepcopy(self.ledgers)
                ledger = ledgers[0][0]
                if change == "review":
                    ledger["claims"][0]["reviewer"] = "Invented reviewer"
                elif change == "duplicate":
                    ledger["claims"].append(ledger["claims"][0])
                else:
                    ledger["claims"][0]["source_ids"] = ["source:missing"]
                with self.assertRaises(ValueError):
                    claim_review_queue(self.db, ledgers, as_of=self.now)
        for limit, offset in ((41, 0), (0, 1), (1, -1), (True, 0)):
            with self.subTest(limit=limit, offset=offset), self.assertRaises(ValueError):
                claim_review_queue(self.db, self.ledgers, as_of=self.now, limit=limit, offset=offset)

    def test_legacy_dangling_reference_is_not_counted(self):
        with self.assertRaises(ValueError):
            legacy_projection({"nodes": [{"id": "A", "type": "dish"}],
                               "edges": [{"from": "A", "to": "Z", "rel": "made_with"}]})

    def test_reviewed_counterpart_does_not_approve_pending_draft(self):
        # Minimal view of a future catalog with a separately reviewed ID.
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("CREATE TABLE entity(pk INTEGER,id TEXT); CREATE TABLE ref(id TEXT,canonical_pk INTEGER);"
                         "CREATE TABLE claim(id TEXT);")
        key = self.ledgers[0][0]["claims"][0]["id"]
        db.execute("INSERT INTO claim VALUES (?)", (key,))
        result = claim_review_queue(db, self.ledgers, as_of=self.now, limit=1, priority_claims=[key])
        row = result["review_queue"][0]
        self.assertEqual(result["reviewed_sql_counterpart_ids"], 1)
        self.assertEqual(row["receipt_status"], "counterpart_exists_not_compared")
        self.assertFalse(row["runtime_admission"])
        self.assertIn("reviewed_counterpart_requires_reconciliation", row["blockers"])

    def test_real_cli_unchanged_default_and_paged_claim_output(self):
        cli = [sys.executable, str(ROOT / "tools/food_culture_audit.py")]
        raw = subprocess.run(cli, check=True, capture_output=True, text=True)
        self.assertEqual(set(json.loads(raw.stdout)), {"runtime", "validation"})
        paged = subprocess.run(cli + ["--learning-report", "--as-of", NOW, "--claim-review-limit", "2",
                                      "--claim-review-offset", "2"], check=True, capture_output=True, text=True)
        queue = json.loads(paged.stdout)["learning"]["claim_review_queue"]
        self.assertEqual(queue["queue_offset"], 2)
        self.assertEqual(len(queue["review_queue"]), 2)
        invalid = subprocess.run(cli + ["--claim-review-limit", "2"], capture_output=True, text=True)
        self.assertNotEqual(invalid.returncode, 0)
