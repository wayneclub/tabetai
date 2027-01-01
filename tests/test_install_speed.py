"""Install must stay fast: release bundle, no clone, no needless pip.

Installing once took minutes because the instructions cloned the whole
repository, reinstalled dependencies that were already present, and left
the agent to improvise the steps one tool call at a time. These tests pin
the fast path so it cannot quietly regress. Update verification compiles
only the Python files whose manifest hash changed, with a full compile
whenever that cannot be proven safe.
"""
import hashlib
import json
import os
import tarfile
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class InstallSpeedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.install = (ROOT / "INSTALL.md").read_text(encoding="utf-8")
        cls.workflow = (ROOT / ".github/workflows/release.yml").read_text(
            encoding="utf-8")

    def test_install_never_clones_the_repository(self):
        self.assertNotIn("git clone", self.install)

    def test_install_downloads_the_release_bundle_with_tarball_fallback(self):
        self.assertIn("releases/download/$TAG/tabetai-muse-$TAG.tar.gz",
                      self.install)
        # Releases from before the bundle asset still install.
        self.assertIn("archive/refs/tags/$TAG.tar.gz", self.install)
        self.assertIn("source=not fetched", self.install)

    def test_same_version_reinstall_downloads_nothing(self):
        self.assertIn("already installed and verified; nothing to download",
                      self.install)

    def test_dependencies_are_checked_before_pip_runs(self):
        self.assertIn("if not deps_ok(stage):", self.install)
        self.assertIn('"-m", "pip", "install"', self.install)

    def test_release_workflow_builds_and_attaches_the_bundle(self):
        self.assertIn("tools/build_skill_bundle.py --host muse", self.workflow)
        self.assertIn('tabetai-muse-v$VERSION.tar.gz', self.workflow)
        # Attached to the release, not just built.
        create = self.workflow.index("gh release create")
        attach = self.workflow.index('"$RUNNER_TEMP/tabetai-muse-v$VERSION.tar.gz"',
                                     create)
        self.assertGreater(attach, create)

    def test_bundle_carries_exactly_the_install_files(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "bundle"
            subprocess.run(
                [sys.executable, str(ROOT / "tools/build_skill_bundle.py"),
                 "--host", "muse", str(out)],
                check=True, capture_output=True)
            for rel in ("SKILL.md", "FLOW.md", "DESIGN.md", "VERSION",
                        "LICENSE", "requirements.txt", "bin/tabelog.py",
                        "lib/tabetai", "references", "hooks",
                        "assets/tabi/tabi-inline-v3.gif.b64"):
                self.assertTrue((out / rel).exists(), rel)
            # No repository-only trees ride along.
            for rel in ("site", "tests", "docs", "editorial", ".git"):
                self.assertFalse((out / rel).exists(), rel)
            # The launcher is the shipped file verbatim, never generated.
            self.assertEqual(
                (out / "bin/tabelog.py").read_bytes(),
                (ROOT / "integrations/muse/bin/tabelog.py").read_bytes())

    def build_bundle(self, parent):
        out = Path(parent) / "bundle"
        subprocess.run(
            [sys.executable, str(ROOT / "tools/build_skill_bundle.py"),
             "--host", "muse", str(out)],
            check=True, capture_output=True)
        return out

    def test_bundle_manifest_hashes_every_installed_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = self.build_bundle(d)
            manifest = json.loads(
                (out / "MANIFEST.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["version"],
                             (out / "VERSION").read_text().strip())
            files = manifest["files"]
            self.assertNotIn("MANIFEST.json", files)
            for rel in ("SKILL.md", "bin/tabelog.py", "VERSION"):
                self.assertIn(rel, files)
            self.assertTrue(any(rel.startswith("lib/tabetai/")
                                and rel.endswith(".py") for rel in files))
            for rel, digest in files.items():
                self.assertEqual(
                    hashlib.sha256((out / rel).read_bytes()).hexdigest(),
                    digest, rel)

    def installer_python(self):
        return self.install.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]

    def make_archive(self, bundle, archive):
        with tarfile.open(archive, "w:gz") as tar:
            for path in sorted(bundle.rglob("*")):
                tar.add(path, arcname=path.relative_to(bundle), recursive=False)

    def modern_bundle(self, parent):
        bundle = self.build_bundle(parent)
        (bundle / "VERSION").write_text("2.0.0\n")
        manifest = json.loads((bundle / "MANIFEST.json").read_text())
        manifest["version"] = "2.0.0"
        manifest["files"]["VERSION"] = hashlib.sha256((bundle / "VERSION").read_bytes()).hexdigest()
        (bundle / "MANIFEST.json").write_text(json.dumps(manifest))
        return bundle

    def run_install(self, dst, archive, *, legacy=None, inject=None):
        # Execute the actual embedded copy block. Fake curl supplies only the
        # synthetic local archive; never use network or a real skill path.
        with tempfile.TemporaryDirectory() as t:
            folder = Path(t)
            curl = folder / "curl"
            curl.write_text("#!/bin/sh\ncase \"$4\" in\n  *archive*) src=$LEGACY_ARCHIVE ;;\n  *) src=$FIXTURE_ARCHIVE ;;\nesac\n[ -f \"$src\" ] || exit 22\ncp \"$src\" \"$6\"\n")
            curl.chmod(0o700)
            env = dict(os.environ, PATH=str(folder)+os.pathsep+os.environ["PATH"],
                       FIXTURE_ARCHIVE=str(archive), LEGACY_ARCHIVE=str(legacy or "/nonexistent"),
                       HOME=str(folder), TABETAI_NO_CACHE="1", PYTHONDONTWRITEBYTECODE="1")
            code = self.installer_python()
            if inject:
                code = inject(code)
            return subprocess.run([sys.executable, "-c", code, str(dst), "v2.0.0", "fixture/release", "fixture/archive"],
                                  env=env, capture_output=True, text=True)

    def existing_install(self, parent):
        dst = Path(parent) / "existing"
        dst.mkdir()
        (dst / "VERSION").write_text("1.3.0\n")
        (dst / "SKILL.md").write_text("old skill")
        (dst / "bin").mkdir()
        (dst / "bin/tabelog.py").write_text("old launcher")
        (dst / "favorites.json").write_text("private synthetic user data")
        (dst / "FOOD-TOPOLOGY.json").write_text("retired")
        (dst / "lib").mkdir()
        (dst / "lib/local-extra.txt").write_text("private synthetic dependency data")
        return dst

    def test_valid_update_removes_only_managed_retired_files_and_verifies_db(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bundle = self.modern_bundle(root)
            archive = root / "asset.tar.gz"
            self.make_archive(bundle, archive)
            dst = self.existing_install(root)
            result = self.run_install(dst, archive)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((dst / "VERSION").read_text().strip(), "2.0.0")
            self.assertTrue((dst / "lib/tabetai/knowledge/food.db").is_file())
            self.assertFalse((dst / "FOOD-TOPOLOGY.json").exists())
            self.assertEqual((dst / "favorites.json").read_text(), "private synthetic user data")
            self.assertEqual((dst / "lib/local-extra.txt").read_text(), "private synthetic dependency data")
            # Exact updated installation works with no download on reinstall.
            result = self.run_install(dst, root / "no-archive.tar.gz")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("nothing to download", result.stdout)
            self.assertFalse(list(root.glob(".tabetai-install-*")))

    def test_hash_mismatch_is_not_a_syntax_compile_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bundle = self.modern_bundle(root)
            # Valid syntax, bad bytes: must fail even if --help would work.
            (bundle / "lib/tabetai/knowledge/food.db").write_bytes(b"not SQLite")
            archive = root / "bad.tar.gz"
            self.make_archive(bundle, archive)
            dst = self.existing_install(root)
            result = self.run_install(dst, archive)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("hash mismatch", result.stderr)
            self.assertEqual((dst / "VERSION").read_text(), "1.3.0\n")
            self.assertEqual((dst / "favorites.json").read_text(), "private synthetic user data")

    def test_failed_install_leaves_old_skill_and_existing_backup_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bundle = self.modern_bundle(root)
            archive = root / "asset.tar.gz"
            self.make_archive(bundle, archive)
            dst = self.existing_install(root)
            existing_backup = root / "existing.bak-update"
            existing_backup.mkdir(); (existing_backup / "keep.txt").write_text("do not delete")
            # Fail after all validation but before the final directory rename.
            result = self.run_install(dst, archive, inject=lambda code: code.replace("stage.rename(dst)", "raise OSError('simulated rename failure')"))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("simulated rename failure", result.stderr)
            self.assertEqual((dst / "VERSION").read_text(), "1.3.0\n")
            self.assertEqual((existing_backup / "keep.txt").read_text(), "do not delete")
            self.assertFalse(list(root.glob(".tabetai-install-*")))

    def test_bad_archive_member_and_missing_modern_manifest_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bundle = self.modern_bundle(root)
            dst = self.existing_install(root)
            (bundle / "MANIFEST.json").unlink()
            archive = root / "no-manifest.tar.gz"
            self.make_archive(bundle, archive)
            result = self.run_install(dst, archive)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("missing its manifest", result.stderr)
            with tarfile.open(archive, "w:gz") as tar:
                item=tarfile.TarInfo("../escape")
                item.size=1
                import io
                tar.addfile(item, io.BytesIO(b"x"))
            result = self.run_install(dst, archive)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("unsafe archive", result.stderr)
            self.assertFalse((root / "escape").exists())
            self.assertEqual((dst / "VERSION").read_text(), "1.3.0\n")


    def test_no_downgrade_or_interrupted_backup_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            dst = self.existing_install(root)
            (dst / "VERSION").write_text("3.0.0\n")
            result = self.run_install(dst, root / "unavailable.tar.gz")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("no downgrade", result.stderr)
            self.assertEqual((dst / "VERSION").read_text(), "3.0.0\n")
            previous = root / ".tabetai-install-orphan" / "previous"
            previous.mkdir(parents=True)
            (previous.parent / "destination").write_text(dst.name)
            (previous / "VERSION").write_text("1.3.0\n")
            result = self.run_install(dst, root / "unavailable.tar.gz")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Interrupted update", result.stderr)
            self.assertTrue(previous.is_dir())

    def test_post_switch_verification_failure_restores_original(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bundle = self.modern_bundle(root)
            archive = root / "asset.tar.gz"
            self.make_archive(bundle, archive)
            dst = self.existing_install(root)
            result = self.run_install(dst, archive, inject=lambda code: code.replace(
                "# Check the final path too, before removing the original directory.",
                "raise ValueError('simulated installed verification failure')"))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("simulated installed verification failure", result.stderr)
            self.assertEqual((dst / "VERSION").read_text(), "1.3.0\n")
            self.assertEqual((dst / "favorites.json").read_text(), "private synthetic user data")
            self.assertFalse(list(root.glob(".tabetai-install-*")))


if __name__ == "__main__":
    unittest.main()
