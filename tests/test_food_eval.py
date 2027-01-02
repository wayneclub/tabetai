"""Offline fixture harness contracts; no provider or assistant invocation."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from food_eval.adapters import fixture_arms, legacy_smoke
from food_eval.contracts import Answer, Arm, Invalid, canonical, digest
from food_eval.dataset import Dataset
from food_eval.runner import run

FIXTURES = ROOT / "evals/food/v1"


class DatasetTest(unittest.TestCase):
    def test_original_pack_and_complete_case_arm_grid(self):
        dataset = Dataset.load(FIXTURES)
        self.assertEqual(len(dataset.cases), 16)
        self.assertEqual(len(dataset.answers), 32)
        self.assertEqual(len(dataset.gold), 16)

    def test_manifest_rejects_changed_content(self):
        with TemporaryDirectory() as home:
            folder = Path(home) / "fixtures"
            shutil.copytree(FIXTURES, folder)
            with (folder / "cases.jsonl").open("ab") as file:
                file.write(b"\n")
            with self.assertRaisesRegex(Invalid, "hash mismatch"):
                Dataset.load(folder)

    def test_rehashed_content_still_rejects_cross_split_leakage(self):
        with TemporaryDirectory() as home:
            folder = Path(home) / "fixtures"
            shutil.copytree(FIXTURES, folder)
            case_path = folder / "cases.jsonl"
            cases = [json.loads(line) for line in case_path.read_text().splitlines()]
            cases[0]["split"] = "practice"
            raw = b"".join(canonical(row) + b"\n" for row in cases)
            case_path.write_bytes(raw)
            manifest_path = folder / "manifest.json"
            manifest = json.loads(manifest_path.read_text())
            manifest["files"]["cases.jsonl"] = hashlib.sha256(raw).hexdigest()
            manifest["split_sha256"] = digest(sorted([row["id"], row["cluster_id"], row["split"]] for row in cases))
            manifest_path.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(Invalid, "leaks across splits"):
                Dataset.load(folder)

    def test_answer_requires_distinct_claims_and_known_assertion(self):
        row = {"status": "ok", "decision": "decision:x",
               "claims": [{"id": "claim:x", "assertion": "verified"}] * 2}
        with self.assertRaisesRegex(Invalid, "duplicate claim"):
            Answer.read(row)
        row["claims"] = [{"id": "claim:x", "assertion": "assume"}]
        with self.assertRaisesRegex(Invalid, "assertion"):
            Answer.read(row)
        row["status"] = "timeout"
        row["claims"] = []
        with self.assertRaisesRegex(Invalid, "non-answer"):
            Answer.read(row)


class ExecutionTest(unittest.TestCase):
    def setUp(self):
        self.dataset = Dataset.load(FIXTURES)
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name) / "run"
        self.code = {"commit": "fixture", "evaluator_sha256": "fixture"}
        mocked = patch("food_eval.runner.identity", return_value=self.code)
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_failure_and_uncertainty_denominators_are_preserved(self):
        result = run(self.dataset, "regression", self.out)
        reference = result["arms"]["fixture-reference"]["overall"]
        control = result["arms"]["fixture-control"]["overall"]
        self.assertEqual(reference["actionable_all"]["denominator"], 12)
        self.assertEqual(reference["actionable_feasible"]["numerator"], 8)
        self.assertEqual(reference["correct_no_solution"]["numerator"], 4)
        self.assertEqual(control["statuses"]["timeout"], 1)
        self.assertEqual(control["statuses"]["refused"], 1)
        self.assertEqual(control["statuses"]["not_available"], 1)
        self.assertEqual(control["critical_failures"], 1)
        self.assertEqual(control["actionable_feasible"]["denominator"], 8)
        self.assertEqual(control["actionable_feasible"]["numerator"], 4)
        self.assertEqual(result["arms"]["fixture-reference"]["paired_clusters_all_correct"]["numerator"], 4)
        self.assertEqual(result["arms"]["fixture-control"]["paired_clusters_all_correct"]["numerator"], 0)
        self.assertEqual(sum(control["statuses"].values()), 12)
        self.assertEqual(len(list(self.out.glob("*.json"))), 25)

    def test_resume_reuses_checkpoints_without_reinvoking_adapters(self):
        original = run(self.dataset, "regression", self.out)

        def forbidden(_):
            self.fail("completed attempt was rerun")

        adapters = [(arm, forbidden) for arm, _ in fixture_arms(self.dataset.answers)]
        self.assertEqual(original, run(self.dataset, "regression", self.out, resume=True, adapters=adapters))
        with self.assertRaisesRegex(Invalid, "identity differs"):
            run(self.dataset, "practice", self.out, resume=True)
        with self.assertRaisesRegex(Invalid, "output exists"):
            run(self.dataset, "regression", self.out)

    def test_resume_rejects_changed_checkpoint_contents(self):
        run(self.dataset, "practice", self.out)
        attempt = next(path for path in self.out.glob("*.json") if path.name != "plan.json")
        record = json.loads(attempt.read_text())
        record["elapsed_ms"] += 1
        attempt.write_text(json.dumps(record))
        with self.assertRaisesRegex(Invalid, "content hash mismatch"):
            run(self.dataset, "practice", self.out, resume=True)

    def test_interrupted_grid_only_resumes_unfinished_attempts(self):
        arm = Arm("interrupt", "fixture", "test")
        seen = []
        def interrupt(case):
            if seen:
                raise KeyboardInterrupt
            seen.append(case.id)
            return {"status": "partial", "decision": None, "claims": []}
        with self.assertRaises(KeyboardInterrupt):
            run(self.dataset, "practice", self.out, adapters=[(arm, interrupt)])
        self.assertEqual(len(list(self.out.glob("*.json"))), 2)

        def rest(case):
            self.assertNotIn(case.id, seen)
            return {"status": "no_solution", "decision": None, "claims": []}

        result = run(self.dataset, "practice", self.out, resume=True, adapters=[(arm, rest)])
        self.assertEqual(result["arms"]["interrupt"]["overall"]["planned"], 4)
        self.assertEqual(len(list(self.out.glob("*.json"))), 5)

    def test_adapter_errors_are_terminal_not_missing_cases(self):
        def fails(_):
            raise TimeoutError
        arm = Arm("timeout-arm", "fixture", "test")
        result = run(self.dataset, "practice", self.out, adapters=[(arm, fails)])
        row = result["arms"]["timeout-arm"]["overall"]
        self.assertEqual(row["statuses"]["timeout"], 4)
        self.assertEqual(row["actionable_all"]["denominator"], 4)
        self.assertIsNone(row["verified_claim_precision"]["ratio"])

    def test_cli_entry_point_and_unchanged_legacy_panel(self):
        result = subprocess.run([sys.executable, "-B", str(ROOT / "tools/run_food_eval.py"), "validate"],
                                cwd=self.temp.name, capture_output=True, check=True, text=True)
        self.assertEqual(json.loads(result.stdout)["cases"], 16)
        legacy = legacy_smoke()
        from daily_learning import panel
        self.assertEqual([row["id"] for row in legacy["rows"]], [key for key, _ in panel()])
        self.assertEqual(legacy["planned"], 54)

    def test_dataset_and_harness_are_not_runtime_bundle_inputs(self):
        # The bundler copies the shared src package and one host integration;
        # neither source tree contains evaluation fixtures or evaluator code.
        for path in (ROOT / "src", ROOT / "integrations"):
            self.assertFalse(list(path.rglob("food_eval")))
            self.assertFalse(list(path.rglob("run_food_eval.py")))
        self.assertTrue((ROOT / "evals/food/v1/gold.jsonl").is_file())


if __name__ == "__main__":
    unittest.main()
