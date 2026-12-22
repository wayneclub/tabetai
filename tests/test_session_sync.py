"""Session sync surfaces: --cookie-stdin / --html-stdin (fictional data).

Host-mediated handoff contract: the cookie arrives on stdin, lives only
in process memory, and must never appear in output or errors. The
data-sync path (--html-stdin) keeps raw account HTML off disk.
"""
import argparse
import io
import json
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.providers.history import history
from tabetai.providers.points import _cookie_header, points

SECRET = "fictional-session-value-12345"
HISTORY_PAGE = """
<html><body>
<div>架空寿司 銀座</div><div>寿司</div><div>2026/12/01</div>
<div>来店済み</div><div>¥12,000</div>
<div>架空ラーメン 新宿</div><div>ラーメン</div><div>2026/10/01</div>
<div>キャンセル</div><div>¥1,200</div>
</body></html>
"""
POINTS_PAGE = "<html><body>保有Vポイント 1,200 pt 有効期限 2027/06/28</body></html>"


def ns(**kw):
    base = dict(consent=True, cookie_file=None, cookie_stdin=False,
                html_file=None, html_stdin=False, save_profile=False,
                profile_file=None, revoke=False)
    base.update(kw)
    return argparse.Namespace(**base)


class CookieStdinTest(unittest.TestCase):
    def test_raw_header_from_stdin(self):
        got = _cookie_header(cookie_stdin=True,
                             stdin=io.StringIO(f"session={SECRET}; lang=ja"))
        self.assertEqual(got, f"session={SECRET}; lang=ja")

    def test_netscape_from_stdin_filters_other_domains(self):
        text = (f".tabelog.com\tTRUE\t/\tTRUE\t0\tsession\t{SECRET}\n"
                ".example.com\tTRUE\t/\tTRUE\t0\tother\tnope\n")
        got = _cookie_header(cookie_stdin=True, stdin=io.StringIO(text))
        self.assertEqual(got, f"session={SECRET}")

    def test_stdin_beats_env(self):
        got = _cookie_header(environ={"TABETAI_TABELOG_COOKIE": "env=1"},
                             cookie_stdin=True,
                             stdin=io.StringIO(f"session={SECRET}"))
        self.assertIn(SECRET, got)
        self.assertNotIn("env=1", got)

    def test_empty_stdin_is_no_session(self):
        self.assertEqual(_cookie_header(cookie_stdin=True,
                                        stdin=io.StringIO("")), "")


class HtmlStdinTest(unittest.TestCase):
    def test_history_html_stdin_aggregate_only(self):
        r = history(ns(html_stdin=True), today=date(2026, 12, 22),
                    stdin=io.StringIO(HISTORY_PAGE))
        self.assertEqual(r["taste_profile"]["visits_analyzed"], 1)
        self.assertEqual(r["taste_profile"]["excluded_not_visited"], 1)
        blob = json.dumps(r, ensure_ascii=False)
        self.assertNotIn("架空", blob)
        self.assertNotIn(SECRET, blob)

    def test_history_no_consent_reads_nothing(self):
        r = history(ns(consent=False, html_stdin=True),
                    stdin=io.StringIO(HISTORY_PAGE))
        self.assertTrue(r["consent_required"])
        self.assertFalse(r["fetched"])

    def test_points_html_stdin(self):
        r = points(ns(html_stdin=True), today=date(2026, 12, 22),
                   stdin=io.StringIO(POINTS_PAGE))
        self.assertEqual(r["balance"], 1200)
        self.assertFalse(r["login_required"])


if __name__ == "__main__":
    unittest.main()
