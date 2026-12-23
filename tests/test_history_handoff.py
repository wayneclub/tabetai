"""History command: browser handover on stdin, consent gate, shares only (fictional)."""

from contextlib import redirect_stderr
from datetime import date
import argparse
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.domain.taste import derive_profile
from tabetai.commands.arguments import add_accounts
from tabetai.commands.food import run_history
from tabetai.providers.accounts.visits import find_history_url, parse_page

TODAY = date(2026, 12, 22)
PAGE = """
<html><body>
<div>架空寿司 銀座</div><div>寿司</div><div>2026/12/01</div>
<div>来店済み</div><div>¥12,000</div>
<div>架空寿司 銀座</div><div>寿司</div><div>2026/11/01</div>
<div>来店済み</div><div>¥10,000</div>
<div>架空ラーメン 新宿</div><div>ラーメン</div><div>2026/10/01</div>
<div>キャンセル</div><div>¥1,200</div>
</body></html>
"""
VISITED = "2026/01/10\n銀座 寿司 ¥12,000\n2026/02/01\n新宿 ラーメン ¥1,200 キャンセル\n2099/01/01\n渋谷 焼肉 ¥8,000\n"


class Unread(io.StringIO):
    def read(self, *_):
        raise AssertionError("stdin was read without consent")


class HistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def run_cli(self, *args, stdin=None):
        parser = argparse.ArgumentParser()
        add_accounts(parser.add_subparsers(dest="cmd"))
        options = parser.parse_args(
            [
                "history",
                "--consent-file",
                str(self.dir / "c.json"),
                "--profile-file",
                str(self.dir / "p.json"),
                *args,
            ]
        )
        return run_history(options, stdin)

    def files(self):
        return sorted(p.name for p in self.dir.iterdir())

    def test_no_consent_reads_nothing(self):
        result = self.run_cli("--text-stdin", stdin=Unread())
        self.assertTrue(result["consent_required"])
        self.assertFalse(result["fetched"])

    def test_one_time_read_keeps_nothing(self):
        result = self.run_cli("--consent", "--html-stdin", stdin=io.StringIO(PAGE))
        self.assertEqual(result["profile"]["visits_analyzed"], 2)
        self.assertFalse(result["raw_history_stored"])
        self.assertEqual(self.files(), [])

    def test_saved_profile_records_consent_and_revoke_deletes_it(self):
        flags = ("--consent", "--save-profile", "--text-stdin", "--visited-list")
        self.assertTrue(self.run_cli(*flags, stdin=io.StringIO(VISITED))["profile_saved"])
        self.assertEqual(self.run_cli("status")["consent"], "granted")
        revoked = self.run_cli("--revoke")
        self.assertTrue(revoked["profile_deleted"])
        self.assertEqual(self.files(), ["c.json"])
        # The flag alone cannot bring back a withdrawn or refused consent.
        for answer in ("revoke", "no"):
            self.run_cli("consent", "--answer", answer)
            for extra in ((), ("--save-profile",)):
                self.assertTrue(
                    self.run_cli("--consent", "--text-stdin", *extra, stdin=Unread())["consent_required"]
                )
        self.run_cli("consent", "--answer", "yes")
        self.assertEqual(self.run_cli(*flags, stdin=io.StringIO(VISITED))["status"], "ok")

    def test_multiple_saved_pages_and_legacy_output(self):
        page = self.dir / "visits.html"
        page.write_text(PAGE)
        result = self.run_cli(
            "--consent", "--html-file", str(page), "--html-file", str(page), "--max-pages", "2"
        )
        self.assertEqual(result["pages_fetched"], 2)
        self.assertEqual(result["profile"]["visits_analyzed"], 2)
        self.assertTrue(result["taste_profile"])
        self.assertEqual(self.files(), ["visits.html"])

    def test_output_has_shares_only(self):
        blob = json.dumps(
            self.run_cli("--consent", "--html-stdin", stdin=io.StringIO(PAGE)), ensure_ascii=False
        )
        for private in ("架空", "2026-12-01", "2026/12/01", "12000", "12,000"):
            self.assertNotIn(private, blob)

    def test_future_cancelled_and_unknown_rows_are_excluded(self):
        page = (
            PAGE
            + """<div>架空未来 銀座</div><div>寿司</div><div>2027/01/10</div><div>来店済み</div>
            <div>架空不明 新宿</div><div>ラーメン</div><div>2026/09/01</div>"""
        )
        profile = derive_profile(parse_page(page), TODAY)
        self.assertEqual(profile["visits_analyzed"], 2)
        self.assertEqual(
            {k: v for k, v in profile["skipped"].items() if v},
            {"cancelled": 1, "future": 1, "not_confirmed": 1},
        )

    def test_neighbouring_rows_do_not_share_cuisines(self):
        for text, listed in ((VISITED, True), (PAGE, False)):
            rows = parse_page(text, listed)
            self.assertEqual(
                [r["cuisines"] for r in rows][-2:],
                [["ramen"], ["yakiniku"]] if listed else [["sushi"], ["ramen"]],
            )
        profile = derive_profile(parse_page(VISITED, True), TODAY)
        self.assertEqual((profile["cuisines"], profile["areas"]), ({"sushi": 1.0}, {"tokyo": 1.0}))

    def test_unreadable_page_is_reported_not_invented(self):
        result = self.run_cli("--consent", "--text-stdin", stdin=io.StringIO("メニュー"))
        self.assertEqual(result["status"], "no_usable_visits")
        self.assertIn("parse_warning", result)

    def test_link_is_discovered_not_guessed(self):
        self.assertEqual(
            find_history_url('<a href="/setting/reservation/history/">予約履歴</a>'),
            "https://tabelog.com/setting/reservation/history/",
        )
        self.assertIsNone(find_history_url("<p>no links</p>"))

    def test_only_one_source_is_accepted(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_cli("--consent", "--text-stdin", "--cookie-stdin")


if __name__ == "__main__":
    unittest.main()
