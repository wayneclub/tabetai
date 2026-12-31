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
        self.assertIn("--wildcards", self.install)

    def test_same_version_reinstall_downloads_nothing(self):
        self.assertIn("already installed and verified; nothing to download",
                      self.install)

    def test_dependencies_are_checked_before_pip_runs(self):
        check = self.install.index("deps_ok()")
        pip = self.install.index("python3 -m pip install")
        self.assertLess(check, pip)
        self.assertIn("if ! deps_ok; then", self.install)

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

    def verify_functions(self):
        start = self.install.index("verify() {")
        end = self.install.index('if [ -f "$DST/VERSION" ]')
        return self.install[start:end]

    def run_verify_update(self, dst, bak):
        script = (f'DST="{dst}"\nBAK="{bak}"\n'
                  + self.verify_functions() + "\nverify_update\n")
        return subprocess.run(["sh", "-c", script],
                              capture_output=True, text=True)

    def test_update_compiles_only_changed_python_files(self):
        with tempfile.TemporaryDirectory() as d:
            bundle = self.build_bundle(d)
            dst, bak = Path(d) / "dst", Path(d) / "bak"
            shutil.copytree(bundle, dst)
            shutil.copytree(bundle, bak)
            # A syntax error in an unchanged file is not recompiled: its
            # hash still matches both manifests, so verification passes.
            leaf = next(p for p in sorted(
                (dst / "lib/tabetai").rglob("*.py"))
                if p.name not in ("__init__.py", "__main__.py"))
            rel = leaf.relative_to(dst).as_posix()
            leaf.write_text("def broken(:\n", encoding="utf-8")
            digest = hashlib.sha256(leaf.read_bytes()).hexdigest()
            for root in (dst, bak):
                manifest = json.loads(
                    (root / "MANIFEST.json").read_text(encoding="utf-8"))
                manifest["files"][rel] = digest
                (root / "MANIFEST.json").write_text(
                    json.dumps(manifest), encoding="utf-8")
            self.assertEqual(self.run_verify_update(dst, bak).returncode, 0)
            # The same error counts as changed against the old manifest,
            # so it is compiled and verification fails.
            old = json.loads(
                (bak / "MANIFEST.json").read_text(encoding="utf-8"))
            old["files"][rel] = "0" * 64
            (bak / "MANIFEST.json").write_text(
                json.dumps(old), encoding="utf-8")
            self.assertNotEqual(
                self.run_verify_update(dst, bak).returncode, 0)

    def test_update_falls_back_to_full_compile_without_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            bundle = self.build_bundle(d)
            dst, bak = Path(d) / "dst", Path(d) / "bak"
            shutil.copytree(bundle, dst)
            shutil.copytree(bundle, bak)
            leaf = next(p for p in sorted(
                (dst / "lib/tabetai").rglob("*.py"))
                if p.name not in ("__init__.py", "__main__.py"))
            leaf.write_text("def broken(:\n", encoding="utf-8")
            # Old install without a manifest: full compile catches it.
            (bak / "MANIFEST.json").unlink()
            self.assertNotEqual(
                self.run_verify_update(dst, bak).returncode, 0)
            # A manifest that does not match the copied files: full too.
            shutil.copy2(dst / "MANIFEST.json", bak / "MANIFEST.json")
            self.assertNotEqual(
                self.run_verify_update(dst, bak).returncode, 0)

    def test_failed_update_verification_restores_the_backup(self):
        self.assertIn(
            "if ! verify_update || ! deps_ok; then restore; exit 1; fi",
            self.install)
        start = self.install.index("restore() {")
        end = self.install.index("\n  }", start) + len("\n  }")
        with tempfile.TemporaryDirectory() as d:
            dst, bak = Path(d) / "dst", Path(d) / "bak"
            dst.mkdir(); bak.mkdir()
            (dst / "VERSION").write_text("9.9.9")
            (bak / "VERSION").write_text("1.3.0")
            script = (f'DST="{dst}"\nBAK="{bak}"\n'
                      + self.install[start:end] + "\nrestore\n")
            subprocess.run(["sh", "-c", script], check=True,
                           capture_output=True)
            self.assertEqual((dst / "VERSION").read_text(), "1.3.0")
            self.assertFalse(bak.exists())

    def test_install_block_removes_stale_manifest_before_copying(self):
        # A source-tarball install carries no manifest; a stale one from
        # the previous install must not survive and fake "unchanged".
        self.assertIn('"$DST/MANIFEST.json"', self.install)
        self.assertIn("verify_update", self.install)


if __name__ == "__main__":
    unittest.main()
