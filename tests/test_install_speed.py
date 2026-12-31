"""Install must stay fast: release bundle, no clone, no needless pip.

Installing once took minutes because the instructions cloned the whole
repository, reinstalled dependencies that were already present, and left
the agent to improvise the steps one tool call at a time. These tests pin
the fast path so it cannot quietly regress.
"""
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


if __name__ == "__main__":
    unittest.main()
