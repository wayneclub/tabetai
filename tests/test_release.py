"""A release moves the unreleased notes under a version, and incomplete notes stop it."""
from contextlib import redirect_stderr
from datetime import date
from io import StringIO
from pathlib import Path
import os
import re
import shutil
import textwrap
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import release  # noqa: E402
from tabetai.application.update_check import NOTICE, parse_highlights, parse_summaries, select_highlights  # noqa: E402

SUMMARIES = "\n".join(f"Summary ({lang}): text" for lang in NOTICE)
MONDAY, TUESDAY = date(2027, 1, 4), date(2027, 1, 5)
OLD = "## [1.2.3] - 2026-01-01\n\nold notes\n"


def workflow_step(workflow, name, following):
    block = workflow.split(f"      - name: {name}\n", 1)[1].split(f"      - name: {following}\n", 1)[0]
    return textwrap.dedent(block.split("        run: |\n", 1)[1])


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

    def test_release_page_is_english_and_raw_body_preserves_all_locales(self):
        summaries = "\n".join(f"Summary ({lang}): summary-{lang}" for lang in NOTICE)
        fixed = "\n".join(f"Fixed ({lang}): repair-{lang}; follow-up-{lang}" for lang in NOTICE)
        new = "\n".join(f"New ({lang}): feature-{lang}" for lang in NOTICE)
        notes = f"{summaries}\n{fixed}\n{new}\nImportance: important\n\n### Fixed\n\n- Exact English details.\n  Continuation."
        body = release.format_release_notes(notes)
        visible = re.sub(r"<!--.*?-->", "", body, flags=re.S).strip()
        self.assertEqual(visible, "Summary (en): summary-en\nFixed (en): repair-en; follow-up-en\n"
                         "New (en): feature-en\nImportance: important\n\n### Fixed\n\n"
                         "- Exact English details.\n  Continuation.")
        self.assertEqual(body.count("<!-- tabetai-update-locales-v1"), 1)
        self.assertEqual(parse_summaries(body), parse_summaries(notes))
        self.assertEqual(parse_highlights(body), parse_highlights(notes))
        self.assertEqual(set(parse_summaries(body)), set(NOTICE))
        original = {"summaries": parse_summaries(notes), **parse_highlights(notes)}
        published = {"summaries": parse_summaries(body), **parse_highlights(body)}
        for lang in NOTICE:
            self.assertEqual(select_highlights(published, lang), select_highlights(original, lang))

    def test_summary_only_release_preserves_legacy_update_fallback(self):
        body = release.format_release_notes(f"{SUMMARIES}\n\n### Fixed\n\n- A bug.")
        self.assertEqual(parse_summaries(body), parse_summaries(SUMMARIES))
        self.assertEqual(parse_highlights(body), {"fixed": {}, "new": {}, "importance": None})
        self.assertIn("Summary (en): text", body.split("<!--", 1)[0])

    def test_unsafe_localized_comments_fail_before_preparing_files(self):
        for delimiter in ("-->", "--!>", "<!--"):
            notes = f"{SUMMARIES}\nFixed (ko): words {delimiter} after\n\n### Fixed\n\n- A bug."
            self.write(notes)
            before = (self.root / "CHANGELOG.md").read_bytes()
            with self.assertRaisesRegex(ValueError, "HTML comment delimiter"):
                release.prepare(self.root, "fix", "2027-01-02")
            self.assertEqual((self.root / "CHANGELOG.md").read_bytes(), before)
            self.assertEqual((self.root / "VERSION").read_text(), "1.2.3\n")

    def test_normal_workflow_writes_formatted_body_but_keeps_canonical_notes(self):
        (self.root / "tools").mkdir()
        shutil.copy2(ROOT / "tools/release.py", self.root / "tools/release.py")
        notes = f"{SUMMARIES}\nNew (zh-TW): 新功能\nNew (en): new feature\n\n### Added\n\n- A feature."
        self.write(notes)
        # Execute the exact workflow's prepare shell step with a local fake
        # GitHub CLI; it reports the new version is not already published.
        fake = self.root / "gh"
        fake.write_text("#!/bin/sh\nexit 1\n")
        fake.chmod(0o700)
        output = self.root / "notes.md"
        target = self.root / "recovery-target"
        github_output = self.root / "github-output"
        env = {**os.environ,
               "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
               "PYTHONPATH": str(ROOT / "src") + os.pathsep + os.environ.get("PYTHONPATH", ""),
               "KIND": "feature", "SCHEDULED": "", "RUNNER_TEMP": str(self.root),
               "GITHUB_OUTPUT": str(github_output), "GITHUB_STEP_SUMMARY": str(self.root / "summary")}
        workflow = (ROOT / ".github/workflows/release.yml").read_text()
        result = subprocess.run(["sh", "-ec", workflow_step(workflow, "Write the version and its notes",
                                                          "Install the dependencies")],
                                cwd=self.root, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(github_output.read_text(), "version=1.3.0\nrecovery=\n")
        self.assertEqual(target.read_text(), "\n")
        self.assertEqual((self.root / "VERSION").read_text(), "1.3.0\n")
        self.assertEqual(release.section((self.root / "CHANGELOG.md").read_text(), "1.3.0"), notes)
        self.assertEqual(output.read_text().strip(), release.format_release_notes(notes))
        self.assertEqual(parse_highlights(output.read_text()), parse_highlights(notes))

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
            (["revert: feat(x): b"], "fix"),
            (['Revert "feat(x): b"'], "fix"),
        ):
            self.assertEqual(release.kind_of(messages), expected, messages)

    def history(self):
        """A repository released as v1.2.3. Returns how to run git, how to commit, and what is due on a day."""
        def git(*args):
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(self.root), *args],
                                  check=True, capture_output=True, text=True).stdout.strip()

        def commit(message, path="src/a.py"):
            file = self.root / path
            file.parent.mkdir(exist_ok=True)
            file.write_text((file.read_text() if file.exists() else "") + message)
            git("add", "-A")
            git("commit", "-q", "-m", message)
            return git("rev-parse", "HEAD")

        def due(day=TUESDAY, scheduled=True):
            return release.automatic(self.root, day, scheduled)[0]

        self.write("### Fixed\n\n- A bug.")
        git("init", "-q", "-b", "main")
        commit("Release v1.2.3")
        git("tag", "v1.2.3")
        return git, commit, due

    def test_fixes_go_out_daily_and_features_on_tuesday(self):
        _, commit, due = self.history()
        self.assertIsNone(due())
        commit("fix: a bug")
        self.assertEqual(due(MONDAY), "fix")
        commit("feat: more")
        self.assertEqual((due(MONDAY), due(MONDAY, False), due()), (None, "feature", "feature"))
        commit("feat!: other files")
        with self.assertRaises(ValueError):
            due()

    def test_a_change_that_an_install_does_not_get_releases_nothing(self):
        _, commit, due = self.history()
        commit("feat(site): a new page", "site/index.html")
        self.assertIsNone(due())
        commit("fix: a bug", "requirements.txt")
        self.assertEqual(due(MONDAY), "fix")

    def test_a_change_without_a_note_is_reported_when_it_is_due(self):
        _, commit, due = self.history()
        self.write("")
        commit("feat: more")
        self.assertIsNone(due(MONDAY))
        with self.assertRaisesRegex(ValueError, "feat: more"):
            due()

    def test_a_change_undone_before_its_release_does_not_count(self):
        git, commit, due = self.history()
        undone = commit("feat: more")
        commit(f"revert: feat: more\n\nThis reverts commit {undone}.")
        self.assertIsNone(due())
        commit(f"revert: old\n\nThis reverts commit {git('rev-parse', 'v1.2.3')}.")
        self.assertEqual(due(MONDAY), "fix")

    def test_forgotten_notes_and_old_summaries_are_named(self):
        _, commit, due = self.history()

        def doubts():
            with redirect_stderr(StringIO()) as said:
                due(MONDAY)
            return said.getvalue()

        self.write(f"{SUMMARIES}\n\n### Fixed\n\n- A bug.")
        commit("fix: a bug")
        self.assertEqual(doubts(), "")
        commit("fix: forgotten")
        self.assertIn("fix: forgotten", doubts())
        self.assertNotIn("Summary", doubts())
        self.write(f"{SUMMARIES}\n\n### Fixed\n\n- A bug.\n- Another.")
        commit("fix: another")
        self.assertIn("Summary", doubts())
        self.write(f"{SUMMARIES.replace('text', 'both')}\n\n### Fixed\n\n- A bug.\n- Another.")
        commit("docs(changelog): summaries")
        self.assertNotIn("Summary", doubts())

    def test_a_release_that_was_not_published_is_published_as_it_was_prepared(self):
        # Include the real CLI in this disposable synthetic Git checkout.
        (self.root / "tools").mkdir()
        shutil.copy2(ROOT / "tools/release.py", self.root / "tools/release.py")
        git, commit, due = self.history()
        self.write(f"{SUMMARIES}\n\n### Fixed\n\n- Prepared notes.")
        commit("fix: prepared fixture")
        version, prepared_notes = release.prepare(self.root, "fix", "2027-01-02")
        self.assertEqual(version, "1.2.4")
        prepared = commit("Release v1.2.4")
        prepared_bytes = (self.root / "src/a.py").read_bytes()
        # A later commit may even edit the historical notes; its code and text
        # must not silently ride along in the recovered release bundle.
        later = commit("feat: later unreleased source")
        text = (self.root / "CHANGELOG.md").read_text().replace("Prepared notes.", "Later edited notes.")
        (self.root / "CHANGELOG.md").write_text(text)
        later = commit("docs: later edit")
        self.assertEqual(due(MONDAY), "current")
        self.assertEqual(release.prepared_release(self.root, version), (prepared, prepared_notes))

        # Exercise the actual GitHub workflow's two shell steps. The remote is
        # a local bare test fixture; fake gh only reports an unpublished tag.
        workflow = (ROOT / ".github/workflows/release.yml").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            remote = run / "remote.git"
            subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
            git("remote", "add", "origin", str(remote))
            git("push", "-q", "origin", "main")
            fake = run / "gh"
            fake.write_text("#!/bin/sh\nexit 1\n")
            fake.chmod(0o700)
            output = run / "github-output"
            env = {**os.environ, "PATH": str(run)+os.pathsep+os.environ["PATH"],
                   "PYTHONPATH": str(ROOT / "src")+os.pathsep+os.environ.get("PYTHONPATH", ""),
                   "KIND":"auto", "SCHEDULED":"", "RUNNER_TEMP":str(run),
                   "GITHUB_OUTPUT":str(output), "GITHUB_STEP_SUMMARY":str(run / "summary")}
            result = subprocess.run(["sh", "-ec", workflow_step(workflow, "Write the version and its notes", "Install the dependencies")],
                                    cwd=self.root, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(git("rev-parse", "HEAD"), prepared)
            self.assertEqual((self.root / "src/a.py").read_bytes(), prepared_bytes)
            self.assertEqual((run / "notes.md").read_text().strip(), release.format_release_notes(prepared_notes))
            self.assertEqual(parse_summaries((run / "notes.md").read_text()), parse_summaries(prepared_notes))
            self.assertIn("recovery="+prepared, output.read_text())
            result = subprocess.run(["sh", "-ec", workflow_step(workflow, "Commit the version", "Publish")], cwd=self.root,
                                    env={**env,"VERSION":version,"RECOVERY":prepared}, text=True,capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("target="+prepared, output.read_text())
            self.assertIn("pushed=true", output.read_text())
            self.assertEqual(git("ls-remote", "origin", "refs/heads/main").split()[0], later)
            self.assertIn('--target "$TARGET"', workflow)
            self.assertIn('TARGET: ${{ steps.commit.outputs.target }}', workflow)

    def test_recovery_rejects_a_mismatched_version_commit(self):
        self.history()
        with self.assertRaisesRegex(ValueError, "does not match VERSION"):
            release.prepared_release(self.root, "9.9.9")

    def test_the_install_takes_the_newest_release_and_not_main(self):
        install = (ROOT / "INSTALL.md").read_text(encoding="utf-8")
        # The newest release is asked from GitHub, and both downloads are
        # pinned to that tag: the install bundle, or the same release's
        # source tarball for releases from before the bundle. The tag
        # comes from the releases/latest redirect, never the API, whose
        # shared unauthenticated quota once failed a real install.
        self.assertIn("github.com/wayneclub/tabetai/releases/latest", install)
        self.assertNotIn("api.github.com/repos/wayneclub/tabetai/releases/latest",
                         install)
        self.assertIn("releases/download/$TAG/tabetai-muse-$TAG.tar.gz", install)
        self.assertIn("archive/refs/tags/$TAG.tar.gz", install)
        self.assertNotIn("git clone", install)
        self.assertNotIn("archive/refs/heads/main", install)


if __name__ == "__main__":
    unittest.main()
