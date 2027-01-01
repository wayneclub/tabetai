"""One SQLite authoring command: selected checkout, explicit writes, new-only preview."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import food_knowledge as command


class FoodKnowledgeCommandTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.checkout = self.work / "checkout"
        self.checkout.mkdir()
        self.out = self.work / "artifact"
        self.inputs = SimpleNamespace(source_digest="a" * 64, source_hashes={"manifest.json": "b" * 64},
                                      draft_paths=("one",), regional_paths=("one",), shard_paths=("one",),
                                      reference_paths=("one",))
        self.planned = {name: b"fixture" for name in command.ASSET_PATHS}

    def run_command(self, *args):
        with redirect_stdout(StringIO()) as output:
            code = command.main(["--checkout", str(self.checkout), *args])
        return code, json.loads(output.getvalue())

    def preview(self):
        database = b"SQLite format 3\x00" + bytes(range(256))
        manifest = {"channel": "local_preview", "sequence": 5, "revision": 8,
                    "authoring_revision": "sha256:" + self.inputs.source_digest,
                    "db": {"key": "food.db", "size": len(database), "sha256": sha256(database).hexdigest(),
                           "semantic_sha256": "d" * 64}}
        return {**self.planned, command.DB_PATH: database,
                command.MANIFEST_PATH: json.dumps(manifest).encode()}

    def test_inventory_is_read_only_and_depends_on_selected_registry(self):
        with patch.object(command, "load_authoring", return_value=self.inputs) as load, \
                patch.object(command, "compile_database") as compile, patch.object(command, "write_assets") as write:
            code, result = self.run_command("inventory")
        self.assertEqual(code, 0)
        self.assertEqual(result["source_digest"], self.inputs.source_digest)
        load.assert_called_once_with(self.checkout.resolve())
        compile.assert_not_called()
        write.assert_not_called()

    def test_check_and_default_sync_report_drift_without_writes(self):
        with patch.object(command, "load_authoring", return_value=self.inputs), \
                patch.object(command, "compile_database", return_value=self.planned) as compile, \
                patch.object(command, "check_database", return_value=[command.DB_PATH]), \
                patch.object(command, "snapshot_assets") as snapshot, patch.object(command, "write_assets") as write:
            for operation in ("check", "sync"):
                code, result = self.run_command(operation)
                self.assertEqual((code, result["status"], result["mismatches"]), (1, "drift", [command.DB_PATH]))
        self.assertEqual(compile.call_count, 2)
        snapshot.assert_not_called()
        write.assert_not_called()

    def test_explicit_sync_fences_before_compile_and_passes_selected_inputs(self):
        order = []
        def snapshot(checkout):
            order.append("snapshot")
            self.assertEqual(checkout, self.checkout.resolve())
            return {name: None for name in self.planned}
        def compile(checkout, *, inputs):
            order.append("compile")
            self.assertIs(inputs, self.inputs)
            return self.planned
        def write(checkout, planned, *, expected_input_digest, input_digest, expected_outputs):
            order.append("write")
            self.assertEqual(checkout, self.checkout.resolve())
            self.assertEqual(planned, self.planned)
            self.assertEqual(expected_outputs, {name: None for name in self.planned})
            self.assertEqual(expected_input_digest, input_digest(checkout))
            return tuple(planned)
        with patch.object(command, "load_authoring", return_value=self.inputs), \
                patch.object(command, "snapshot_assets", side_effect=snapshot), \
                patch.object(command, "compile_database", side_effect=compile), \
                patch.object(command, "check_database", return_value=[command.DB_PATH]), \
                patch.object(command, "write_assets", side_effect=write):
            code, result = self.run_command("sync", "--write")
        self.assertEqual((code, result["updated"], order), (0, list(self.planned), ["snapshot", "compile", "write"]))

    def test_semantically_current_sqlite_producer_does_not_rewrite_bytes(self):
        with patch.object(command, "load_authoring", return_value=self.inputs), \
                patch.object(command, "snapshot_assets", return_value={name: "digest" for name in self.planned}), \
                patch.object(command, "compile_database", return_value=self.planned), \
                patch.object(command, "check_database", return_value=[]), patch.object(command, "write_assets") as write:
            code, result = self.run_command("sync", "--write")
        self.assertEqual((code, result["updated"]), (0, []))
        write.assert_not_called()

    def test_invalid_compilation_or_draft_never_writes(self):
        with patch.object(command, "load_authoring", return_value=self.inputs), \
                patch.object(command, "compile_database", side_effect=ValueError("invalid source")), \
                patch.object(command, "snapshot_assets", return_value={}), \
                patch.object(command, "write_assets") as write, \
                patch.object(command, "build_draft", return_value={"valid": False, "errors": ["draft issue"]}):
            code, result = self.run_command("sync", "--write")
            self.assertEqual((code, result["status"]), (1, "invalid"))
            code, result = self.run_command("build-draft", "--out", str(self.out), "--as-of", "2027-01-01T00:00:00Z")
            self.assertEqual((code, result["status"]), (1, "invalid_draft"))
        write.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_build_draft_stages_then_rechecks_source_before_new_output(self):
        def build(out, *, as_of, checkout):
            self.assertNotEqual(out, self.out)
            self.assertEqual(checkout, self.checkout.resolve())
            out.mkdir()
            (out / "manifest.json").write_text("fixture")
            return {"valid": True, "counts": {"entity": 2}, "errors": [], "warnings": ["draft"]}
        with patch.object(command, "load_authoring", return_value=self.inputs), \
                patch.object(command, "build_draft", side_effect=build), patch.object(command, "compile_database") as compile:
            code, result = self.run_command("build-draft", "--out", str(self.out), "--as-of", "2027-01-01T00:00:00Z")
        self.assertEqual((code, result["status"], result["result"]["warnings"]), (0, "quarantine", 1))
        self.assertEqual((self.out / "manifest.json").read_text(), "fixture")
        compile.assert_not_called()

    def test_preview_contains_database_and_manifest_only_from_selected_source(self):
        preview = self.preview()
        with patch.object(command, "load_authoring", return_value=self.inputs), \
                patch.object(command, "compile_database", return_value=preview) as compile, \
                patch.object(command, "write_assets") as write, patch.object(command, "check_database") as check:
            code, result = self.run_command("build-db", "--out", str(self.out), "--sequence", "5", "--as-of", "2027-01-01T00:00:00Z")
        self.assertEqual((code, result["status"]), (0, "local_preview"))
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["food-manifest.json", "food.db"])
        self.assertEqual((self.out / "food.db").read_bytes(), preview[command.DB_PATH])
        compile.assert_called_once_with(self.checkout.resolve(), channel="local_preview", sequence=5,
                                        built_at="2027-01-01T00:00:00Z", inputs=self.inputs)
        write.assert_not_called()
        check.assert_not_called()

    def test_preview_never_overwrites_or_delivers_if_inputs_changed_or_manifest_bad(self):
        newer = SimpleNamespace(source_digest="c" * 64)
        self.out.mkdir()
        sentinel = self.out / "do-not-touch"
        sentinel.write_text("original")
        args = ("--sequence", "5", "--as-of", "2027-01-01T00:00:00Z")
        with patch.object(command, "load_authoring", side_effect=[self.inputs, self.inputs, self.inputs, newer]), \
                patch.object(command, "compile_database", return_value=self.preview()) as compile:
            code, _ = self.run_command("build-db", "--out", str(self.out), *args)
            self.assertEqual(code, 1)
            self.assertEqual(sentinel.read_text(), "original")
            code, _ = self.run_command("build-db", "--out", str(self.checkout / "generated"), *args)
            self.assertEqual(code, 1)
            fresh = self.work / "fresh"
            code, _ = self.run_command("build-db", "--out", str(fresh), *args)
            self.assertEqual(code, 1)
            self.assertFalse(fresh.exists())
        compile.assert_called_once()
        bad = self.preview(); bad[command.DB_PATH] = b"corrupt"
        with patch.object(command, "load_authoring", return_value=self.inputs), \
                patch.object(command, "compile_database", return_value=bad):
            code, _ = self.run_command("build-db", "--out", str(fresh), *args)
        self.assertEqual(code, 1)
        self.assertFalse(fresh.exists())


if __name__ == "__main__":
    unittest.main()
