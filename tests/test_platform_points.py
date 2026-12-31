"""Points balances of the platforms beside Tabelog (fictional data)."""
import io
import json
import sys
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.providers.accounts.point_programs import PROGRAMS
from tabetai.providers.accounts.points import points
from tabetai.providers.accounts.session_sync import plan_sync
from tabetai.providers.registry import resolve

TODAY = date(2026, 12, 31)
URLS = {
    "tablecheck": "https://www.tablecheck.com/en/account/tc-points",
    "ikyu": "https://my.ikyu.com/member/point/history/",
    "hotpepper": "https://point.recruit.co.jp/point/balanceRef/",
    "opentable": "https://www.opentable.com/rewards",
}


def read_text(provider, text):
    return points(SimpleNamespace(provider=provider, text_stdin=True), today=TODAY, stdin=io.StringIO(text))


def read_pages(provider, *pages):
    raw = json.dumps({"version": 1, "pages": [{"purpose": "points", **p} for p in pages]}, ensure_ascii=False)
    return points(SimpleNamespace(provider=provider, envelope_stdin=True), today=TODAY, stdin=io.StringIO(raw))


class BalanceTest(unittest.TestCase):
    def test_each_programme_reads_its_labelled_balance(self):
        for provider, text, balance in (
            ("tablecheck", "TC Points\n1,200 p\nPending\n300 p", 1200),
            ("tablecheck", "TCポイント\n1,200\n獲得予定\n300", 1200),
            ("ikyu", "マイページ\n保有ポイント：2,450ポイント", 2450),
            ("hotpepper", "現在の保有ポイント\n800 ポイント", 800),
            ("opentable", "You have 1,500 points", 1500),
            ("opentable", "Dining Points: 0", 0),
        ):
            with self.subTest(provider=provider, text=text):
                got = read_text(provider, text)
                self.assertEqual(got["balance"], balance)
                self.assertEqual((got["provider"], got["login_required"]), (provider, False))
                self.assertNotIn("parse_warning", got)

    def test_a_number_that_is_not_the_balance_is_never_taken(self):
        for provider, text in (
            ("tablecheck", "TC Points are granted approximately 10 days after your visit.\nPending\n300 p"),
            ("tablecheck", "TC Points\n10 days after your visit"),
            ("opentable", "Rewards\n1,000 points\n$10 dining credit"),
            ("ikyu", "一休ポイント\n2026/12/01"),
            ("hotpepper", "ポイント 5%還元"),
            ("ikyu", "獲得予定一休ポイント 50"),
            ("tablecheck", "Pending TC Points 300"),
        ):
            with self.subTest(text=text):
                got = read_text(provider, text)
                self.assertIsNone(got["balance"])
                self.assertIn("parse_warning", got)

    def test_two_different_balances_under_one_label_are_not_chosen_between(self):
        got = read_text("ikyu", "一休ポイント 300\n一休ポイント 120")
        self.assertIsNone(got["balance"])
        self.assertIn("parse_warning", got)

    def test_linked_currencies_stay_apart_from_the_platform_balance(self):
        got = read_text("hotpepper", "Pontaポイント 700\ndポイント 90\n期間限定ポイント 50")
        self.assertIsNone(got["balance"])
        self.assertEqual(got["linked_balances"], {"Ponta": 700, "d Point": 90})
        self.assertEqual(got["limited_balance"], 50)
        self.assertNotIn("parse_warning", got)


class ExpiryTest(unittest.TestCase):
    def test_amounts_by_expiry_date_are_kept_apart(self):
        got = read_pages("tablecheck", {
            "final_url": URLS["tablecheck"], "visible_text": "TC Points\n1,200 p",
            "rows": [["Expires January 31, 2027", "200 p"], ["有効期限 2027年6月30日", "1,000 p"]]})
        self.assertEqual(got["expiring"], [{"points": 200, "expiry": "2027-01-31"},
                                           {"points": 1000, "expiry": "2027-06-30"}])
        alerts = got["expiry_alerts"]
        self.assertFalse(alerts["remind"])  # 31 days left: one more than the reminder window
        self.assertEqual([(a["balance"], a["days_until_expiry"], a["remind_from"]) for a in alerts["alerts"]],
                         [(200, 31, "2027-01-01"), (1000, 181, "2027-05-31")])

    def test_a_date_without_an_amount_keeps_the_amount_unknown(self):
        got = read_text("ikyu", "一休ポイント 500\n有効期限 2027/01/05")
        self.assertEqual(got["expiring"], [{"points": None, "expiry": "2027-01-05"}])
        alert, = got["expiry_alerts"]["alerts"]
        self.assertEqual((alert["balance"], alert["level"], alert["remind"]), (None, "urgent", True))

    def test_signed_in_page_layouts(self):
        # Layouts read on 2026-12-31; the amounts and dates are fictional.
        got = read_pages("tablecheck", {
            "final_url": URLS["tablecheck"],
            "visible_text": "Account\nTC Points\n1,250 pts\nBookings\nLogout\nTC Points\nGet rewarded for dining"})
        self.assertEqual((got["balance"], got["login_required"]), (1250, False))
        history = ("350\nポイント\nマイページ\nログアウト\n一休ポイント履歴\n\n保有ポイント\n350\n通常ポイント\n300\n"
                   "有効期限2027年10月31日\n＋\n期間限定ポイント\n50\n有効期限2027年1月10日\n"
                   "付与日\tサービス\t獲得\t保有\t有効期限\n2026年10月10日\n通常ポイント失効\n-50\n"
                   "※2025年01月以前の保有ポイント合算：70ポイント")
        got = read_pages("ikyu", {"final_url": URLS["ikyu"], "visible_text": history})
        self.assertEqual((got["balance"], got["limited_balance"]), (350, 50))
        self.assertEqual(got["expiring"], [{"points": 50, "expiry": "2027-01-10"},
                                           {"points": 300, "expiry": "2027-10-31"}])
        empty = read_text("ikyu", "保有ポイント\n0\n通常ポイント\n0\n有効期限-\n＋\n期間限定ポイント\n0\n有効期限-")
        self.assertEqual((empty["balance"], empty["limited_balance"], empty["expiring"]), (0, 0, []))
        got = read_pages("hotpepper", {
            "final_url": URLS["hotpepper"],
            "visible_text": "ポイント合計\n420\nリクルートポイント\n420\n連携すると、たまる・つかえる\nPontaポイント\n(未連携)\n"
                            "dポイント\n(未連携)\nポイント履歴を見る\n加算予定ポイントを見る\nお知らせ\n2026/12/01"})
        self.assertEqual((got["balance"], got["linked_balances"], got["login_required"]), (420, {}, False))
        # Signed in without a completed booking: the hub shows progress and no balance.
        got = read_pages("opentable", {
            "final_url": URLS["opentable"],
            "visible_text": "Rewards\nProfile\nRewards Hub\nOpenTable Regulars\nYour progress to Gold status\n"
                            "0 of 6 completed bookings"})
        self.assertEqual((got["balance"], got["login_required"]), (None, False))
        self.assertIn("parse_warning", got)
        self.assertIn("not zero", got["note"])
        top = read_text("ikyu", "一休ポイント 350 ポイント\nうち期間限定 50ポイント")
        self.assertEqual((top["balance"], top["limited_balance"]), (350, 50))

    def test_impossible_and_ambiguous_dates_are_left_out(self):
        got = read_text("opentable", "Dining Points 500\nExpires 13/45/2027\nExpires 2027-02-31")
        self.assertEqual(got["expiring"], [])


