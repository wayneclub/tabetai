import tempfile
import unittest
from pathlib import Path

from tabetai.application.update_check import NOTICE, OPTION, check_update, notice_html

DAY = 24 * 3600


class UpdateCheckTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.version = root / "VERSION"
        self.state = root / "state.json"
        self.fetches = 0

    def tearDown(self):
        self.dir.cleanup()

    def fetch(self, sha):
        def run():
            self.fetches += 1
            return sha
        return run

    def check(self, now, sha="b" * 40, lang="zh-TW"):
        return check_update(lang, now=now, fetch=self.fetch(sha),
                            version_file=self.version, state_file=self.state)

    def test_newer_version_reminds_with_notice_and_approval_option(self):
        self.version.write_text("a" * 40)
        result = self.check(now=1_000_000)
        self.assertTrue(result["update_available"])
        self.assertTrue(result["remind"])
        self.assertEqual(result["notice"], NOTICE["zh-TW"])
        self.assertIn("批准", result["option"])
        self.assertIn("INSTALL.md", result["option"])

    def test_same_version_never_reminds(self):
        self.version.write_text("b" * 40)
        result = self.check(now=1_000_000)
        self.assertFalse(result["update_available"])
        self.assertFalse(result["remind"])
        self.assertIsNone(result["notice"])
        self.assertIsNone(result["option"])

    def test_check_throttled_to_once_a_day(self):
        self.version.write_text("a" * 40)
        self.check(now=1_000_000)
        self.check(now=1_000_000 + 3600)
        self.assertEqual(self.fetches, 1)
        self.check(now=1_000_000 + DAY + 1)
        self.assertEqual(self.fetches, 2)

    def test_reminder_cools_down_for_days(self):
        self.version.write_text("a" * 40)
        self.assertTrue(self.check(now=1_000_000)["remind"])
        self.assertFalse(self.check(now=1_000_000 + DAY + 1)["remind"])
        self.assertTrue(self.check(now=1_000_000 + 3 * DAY + 1)["remind"])

    def test_missing_marker_reminds_weekly_not_daily(self):
        self.assertTrue(self.check(now=1_000_000)["remind"])
        self.assertFalse(self.check(now=1_000_000 + 3 * DAY + 1)["remind"])
        self.assertTrue(self.check(now=1_000_000 + 7 * DAY + 1)["remind"])

    def test_failed_check_is_silent_and_retries_later(self):
        self.version.write_text("a" * 40)
        result = self.check(now=1_000_000, sha=None)
        self.assertFalse(result["update_available"])
        self.assertFalse(result["remind"])
        # A failure does not burn the whole day: retry after hours, not at once.
        self.check(now=1_000_000 + 3600, sha=None)
        self.assertEqual(self.fetches, 1)
        self.assertTrue(self.check(now=1_000_000 + 6 * 3600 + 1)["remind"])

    def test_fetch_exception_is_silent(self):
        def boom():
            raise OSError("network down")
        result = check_update("en", now=1_000_000, fetch=boom,
                              version_file=self.version, state_file=self.state)
        self.assertFalse(result["remind"])

    def test_all_languages_have_notice_and_option(self):
        for lang in ("zh-TW", "zh-CN", "en", "ja", "ko"):
            self.assertIn("Tabi", NOTICE[lang])
            self.assertIn("INSTALL.md", OPTION[lang])
            self.assertIn(NOTICE[lang], notice_html(lang))


if __name__ == "__main__":
    unittest.main()
