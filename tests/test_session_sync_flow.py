"""Auto session-sync flow: check login, ask only if logged out, then sync."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.providers.accounts.session_sync import detect_login_state, plan_sync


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
                         ["sso_in_browser",
                          "email_verification_code_in_browser"])
        self.assertEqual(got["after_login"]["next_action"],
                         "continue_browser_plan_automatically")

    def test_logged_in_syncs_to_plain_http_no_reask(self):
        got = plan_sync("points", consent=True, browser_state="logged_in")
        self.assertEqual(got["status"], "ready_to_sync")
        self.assertEqual(got["sync_command"],
                         "tabelog.py points --envelope-stdin")
        self.assertEqual(got["browser_plan"]["browser_tasks"], 1)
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


class EnvelopePlannerTest(unittest.TestCase):
    def test_secure_credential_card_never_offered(self):
        # Regression: Tabelog has no account+password login; the
        # planner must never route to a Secure Vault card, any state.
        for purpose in ("history", "points", "points+history",
                        "visited-list", "login-state"):
            for state in ("unknown", "logged_in", "logged_out"):
                for consent in (True, False):
                    blob = json.dumps(plan_sync(
                        purpose, consent=consent, browser_state=state),
                        ensure_ascii=False)
                    self.assertNotIn("secure_credential_card", blob)
                    self.assertNotIn('"secure credential card"', blob)

    def test_combined_purposes_one_browser_task(self):
        got = plan_sync("points+history", consent=True,
                        browser_state="logged_in")
        self.assertEqual(got["browser_plan"]["browser_tasks"], 1)
        self.assertEqual(got["sync_commands"],
                         ["tabelog.py points --envelope-stdin",
                          "tabelog.py history --consent --envelope-stdin"])
        purposes = [p["purpose"] for p in got["browser_plan"]["pages"]]
        self.assertEqual(purposes, ["points", "history"])
        history_plan = got["browser_plan"]["pages"][1]
        self.assertEqual(history_plan["max_pages"], 5)
        follow = json.dumps(history_plan["follow_links"],
                            ensure_ascii=False)
        self.assertIn("次へ", follow)
        self.assertIn("visited_restaurants", follow)

    def test_unknown_state_collects_in_same_task(self):
        got = plan_sync("history", consent=True, browser_state="unknown")
        steps = " ".join(got["steps"])
        self.assertIn("SAME task", steps)
        self.assertIsNotNone(got["browser_plan"])

    def test_logged_out_sso_providers_listed(self):
        got = plan_sync("points", consent=True, browser_state="logged_out")
        self.assertIn("LINE", got["sso_providers"])
        self.assertIn("価格.com ID", got["sso_providers"])
        self.assertIn("never pop a Secure Vault", " ".join(got["steps"]))

    def test_multi_provider_session_sync_booking_and_login_state(self):
        for prov, logged_in_txt, logged_out_txt in (
            ("ikyu", "マイページ 一休ポイント", "Yahoo! JAPAN IDでログイン"),
            ("hotpepper", "マイページ Pontaポイント", "リクルートID"),
            ("tablecheck", "Sign Out My Reservations", "Sign In"),
        ):
            self.assertEqual(detect_login_state(logged_in_txt, provider=prov), "logged_in")
            self.assertEqual(detect_login_state(logged_out_txt, provider=prov), "logged_out")
            out = plan_sync("booking", consent=True, browser_state="logged_out", provider=prov)
            self.assertEqual(out["provider"], prov)
            self.assertEqual(out["status"], "login_required")
            ready = plan_sync("booking", consent=True, browser_state="logged_in", provider=prov)
            self.assertEqual(ready["status"], "ready_to_sync")

    def test_booking_login_points_to_the_platform_itself(self):
        got = plan_sync("booking", consent=True, browser_state="logged_out", provider="ikyu")
        self.assertEqual(got["login_url"], "https://my.ikyu.com/login/")

    def test_words_on_signed_out_pages_do_not_count_as_signed_in(self):
        self.assertEqual(detect_login_state("予約確認 会員登録 ログイン", "ikyu"), "logged_out")
        self.assertNotEqual(detect_login_state("My Reservations Sign in", "tablecheck"), "logged_in")