class SafetyTest(unittest.TestCase):
    def test_each_programme_accepts_its_own_hosts_only(self):
        for provider, url in URLS.items():
            with self.subTest(provider=provider):
                got = read_pages(provider, {"final_url": url, "visible_text": ""})
                self.assertNotIn("envelope_error", got)
                for bad in ("https://tabelog.com/", url.replace("https", "http"), "https://ikyu.com.example.com/"):
                    got = read_pages(provider, {"final_url": bad, "visible_text": "保有ポイント 5"})
                    self.assertEqual(got["envelope_error"], "envelope_host_rejected")
                    self.assertIsNone(got["balance"])

    def test_a_login_page_asks_for_login(self):
        for provider, url in (
            ("tablecheck", "https://www.tablecheck.com/en/users/sign_in"),
            ("ikyu", "https://my.ikyu.com/login/"),
            ("hotpepper", "https://point.recruit.co.jp/member/OIDCLogin/index/"),
        ):
            with self.subTest(provider=provider):
                self.assertTrue(read_pages(provider, {"final_url": url, "visible_text": "ログイン"})["login_required"])

    def test_a_public_page_with_a_login_link_asks_for_login(self):
        # A signed-out account address can lead to the public front page, not to a login page.
        for provider, url, text in (
            ("tablecheck", "https://www.tablecheck.com/en/japan", "Help\nJapan\nLogin\nFind & book"),
            ("ikyu", "https://restaurant.ikyu.com/", "会員登録\nログイン"),
        ):
            with self.subTest(provider=provider):
                self.assertTrue(read_pages(provider, {"final_url": url, "visible_text": text})["login_required"])
                self.assertTrue(read_text(provider, text)["login_required"])

    def test_no_page_asks_for_the_browser_and_sends_nothing(self):
        with patch("tabetai.providers.accounts.points.web.urlopen") as sent, \
             patch.dict("os.environ", {"TABETAI_TABELOG_COOKIE": "session=fictional"}):
            for provider in URLS:
                got = points(SimpleNamespace(provider=provider, cookie_stdin=True), stdin=io.StringIO("session=x"))
                self.assertTrue(got["browser_sync_required"])
                self.assertIsNone(got["balance"])
                self.assertIn(f"--provider {provider}", got["next_command"])
        sent.assert_not_called()


class PlanTest(unittest.TestCase):
    def test_every_programme_has_a_platform_that_can_sign_in_and_is_known_to_give_points(self):
        self.assertEqual(set(PROGRAMS), set(URLS))
        for name in PROGRAMS:
            self.assertTrue(resolve(name).profile.session)

    def test_the_plan_opens_that_platform_and_never_tabelog(self):
        for provider in URLS:
            for state in ("unknown", "logged_out", "logged_in"):
                with self.subTest(provider=provider, state=state):
                    got = plan_sync("points", consent=True, browser_state=state, provider=provider,
                                    host_cookie_handoff=True)
                    self.assertNotIn("tabelog", json.dumps(got).lower())
                    self.assertEqual(got["browser_url"] if state != "logged_out" else got["login_url"],
                                     (state == "logged_out" and PROGRAMS[provider].login_url)
                                     or PROGRAMS[provider].start_url)
                    if state == "logged_in":
                        self.assertEqual(got["sync_command"], f"tabetai points --provider {provider} --envelope-stdin")

    def test_consent_comes_first_and_other_purposes_stay_with_tabelog(self):
        got = plan_sync("points", provider="ikyu", browser_state="logged_in")
        self.assertEqual(got["status"], "consent_required")
        self.assertIsNone(got["browser_plan"])
        for provider, purpose in (("ikyu", "points+history"), ("ikyu", "history"), ("omakase", "points")):
            with self.assertRaises(ValueError):
                plan_sync(purpose, consent=True, provider=provider)


if __name__ == "__main__":
    unittest.main()
