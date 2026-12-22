"""Auto session-sync flow: check login, ask only if logged out, then sync."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.providers.session_sync import detect_login_state, plan_sync


class FlowTest(unittest.TestCase):
    def test_no_consent_no_browser(self):
        got = plan_sync("history", consent=False, browser_state="logged_in")
        self.assertEqual(got["status"], "consent_required")
        self.assertNotIn("browser_url", got)

    def test_unknown_checks_login_first_without_asking(self):
        got = plan_sync("history", consent=True, browser_state="unknown")
        self.assertEqual(got["next_action"], "open_browser_check_login")
        self.assertIn("booking/mypage", got["browser_url"])

    def test_logged_out_asks_login_then_auto_syncs(self):
        got = plan_sync("history", consent=True, browser_state="logged_out")
        self.assertTrue(got["login_required"])
        self.assertEqual(got["login_options"],
                         ["sso_in_browser", "secure_credential_card"])
        self.assertEqual(got["after_login"]["next_action"],
                         "recheck_then_sync_automatically")

    def test_logged_in_syncs_to_plain_http_no_reask(self):
        got = plan_sync("points", consent=True, browser_state="logged_in")
        self.assertEqual(got["status"], "ready_to_sync")
        self.assertEqual(got["sync_command"], "tabelog.py points --text-stdin")
        self.assertIn("never leaves the browser", got["cookie_handling"])

    def test_host_handoff_switches_to_cookie_stdin(self):
        got = plan_sync("history", consent=True, browser_state="logged_in",
                        host_cookie_handoff=True)
        self.assertEqual(got["sync_command"],
                         "tabelog.py history --consent --cookie-stdin")

    def test_detect_login_state(self):
        self.assertEqual(detect_login_state("無料会員登録・ログイン"), "logged_out")
        self.assertEqual(detect_login_state("マイページ 予約一覧"), "logged_in")
        self.assertEqual(detect_login_state(""), "unknown")
        self.assertEqual(detect_login_state("架空寿司"), "unknown")

    def test_output_has_no_cookie_values(self):
        blob = json.dumps(plan_sync("history", consent=True,
                                    browser_state="logged_in"))
        self.assertNotIn("_tabelog_session_id=", blob)


if __name__ == "__main__":
    unittest.main()
