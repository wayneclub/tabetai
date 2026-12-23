"""Visit-history taste profile: consent gate + aggregate-only (fictional)."""
import argparse
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.providers.accounts.history import (find_history_url, history,
                                      parse_visits, taste_profile)

NAV = '<a href="/setting/reservation/history/">予約履歴</a>'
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


def args(**kw):
    base = dict(consent=False, cookie_file=None, html_file=None,
                save_profile=False, profile_file=None, revoke=False)
    base.update(kw)
    return argparse.Namespace(**base)


class HistoryTest(unittest.TestCase):
    def test_no_consent_fetches_nothing(self):
        r = history(args(), fetcher=lambda *a: self.fail("fetched"))
        self.assertTrue(r["consent_required"])
        self.assertFalse(r["fetched"])

    def test_link_discovery_not_guessed(self):
        self.assertEqual(find_history_url(NAV),
                         "https://tabelog.com/setting/reservation/history/")
        self.assertIsNone(find_history_url("<p>no links</p>"))

    def test_profile_is_aggregate_only(self):
        visits = parse_visits(PAGE)
        profile = taste_profile(visits, today=date(2026, 12, 22))
        self.assertEqual(profile["visits_analyzed"], 2)
        self.assertEqual(profile["excluded_not_visited"], 1)
        self.assertIn("sushi", profile["genre_distribution"])
        blob = json.dumps(profile, ensure_ascii=False)
        self.assertNotIn("架空", blob)
        self.assertNotIn("2026-12-01", blob)
        self.assertNotIn("12000", blob)

    def test_future_and_unknown_excluded(self):
        page = PAGE + """
<div>架空未来 銀座</div><div>寿司</div><div>2027/01/10</div>
<div>来店済み</div>
<div>架空不明 新宿</div><div>ラーメン</div><div>2026/09/01</div>
"""
        profile = taste_profile(parse_visits(page), today=date(2026, 12, 22))
        self.assertEqual(profile["visits_analyzed"], 2)
        self.assertEqual(profile["excluded_not_visited"], 3)

    def test_html_file_and_revoke(self):
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "h.html"; page.write_text(PAGE, encoding="utf-8")
            prof = Path(d) / "profile.json"
            r = history(args(consent=True, html_file=str(page),
                             save_profile=True, profile_file=str(prof)))
            self.assertTrue(prof.exists())
            self.assertFalse(r["raw_history_stored"])
            r = history(args(revoke=True, profile_file=str(prof)))
            self.assertTrue(r["profile_deleted"])
            self.assertFalse(prof.exists())


if __name__ == "__main__":
    unittest.main()
