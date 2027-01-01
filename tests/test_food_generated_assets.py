"""Generated food projections are exact, checked once per official test run."""
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from food_asset_compiler import check_assets, compile_assets
from build_food_market_release import build as build_market_release


OUTPUTS = {
    "src/tabetai/knowledge/food-v2.json",
    "src/tabetai/knowledge/regional-profiles.json",
    "src/tabetai/knowledge/categories.json",
    "src/tabetai/knowledge/food_names.json",
    "src/tabetai/knowledge/category_names.json",
    "docs/development/food-id-map.json",
    "integrations/muse/FOOD-TOPOLOGY.json",
    "integrations/muse/FOOD-KNOWLEDGE.md",
    "integrations/muse/FOOD-TOPOLOGY.md",
}


class FoodGeneratedAssetsTest(unittest.TestCase):
    def test_exact_projections_and_read_only_drift_check(self):
        # Compile once: shipping code must not depend on authoring data or
        # rerun this expensive gate on every staged test install.
        planned = compile_assets(ROOT)
        self.assertEqual(set(planned), OUTPUTS)
        self.assertFalse(check_assets(ROOT, planned))
        for relative, payload in planned.items():
            self.assertIsInstance(payload, bytes)
            self.assertEqual((ROOT / relative).read_bytes(), payload, relative)

        with TemporaryDirectory() as tmp:
            mirror = Path(tmp)
            for relative, payload in planned.items():
                path = mirror / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(payload)
            self.assertFalse(check_assets(mirror, planned))
            altered = "src/tabetai/knowledge/food-v2.json"
            missing = "src/tabetai/knowledge/category_names.json"
            # A semantically equivalent JSON whitespace edit is still
            # generated-byte drift and must never be silently fixed by check.
            changed = planned[altered] + b" "
            (mirror / altered).write_bytes(changed)
            (mirror / missing).unlink()
            differences = check_assets(mirror, planned)
            self.assertEqual(differences, sorted([altered, missing]))
            self.assertEqual((mirror / altered).read_bytes(), changed)
            self.assertFalse((mirror / missing).exists())

    def test_release_checks_generated_assets_before_packaging(self):
        workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        check = workflow.index("python3 tools/food_knowledge.py check")
        bundle = workflow.index("python3 tools/build_skill_bundle.py --host muse")
        self.assertLess(check, bundle)
        # The established tests workflow runs the official suite, which
        # discovers this file without introducing a run of the compiler per
        # independent bundle build.
        workflow = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        self.assertIn("python3 tools/run_tests.py", workflow)

    def test_alternate_canary_checkout_uses_its_own_process(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            selected = root / "selected"
            compiler = selected / "tools/build_food_market_release.py"
            compiler.parent.mkdir(parents=True)
            compiler.write_text("# Test-only path; subprocess is mocked.\n", encoding="utf-8")
            destination = root / "artifact"
            clock = "2027-01-01T00:00:00Z"
            expected = {"status": "local_canary", "manifest_sha256": "a" * 64, "objects": 5, "bytes": 10}
            with patch("build_food_market_release.subprocess.run",
                       return_value=subprocess.CompletedProcess([], 0, json.dumps(expected), "")) as invoke:
                returned = build_market_release(destination, sequence=5, as_of=clock, checkout=selected)
                self.assertEqual(returned, expected)
                invoke.assert_called_once_with(
                    [sys.executable, "-B", str(compiler), "--out", str(destination),
                     "--sequence", "5", "--as-of", clock],
                    cwd=selected, capture_output=True, text=True)
            with patch("build_food_market_release.subprocess.run") as invoke:
                with self.assertRaisesRegex(ValueError, "sequence"):
                    build_market_release(destination, sequence="5", as_of=clock, checkout=selected)
                invoke.assert_not_called()
            self.assertFalse(destination.exists())


if __name__ == "__main__":
    unittest.main()
