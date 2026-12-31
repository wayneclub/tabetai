import tempfile
import unittest
from pathlib import Path

from tabetai.application.update_check import (
    LATER, NOTICE, OPTION, PROACTIVE, check_update, notice_html,
    parse_summaries, parse_version, proactive_status, set_proactive,
)

DAY = 24 * 3600
ROOT = Path(__file__).resolve().parents[1]
SUMMARIES = {"zh-TW": "新增韓國支援。", "en": "Adds Korea support."}


def release(version="v1.1.0", summaries=None):
    return {"version": version, "summaries": SUMMARIES if summaries is None else summaries}


class UpdateCheckTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.version = root / "VERSION"
        self.state = root / "state.json"
        self.fetches = 0

    def tearDown(self):
        self.dir.cleanup()

    def fetch(self, result):
        def run():
            self.fetches += 1
            return result
        return run

    def check(self, now, result=None, lang="zh-TW"):
        if result is None:
            result = release()
        return check_update(lang, now=now, fetch=self.fetch(result),
                            version_file=self.version, state_file=self.state)

    def test_newer_release_reminds_with_version_summary_and_option(self):
        self.version.write_text("1.0.0")
        result = self.check(now=1_000_000)
        self.assertTrue(result["update_available"])
        self.assertTrue(result["remind"])
        self.assertEqual(result["current"], "v1.0.0")
        self.assertEqual(result["latest"], "v1.1.0")
        self.assertIn("v1.1.0", result["notice"])
        self.assertIn("新增韓國支援。", result["notice"])
        self.assertIn("批准", result["option"])
        self.assertIn("INSTALL.md", result["option"])
        self.assertIn("要現在更新嗎", result["notice"])
        self.assertEqual(result["later_option"], LATER["zh-TW"])

    def test_same_or_older_release_never_reminds(self):
        self.version.write_text("1.1.0")
        self.assertFalse(self.check(now=1_000_000)["remind"])
        self.version.write_text("2.0.0")
        result = self.check(now=1_000_000 + DAY + 1)
        self.assertFalse(result["update_available"])
        self.assertFalse(result["remind"])

    def test_unknown_version_reminds_on_weekly_cooldown(self):
        # Pre-semver installs carry a commit SHA (or nothing) in VERSION.
        self.version.write_text("a" * 40)
        self.assertTrue(self.check(now=1_000_000)["remind"])
        self.assertFalse(self.check(now=1_000_000 + 3 * DAY + 1)["remind"])
        self.assertTrue(self.check(now=1_000_000 + 7 * DAY + 1)["remind"])

    def test_known_version_cooldown_is_three_days(self):
        self.version.write_text("1.0.0")
        self.assertTrue(self.check(now=1_000_000)["remind"])
        self.assertFalse(self.check(now=1_000_000 + DAY + 1)["remind"])
        self.assertTrue(self.check(now=1_000_000 + 3 * DAY + 1)["remind"])

    def test_failed_check_is_silent_and_retries_later(self):
        self.version.write_text("1.0.0")
        result = check_update("zh-TW", now=1_000_000, fetch=self.fetch(None),
                              version_file=self.version, state_file=self.state)
        self.assertFalse(result["update_available"])
        self.assertFalse(result["remind"])
        self.check(now=1_000_000 + 3600, result=None)
        self.assertEqual(self.fetches, 1)

    def test_fetch_exception_is_silent(self):
        def boom():
            raise OSError("network down")
        result = check_update("en", now=1_000_000, fetch=boom,
                              version_file=self.version, state_file=self.state)
        self.assertFalse(result["remind"])

    def test_all_languages_have_notice_and_option(self):
        for lang in ("zh-TW", "zh-CN", "en", "ja", "ko"):
            self.assertIn("{version}", NOTICE[lang])
            self.assertIn("INSTALL.md", OPTION[lang])
            self.assertTrue(LATER[lang])
            self.assertTrue(PROACTIVE[lang])
            html = notice_html(lang, "v1.1.0", "summary text")
            self.assertIn("v1.1.0", html)
            self.assertIn("summary text", html)

    def test_parse_version_and_summaries(self):
        self.assertEqual(parse_version("v1.2.3"), (1, 2, 3))
        self.assertEqual(parse_version("1.2.3\n"), (1, 2, 3))
        self.assertIsNone(parse_version("a" * 40))
        self.assertIsNone(parse_version("v1.2"))
        body = "Highlights\nSummary (zh-TW): 新增韓國支援。\nSummary (en): Adds Korea.\n"
        self.assertEqual(parse_summaries(body),
                         {"zh-TW": "新增韓國支援。", "en": "Adds Korea."})
        self.assertEqual(parse_summaries(None), {})


    def test_proactive_notice_until_choice_recorded(self):
        # Installs predating the default have no record: the reminder
        # carries the proactive line and flags the host to create the hook.
        self.version.write_text("1.0.0")
        result = self.check(now=1_000_000)
        self.assertTrue(result["proactive_notice"])
        self.assertIn(PROACTIVE["zh-TW"], result["notice"])
        set_proactive(True, state_file=self.state)
        self.assertEqual(proactive_status(state_file=self.state),
                         {"proactive_notices": "on"})
        result = self.check(now=1_000_000 + 3 * DAY + 1)
        self.assertTrue(result["remind"])
        self.assertFalse(result["proactive_notice"])
        self.assertNotIn(PROACTIVE["zh-TW"], result["notice"])

    def test_proactive_off_is_never_reasked(self):
        self.version.write_text("1.0.0")
        set_proactive(False, state_file=self.state)
        result = self.check(now=1_000_000)
        self.assertTrue(result["remind"])
        self.assertFalse(result["proactive_notice"])
        self.assertEqual(proactive_status(state_file=self.state),
                         {"proactive_notices": "off"})


class ReleaseAssetsTest(unittest.TestCase):
    def test_repo_version_changelog_and_hook_template(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertIsNotNone(parse_version(version))
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"[{version}]", changelog)
        hook = (ROOT / "integrations/muse/hooks/tabetai-update-check.sh").read_text(
            encoding="utf-8")
        self.assertIn("releases/latest", hook)
        self.assertIn("silent", hook)
        self.assertIn("wake", hook)
        install = (ROOT / "INSTALL.md").read_text(encoding="utf-8")
        self.assertIn("Proactive update notices (on by default)", install)
        self.assertNotIn("opt-in", install)
        self.assertIn("hooks/tabetai-update-check.sh", install)


if __name__ == "__main__":
    unittest.main()
