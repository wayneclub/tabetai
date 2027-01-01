"""The official test runner checks the canonical food database and Worker projection."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from food_db_compiler import (DB_PATH, MANIFEST_PATH, WORKER_PATH, check_database, compile_database)
from tabetai.knowledge.db_schema import canonical_bytes, parse_manifest, semantic_hash


class FoodGeneratedAssetsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planned = compile_database(ROOT)

    def _mirror(self, root):
        for key, raw in self.planned.items():
            dest = root / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)

    def test_exact_projections_integrity_determinism_and_read_only_drift(self):
        planned = self.planned
        self.assertEqual(set(planned), {DB_PATH, MANIFEST_PATH, WORKER_PATH})
        self.assertFalse(check_database(ROOT, planned))
        self.assertEqual(compile_database(ROOT), planned, "same SQLite producer must reproduce exact bytes")
        manifest = parse_manifest(planned[MANIFEST_PATH])
        self.assertEqual(sha256(planned[DB_PATH]).hexdigest(), manifest["db"]["sha256"])
        self.assertEqual(len(planned[DB_PATH]), manifest["db"]["size"])
        with TemporaryDirectory() as tmp:
            mirror = Path(tmp)
            self._mirror(mirror)
            self.assertFalse(check_database(mirror, planned))
            db = mirror / DB_PATH
            raw = db.read_bytes()
            db.write_bytes(raw[:-1])
            self.assertIn(DB_PATH, check_database(mirror, planned))
            self.assertEqual(db.read_bytes(), raw[:-1])
            db.write_bytes(raw)
            (mirror / WORKER_PATH).unlink()
            self.assertEqual(check_database(mirror, planned), [WORKER_PATH])
            self.assertFalse((mirror / WORKER_PATH).exists())

    def test_portable_semantic_check_does_not_accept_unpinned_or_changed_rows(self):
        # Alternate page layout simulates different SQLite producers. The
        # manifest still must pin the exact issued binary, and the generated
        # Worker projection must reflect that binary hash.
        with TemporaryDirectory() as tmp:
            mirror = Path(tmp)
            self._mirror(mirror)
            path = mirror / DB_PATH
            with sqlite3.connect(path) as db:
                db.execute("PRAGMA page_size=2048")
                db.execute("VACUUM")
                actual_digest = semantic_hash(db)
            manifest = parse_manifest(self.planned[MANIFEST_PATH])
            self.assertEqual(actual_digest, manifest["db"]["semantic_sha256"])
            self.assertNotEqual(path.read_bytes(), self.planned[DB_PATH])
            self.assertIn(DB_PATH, check_database(mirror, self.planned))
            old = manifest["db"]["sha256"]
            raw = path.read_bytes()
            actual = sha256(raw).hexdigest()
            manifest["db"]["sha256"] = actual
            manifest["db"]["size"] = len(raw)
            (mirror / MANIFEST_PATH).write_bytes(canonical_bytes(manifest))
            (mirror / WORKER_PATH).write_bytes(self.planned[WORKER_PATH].replace(old.encode(), actual.encode(), 1))
            self.assertFalse(check_database(mirror, self.planned))
            with sqlite3.connect(path) as db:
                db.execute("UPDATE market SET ordinal=ordinal+100 WHERE id='JP'")
                db.commit()
            changed = path.read_bytes()
            manifest["db"]["sha256"] = sha256(changed).hexdigest()
            manifest["db"]["size"] = len(changed)
            (mirror / MANIFEST_PATH).write_bytes(canonical_bytes(manifest))
            self.assertIn(DB_PATH, check_database(mirror, self.planned))

    def test_release_checks_generated_assets_before_packaging(self):
        workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        self.assertLess(workflow.index("python3 tools/food_knowledge.py check"),
                        workflow.index("python3 tools/build_skill_bundle.py --host muse"))
        self.assertIn("python3 tools/run_tests.py", (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8"))

    def test_indexed_exact_query_plan(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "food.db"
            path.write_bytes(self.planned[DB_PATH])
            with sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True) as db:
                # Check actual access path rather than assert a machine-specific
                # time. The term must be the outer indexed lookup; no ref scan.
                sql = """SELECT ref.id FROM lookup CROSS JOIN ref ON ref.pk=lookup.ref_pk
                         WHERE lookup.form=? AND lookup.flags&1!=0 ORDER BY ref.id"""
                plan = " ".join(row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql, ("sushi",)))
                self.assertIn("SEARCH lookup USING PRIMARY KEY", plan)
                self.assertIn("SEARCH ref USING INTEGER PRIMARY KEY", plan)
                self.assertNotIn("SCAN ref", plan)


if __name__ == "__main__":
    unittest.main()
