"""Canonical SQLite compiler rebuilds from selected authority, not installed data."""
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from food_db_compiler import DB_PATH, MANIFEST_PATH, WORKER_PATH, check_database, compile_database, _japan_topic_names
from food_authoring_registry import AUTHORITY, load_authoring
from tabetai.knowledge.db_schema import parse_manifest


class FoodAssetCompilerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planned = compile_database(ROOT)

    def _authority(self, temp):
        checkout = Path(temp)
        copytree(ROOT / AUTHORITY, checkout / AUTHORITY)
        return checkout

    def _edit(self, path, edit):
        raw = json.loads(path.read_text(encoding="utf-8"))
        edit(raw)
        path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

    def test_rebuild_from_selected_authority_with_malformed_runtime_projections(self):
        with TemporaryDirectory() as folder:
            checkout = self._authority(folder)
            for relative in self.planned:
                target = checkout / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"stale malformed generated output")
            before = check_database(checkout, self.planned)
            self.assertEqual(before, sorted(self.planned))
            self.assertEqual(compile_database(checkout), self.planned)
            self.assertEqual(check_database(checkout, self.planned), before)
            self.assertEqual((checkout / DB_PATH).read_bytes(), b"stale malformed generated output")

    def test_authoring_revision_compiles_selected_source_and_fences_prior_digest(self):
        with TemporaryDirectory() as folder:
            checkout = self._authority(folder)
            inputs = load_authoring(checkout)
            self._edit(inputs.core_path, lambda data: data.update(revision=data["revision"] + 1))
            with self.assertRaisesRegex(ValueError, "changed before compilation"):
                compile_database(checkout, inputs=inputs)
            new = compile_database(checkout)
            self.assertEqual(set(new), set(self.planned))
            self.assertTrue(all(self.planned[key] != new[key] for key in new))
            self.assertEqual(parse_manifest(new[MANIFEST_PATH])["revision"], inputs.core["revision"] + 1)
            self.assertFalse((checkout / "src").exists())

    def test_invalid_example_provenance_and_nonpilot_missing_profile_fail_before_write(self):
        with TemporaryDirectory() as temp:
            checkout = self._authority(temp)
            inputs = load_authoring(checkout)
            key = next(key for key, value in inputs.profiles.items() if value.get("check_scope") == "example_only")
            self._edit(inputs.profiles_path, lambda data: data[key].update(method="changed evidence without review"))
            with self.assertRaisesRegex(ValueError, "scope or digest mismatch"):
                compile_database(checkout)
            self.assertFalse((checkout / "src").exists())
            inputs.profiles_path.write_bytes((ROOT / AUTHORITY / "profiles.json").read_bytes())
            key = inputs.core["markets"]["FR"]["picks"][0]
            self._edit(inputs.profiles_path, lambda data: data.pop(key))
            with self.assertRaisesRegex(ValueError, "missing pick profile"):
                compile_database(checkout)
            self.assertFalse((checkout / "src").exists())

    def test_invalid_category_market_core_and_crosswalk_fail_closed(self):
        with TemporaryDirectory() as temp:
            checkout = self._authority(temp)
            inputs = load_authoring(checkout)
            self._edit(inputs.categories_path, lambda data: data.update(sushi=[["sushi"], "seafood"]))
            with self.assertRaisesRegex(ValueError, "category traits"):
                compile_database(checkout)
            inputs.categories_path.write_bytes((ROOT / AUTHORITY / "categories.json").read_bytes())
            self._edit(inputs.core_path, lambda data: data["markets"].pop("AU"))
            with self.assertRaisesRegex(ValueError, "market coverage"):
                compile_database(checkout)
            inputs.core_path.write_bytes((ROOT / AUTHORITY / "core.json").read_bytes())
            self._edit(inputs.core_path, lambda data: data["entities"]["sushi"].update(parents=["sushi"]))
            with self.assertRaisesRegex(ValueError, "parent graph"):
                compile_database(checkout)
            inputs.core_path.write_bytes((ROOT / AUTHORITY / "core.json").read_bytes())
            self._edit(inputs.crosswalk_path, lambda data: data["foods"]["hot_pot"].update(note="not reviewed"))
            with self.assertRaisesRegex(ValueError, "crosswalk"):
                compile_database(checkout)
            self.assertFalse((checkout / DB_PATH).exists())

    def test_check_unsafe_links_and_invalid_plan_without_mutation(self):
        with TemporaryDirectory() as temp:
            checkout = Path(temp) / "checkout"
            checkout.mkdir()
            for relative, raw in self.planned.items():
                target = checkout / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
            self.assertEqual(check_database(checkout, self.planned), [])
            target = checkout / DB_PATH
            outside = Path(temp) / "outside.db"
            outside.write_bytes(self.planned[DB_PATH])
            target.unlink()
            target.symlink_to(outside)
            self.assertIn(DB_PATH, check_database(checkout, self.planned))
            target.unlink()
            target.hardlink_to(outside)
            self.assertIn(DB_PATH, check_database(checkout, self.planned))
            target.unlink()
            target.write_bytes(self.planned[DB_PATH])
            host = checkout / "infra/learn"
            saved = Path(temp) / "learn"
            host.rename(saved)
            host.symlink_to(saved, target_is_directory=True)
            self.assertEqual(check_database(checkout, self.planned), [WORKER_PATH])
            self.assertEqual(outside.read_bytes(), self.planned[DB_PATH])
            with self.assertRaisesRegex(ValueError, "output allowlist"):
                check_database(checkout, {**self.planned, "../outside.db": b"should never be read"})
            with self.assertRaisesRegex(ValueError, "output allowlist"):
                check_database(checkout, {**self.planned, DB_PATH: "string"})

    def test_exact_compact_japan_topic_names_and_fallback(self):
        authored = load_authoring(ROOT)
        graph = json.loads(authored.topology_path.read_text(encoding="utf-8"))
        projected = _japan_topic_names(graph)
        # Independent Stage A topology result digest. Original 290 entries,
        # first-authored collision precedence, fallback labels all preserved.
        canonical = json.dumps(projected, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        self.assertEqual(len(projected), 290)
        self.assertEqual(sha256(canonical).hexdigest(), "ec53ee5df1ed8d737a586d3b91b60256eaa15de3bc29686673cec67f8255f2d3")
        graph = {"nodes": [
            {"type": "dish", "label": {"ja": "例", "en": "Example"}},
            {"type": "ingredient", "label": {"ja": "別", "en": "Example"}},
            {"type": "place", "label": {"ja": "場所", "en": "Place"}},
        ]}
        self.assertEqual(_japan_topic_names(graph)["example"],
                         ["例", {"zh-TW": "例", "en": "Example", "ko": "Example"}])
        self.assertNotIn("place", _japan_topic_names(graph))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "food.db"
            path.write_bytes(self.planned[DB_PATH])
            db = sqlite3.connect(path)
            try:
                self.assertEqual(json.loads(db.execute("SELECT payload FROM context WHERE name='japan_topic_names'").fetchone()[0]), projected)
                self.assertIsNone(db.execute("SELECT payload FROM context WHERE name='japan_topology'").fetchone())
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
