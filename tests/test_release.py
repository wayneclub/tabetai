"""A release moves the unreleased notes under a version, and incomplete notes stop it."""
from datetime import date
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import release  # noqa: E402
from tabetai.application.update_check import NOTICE  # noqa: E402

SUMMARIES = "\n".join(f"Summary ({lang}): text" for lang in NOTICE)
OLD = "## [1.2.3] - 2026-01-01\n\nold notes\n"


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, unreleased, version="1.2.3"):
        (self.root / "VERSION").write_text(version + "\n")
        (self.root / "CHANGELOG.md").write_text(f"# Changelog\n\n## [Unreleased]\n\n{unreleased}\n\n{OLD}")

    def test_the_number_follows_the_kind_of_change(self):
        for kind, expected in (("fix", "1.2.4"), ("feature", "1.3.0"), ("breaking", "2.0.0"), ("current", "1.2.3")):
            self.assertEqual(release.next_version("1.2.3", kind), expected)

    def test_notes_move_under_the_version_and_unreleased_is_empty_again(self):
        self.write(f"<!-- how to write -->\n{SUMMARIES}\n\n### Fixed\n\n- A bug.")
        version, notes = release.prepare(self.root, "fix", "2027-01-02")
        text = (self.root / "CHANGELOG.md").read_text()
        self.assertEqual((version, (self.root / "VERSION").read_text()), ("1.2.4", "1.2.4\n"))
        self.assertEqual(release.section(text, "Unreleased"), "")
        self.assertEqual(release.section(text, "1.2.4"), notes)
        self.assertIn("## [Unreleased]\n\n<!-- how to write -->\n\n## [1.2.4] - 2027-01-02\n", text)
        self.assertTrue(text.endswith(OLD))

    def test_incomplete_notes_change_nothing(self):
        for notes in ("", SUMMARIES, "### Fixed\n\n- A bug.", SUMMARIES.replace("(ko)", "(xx)") + "\n\n### Fixed\n\n- A bug."):
            self.write(notes)
            before = (self.root / "CHANGELOG.md").read_text()
            with self.assertRaises(ValueError):
                release.prepare(self.root, "fix", "2027-01-02")
            self.assertEqual((self.root / "CHANGELOG.md").read_text(), before)
            self.assertEqual((self.root / "VERSION").read_text(), "1.2.3\n")

    def test_the_version_in_this_repository_can_be_released(self):
        version = (ROOT / "VERSION").read_text().strip()
        release.check(release.section((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), version))

    def test_the_unreleased_notes_always_have_every_summary(self):
        notes = release.section((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), "Unreleased")
        if release.CHANGES.search(notes):
            release.check(notes)

    def test_the_commits_decide_the_kind(self):
        for messages, expected in (
            (["docs: a", "Merge branch x", "ci(release): b", ""], None),
            (["docs: a", "perf(x): b"], "fix"),
            (["fix: a", "feat(x): b"], "feature"),
            (["feat: a", "refactor(x)!: b"], "breaking"),
            (["fix: a\n\nWhy.\n\nBREAKING CHANGE: install again"], "breaking"),
        ):
            self.assertEqual(release.kind_of(messages), expected, messages)

    def test_fixes_go_out_daily_and_features_on_tuesday(self):
        monday, tuesday = date(2027, 1, 4), date(2027, 1, 5)

        def git(*args):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(self.root), *args],
                           check=True, capture_output=True)

        def commit(message):
            git("commit", "-q", "--allow-empty", "-m", message)

        def kind(day, scheduled=True):
            return release.automatic(self.root, day, scheduled)[0]

        self.write("### Fixed\n\n- A bug.")
        git("init", "-q", "-b", "main")
        commit("Release v1.2.3")
        self.assertEqual(kind(monday), "current")  # committed, but its publishing failed
        git("tag", "v1.2.3")
        self.assertIsNone(kind(tuesday))
        commit("fix: a bug")
        self.assertEqual(kind(monday), "fix")
        commit("feat: more")
        self.assertEqual((kind(monday), kind(monday, False), kind(tuesday)), (None, "feature", "feature"))
        self.write("")
        self.assertIsNone(kind(tuesday))
        self.write("### Fixed\n\n- A bug.")
        commit("feat!: other files")
        with self.assertRaises(ValueError):
            kind(tuesday)

    def test_the_install_takes_the_newest_release_and_not_main(self):
        lines = (ROOT / "INSTALL.md").read_text(encoding="utf-8").split("```sh\n")[1].splitlines()
        pick = "\n".join(line for line in lines if line.startswith(("tag=", "git -C")))
        self.assertIn("checkout", pick)
        repo = self.root / "repo"

        def git(*args):
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(repo), *args],
                                  check=True, capture_output=True, text=True).stdout.strip()

        def installed():
            subprocess.run(["bash", "-ec", re.sub(r"/tmp/tabetai-src", str(repo), pick)], check=True, capture_output=True)
            return git("log", "-1", "--format=%s")

        repo.mkdir()
        git("init", "-q", "-b", "main")
        git("commit", "-q", "--allow-empty", "-m", "before any release")
        self.assertEqual(installed(), "before any release")
        for tag in ("v1.9.0", "v1.10.0"):
            git("commit", "-q", "--allow-empty", "-m", tag)
            git("tag", tag)
        git("commit", "-q", "--allow-empty", "-m", "not released")
        self.assertEqual(installed(), "v1.10.0")


if __name__ == "__main__":
    unittest.main()
