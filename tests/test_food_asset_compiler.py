"""The one food compiler rebuilds validated assets without reading old projections."""
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from food_asset_compiler import OUTPUT_PATHS, check_assets, compile_assets
from food_authoring_registry import AUTHORITY, load_authoring


class FoodAssetCompilerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planned = compile_assets(ROOT)

    def _authority(self, temp):
        checkout = Path(temp)
        copytree(ROOT / AUTHORITY, checkout / AUTHORITY)
        return checkout

    def _isolated_checkout(self, temp):
        checkout = self._authority(temp)
        copytree(ROOT / "src/tabetai", checkout / "src/tabetai",
                 ignore=lambda _, files: {name for name in files if name == "__pycache__" or name.endswith(".pyc")})
        return checkout

    def _edit(self, path, edit):
        raw = json.loads(path.read_text(encoding="utf-8"))
        edit(raw)
        path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

    def test_no_drift_and_byte_identical_determinism(self):
        self.assertEqual(set(self.planned), set(OUTPUT_PATHS))
        self.assertEqual(len(self.planned), 9)
        before = {path: (sha256((ROOT / path).read_bytes()).hexdigest(), (ROOT / path).stat().st_mtime_ns)
                  for path in self.planned}
        self.assertEqual(check_assets(ROOT, self.planned), [])
        self.assertEqual(compile_assets(ROOT), self.planned)
        self.assertEqual(before, {path: (sha256((ROOT / path).read_bytes()).hexdigest(), (ROOT / path).stat().st_mtime_ns)
                                  for path in self.planned})

    def test_rebuild_from_selected_authority_with_malformed_runtime_projections(self):
        # Simulate a checkout interrupted during generation. Even the import-
        # time V2 and lazy profiles must come from the staged candidate, never
        # those installed bytes or this process's previously loaded defaults.
        with TemporaryDirectory() as folder:
            checkout = self._isolated_checkout(folder)
            for relative in self.planned:
                target = checkout / relative
                if target.exists():
                    target.write_bytes(b"{ stale malformed runtime")
            before = check_assets(checkout, self.planned)
            self.assertEqual(before, sorted(self.planned))
            self.assertEqual(compile_assets(checkout), self.planned)
            self.assertEqual(check_assets(checkout, self.planned), before)
            self.assertEqual((checkout / "src/tabetai/knowledge/food-v2.json").read_bytes(), b"{ stale malformed runtime")
            self.assertFalse((checkout / "docs/development/food-id-map.json").exists())

    def test_authoring_revision_is_compiled_from_the_selected_checkout(self):
        with TemporaryDirectory() as folder:
            checkout = self._isolated_checkout(folder)
            inputs = load_authoring(checkout)
            self._edit(inputs.core_path, lambda data: data.update(revision=data["revision"] + 1))
            with self.assertRaisesRegex(ValueError, "changed before compilation"):
                compile_assets(checkout, inputs=inputs)
            new = compile_assets(checkout)
            changed = [name for name in self.planned if self.planned[name] != new[name]]
            self.assertEqual(changed, ["src/tabetai/knowledge/food-v2.json"])
            self.assertEqual(json.loads(new[changed[0]])["revision"], inputs.core["revision"] + 1)
            self.assertEqual((checkout / changed[0]).read_bytes(), self.planned[changed[0]])

    def test_invalid_example_provenance_and_nonpilot_missing_profile_fail_before_write(self):
        with TemporaryDirectory() as temp:
            checkout = self._authority(temp)
            inputs = load_authoring(checkout)
            key = next(key for key, value in inputs.profiles.items() if value.get("check_scope") == "example_only")
            self._edit(inputs.profiles_path, lambda data: data[key].update(method="changed evidence without review"))
            with self.assertRaisesRegex(ValueError, "scope or digest mismatch"):
                compile_assets(checkout)
            self.assertFalse((checkout / "src").exists())
            inputs.profiles_path.write_bytes((ROOT / AUTHORITY / "profiles.json").read_bytes())
            key = inputs.core["markets"]["FR"]["picks"][0]
            self._edit(inputs.profiles_path, lambda data: data.pop(key))
            with self.assertRaisesRegex(ValueError, "Missing food pick profile: FR"):
                compile_assets(checkout)
            self.assertFalse((checkout / "src").exists())

    def test_invalid_category_market_and_approved_crosswalk_fail_closed(self):
        with TemporaryDirectory() as temp:
            checkout = self._isolated_checkout(temp)
            inputs = load_authoring(checkout)
            self._edit(inputs.categories_path, lambda data: data.update(sushi=[["sushi"], "seafood"]))
            with self.assertRaisesRegex(ValueError, "Invalid food category"):
                compile_assets(checkout)
            inputs.categories_path.write_bytes((ROOT / AUTHORITY / "categories.json").read_bytes())
            self._edit(inputs.core_path, lambda data: data["markets"].pop("AU"))
            with self.assertRaisesRegex(ValueError, "Food market coverage mismatch"):
                compile_assets(checkout)
            inputs.core_path.write_bytes((ROOT / AUTHORITY / "core.json").read_bytes())
            self._edit(inputs.crosswalk_path, lambda data: data["foods"]["hot_pot"].update(note="not reviewed"))
            with self.assertRaisesRegex(ValueError, "crosswalk changed; review required"):
                compile_assets(checkout)
            self.assertEqual((checkout / "src/tabetai/knowledge/food-v2.json").read_bytes(),
                             self.planned["src/tabetai/knowledge/food-v2.json"])

    def test_check_unsafe_links_and_invalid_plan_without_mutation(self):
        with TemporaryDirectory() as temp:
            checkout = Path(temp) / "checkout"
            checkout.mkdir()
            for relative, raw in self.planned.items():
                target = checkout / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
            self.assertEqual(check_assets(checkout, self.planned), [])
            key = "src/tabetai/knowledge/food-v2.json"
            target = checkout / key
            outside = Path(temp) / "outside.json"
            outside.write_bytes(self.planned[key])
            target.unlink()
            target.symlink_to(outside)
            self.assertEqual(check_assets(checkout, self.planned), [key])
            target.unlink()
            target.hardlink_to(outside)
            self.assertEqual(check_assets(checkout, self.planned), [key])
            target.unlink()
            target.write_bytes(self.planned[key])
            # Link a directory with byte-identical data, not just a final file.
            host = checkout / "integrations/muse"
            saved = Path(temp) / "muse"
            host.rename(saved)
            host.symlink_to(saved, target_is_directory=True)
            self.assertEqual(check_assets(checkout, self.planned), [p for p in OUTPUT_PATHS if p.startswith("integrations/muse/")])
            self.assertEqual(outside.read_bytes(), self.planned[key])
            with self.assertRaisesRegex(ValueError, "asset paths"):
                check_assets(checkout, {**self.planned, "../outside.json": b"should never be read"})
            with self.assertRaisesRegex(ValueError, "asset bytes"):
                check_assets(checkout, {**self.planned, key: "string"})


if __name__ == "__main__":
    unittest.main()
