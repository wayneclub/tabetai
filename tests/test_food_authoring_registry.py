"""The food authoring authority is explicit, complete and checkout-local."""
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from food_authoring_registry import (AUTHORITY, MARKETS, DEPTH_SHARDS, OPTIONAL_SHARDS, REQUIRED_SHARDS,
                                     OLD_EDITORIAL_FOLDERS, load_authoring)


class FoodAuthoringRegistryTest(unittest.TestCase):
    def _copy(self, temporary):
        checkout = Path(temporary)
        copytree(ROOT / AUTHORITY, checkout / AUTHORITY)
        return checkout

    def _mutate(self, checkout, change):
        path = checkout / AUTHORITY / "manifest.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        change(value)
        path.write_text(json.dumps(value), encoding="utf-8")

    def test_exact_inventory_and_current_authoring_semantics(self):
        a = load_authoring(ROOT)
        self.assertEqual(a.status, "authoring")
        self.assertEqual(tuple(p.stem.upper() for p in a.regional_paths), MARKETS)
        self.assertEqual(tuple(p.stem for p in a.shard_paths), REQUIRED_SHARDS + OPTIONAL_SHARDS + DEPTH_SHARDS)
        self.assertEqual(a.draft_paths, tuple(sorted(a.draft_paths)))
        self.assertEqual([p.name for p in a.fragment_paths], ["FOOD-KNOWLEDGE.md", "FOOD-TOPOLOGY.md"])
        self.assertEqual(len(a.core["entities"]), 226)
        self.assertEqual(len(a.profiles), 202)
        self.assertEqual(len(a.crosswalk["foods"]), 226)
        self.assertTrue(all(not (ROOT / "editorial" / name).exists() for name in OLD_EDITORIAL_FOLDERS))
        actual = {p.relative_to(a.root).as_posix(): sha256(p.read_bytes()).hexdigest()
                  for p in a.root.rglob("*") if p.is_file()}
        self.assertEqual(a.source_hashes, actual)
        self.assertEqual(a.source_digest,
                         sha256(json.dumps(actual, sort_keys=True, separators=(",", ":")).encode()).hexdigest())
        self.assertEqual(a.release, {"schema_version": 2, "sequence": 3, "channel": "bundled",
                                     "built_at": "2027-01-02T04:21:16Z"})
        self.assertEqual([p.name for p in a.provisional_paths], ["jp.json", "kr.json", "tw.json", "us.json"])
        self.assertEqual(a.reviewed_paths, ())
        self.assertEqual(set(a.context), {"dish_cuisines.json", "food-situations.json", "food-watch.json",
                                         "place_evidence.json", "food-trends-jp.json", "food-trends-kr.json",
                                         "food-trends-tw.json", "food-trends-us.json"})
        self.assertEqual(set(a.context), set(a.context_paths))
        for name, path in a.context_paths.items():
            self.assertEqual(a.context[name], json.loads(path.read_text(encoding="utf-8")))
        self.assertEqual(len(a.context["place_evidence.json"]), 4)
        self.assertEqual({name: row["market"] for name, row in a.context.items() if name.startswith("food-trends-")},
                         {"food-trends-jp.json": "JP", "food-trends-kr.json": "KR",
                          "food-trends-tw.json": "TW", "food-trends-us.json": "US"})

    def test_checkout_independent_digest_and_no_generated_source_dependency(self):
        original = load_authoring(ROOT)
        with TemporaryDirectory() as temp:
            checkout = self._copy(temp)
            copied = load_authoring(checkout)
            self.assertEqual(original.source_hashes, copied.source_hashes)
            self.assertEqual(original.source_digest, copied.source_digest)
            self.assertEqual(original.core, copied.core)
            self.assertFalse((checkout / "src").exists())
            # A live authoring edit changes the source digest without needing
            # to edit a generated asset or to duplicate the source manifest.
            copied.labels_path.write_bytes(copied.labels_path.read_bytes() + b"\n")
            changed = load_authoring(checkout)
            self.assertNotEqual(original.source_digest, changed.source_digest)
            self.assertEqual({k for k in original.source_hashes if original.source_hashes[k] != changed.source_hashes[k]},
                             {"legacy/labels/food-labels-draft.json"})

    def test_paths_order_and_manifest_shape_fail_closed(self):
        mutations = (
            lambda m: m.update(core="../core.json"),
            lambda m: m.update(core="/tmp/core.json"),
            lambda m: m["legacy"]["drafts"].append("legacy/drafts/../core.json"),
            lambda m: m["legacy"]["drafts"].append(m["legacy"]["drafts"][0]),
            lambda m: m["regional_candidates"].reverse(),
            lambda m: m["parallel_learning"]["shards"].pop(),  # undeclared actual evidence file
            lambda m: m["references"].clear(),                 # optional label evidence still present
            lambda m: m.update(schema_version=True),
            lambda m: m.update(status="approved"),
            lambda m: m.update(ignored="runtime/file.json"),
            lambda m: m["release"].update(sequence=0),
            lambda m: m["release"].update(sequence=True),
            lambda m: m["release"].update(channel="reviewed"),
            lambda m: m["release"].update(built_at="2027-02-30T00:00:00Z"),
            lambda m: m["release"].update(built_at="2027-01-01"),
            lambda m: m["context"].update(situations="../food-situations.json"),
        )
        for change in mutations:
            with self.subTest(change=change), TemporaryDirectory() as temp:
                checkout = self._copy(temp)
                self._mutate(checkout, change)
                with self.assertRaises(ValueError):
                    load_authoring(checkout)

    def test_missing_undeclared_and_symlinked_files_never_fallback(self):
        with TemporaryDirectory() as temp:
            checkout = self._copy(temp)
            a = load_authoring(checkout)
            expected = a.core_path.read_bytes()
            a.core_path.unlink()
            with self.assertRaisesRegex(ValueError, "Missing or invalid"):
                load_authoring(checkout)
            a.core_path.symlink_to(ROOT / AUTHORITY / "core.json")
            with self.assertRaisesRegex(ValueError, "Missing or invalid"):
                load_authoring(checkout)
            a.core_path.unlink()
            a.core_path.write_bytes(expected)
            (a.root / "references/undeclared.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "Undeclared"):
                load_authoring(checkout)
            (a.root / "references/undeclared.json").unlink()
            old = checkout / "editorial/drafts"
            old.mkdir()
            with self.assertRaisesRegex(ValueError, "Duplicate pre-authority"):
                load_authoring(checkout)
            old.rmdir()
            (a.root / "unexpected-link").symlink_to(ROOT / AUTHORITY / "references", target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "Symlink"):
                load_authoring(checkout)

    def test_duplicate_json_keys_and_invalid_status_are_rejected(self):
        with TemporaryDirectory() as temp:
            checkout = self._copy(temp)
            path = checkout / AUTHORITY / "manifest.json"
            valid = path.read_text(encoding="utf-8")
            path.write_text(valid.replace('"schema_version": 1,', '"schema_version": 1, "schema_version": 1,', 1))
            with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
                load_authoring(checkout)
            path.write_text(valid)
            a = load_authoring(checkout)
            altered = {**a.core, "status": "reviewed"}
            a.core_path.write_text(json.dumps(altered))
            with self.assertRaisesRegex(ValueError, "Invalid core or crosswalk"):
                load_authoring(checkout)


if __name__ == "__main__":
    unittest.main()
