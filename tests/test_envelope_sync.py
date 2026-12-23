"""Envelope sync v2: structured browser pages, validated (fictional).

Covers multi-page history pagination, visited-list link discovery
(hrefs innerText would lose), points envelope, non-Tabelog host
rejection, login redirect, combined points+history in one envelope,
and raw-envelope non-leakage into CLI output.
"""
import io
import json
import sys
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.providers.accounts.envelope import EnvelopeError, parse_envelope
from tabetai.providers.accounts.history import history
from tabetai.providers.accounts.points import points

MARKER = "fictional-raw-envelope-marker-67890"
TODAY = date(2026, 12, 22)


def hist_page(rows, links=(), url="https://s.tabelog.com/smartphone/booking/mypage/index?noreturn=1",
              purpose="history", text="マイページ 予約一覧"):
    return {"purpose": purpose, "final_url": url, "title": MARKER,
            "visible_text": text, "links": list(links), "rows": rows,
            "cookie": MARKER}


def run_history(env, **kw):
    args = SimpleNamespace(consent=True, envelope_stdin=True,
                           visited_list=False, save_profile=False,
                           revoke=False, **kw)
    return history(args, today=TODAY,
                   stdin=io.StringIO(json.dumps(env, ensure_ascii=False)))


class EnvelopeHistoryTest(unittest.TestCase):
    def test_multi_page_pagination_rows_first(self):
        env = {"version": 1, "pages": [
            hist_page(
                [["架空寿司 銀座", "寿司", "2026/12/01", "来店済み", "¥12,000"],
                 ["架空焼肉 新宿", "焼肉", "2026/11/01", "キャンセル", "¥8,000"]],
                links=[{"text": "次へ",
                        "href": "https://s.tabelog.com/smartphone/booking/mypage/index?page=2"},
                       {"text": "行った",
                        "href": "https://s.tabelog.com/smartphone/reviewer/fictional/visited_restaurants/list"}]),
            hist_page(
                [["架空寿司 銀座", "寿司", "2026/10/01", "来店済み", "¥10,000"],
                 # pagination overlap duplicate of page 1 row 1
                 ["架空寿司 銀座", "寿司", "2026/12/01", "来店済み", "¥12,000"]],
                url="https://s.tabelog.com/smartphone/booking/mypage/index?page=2"),
        ]}
        r = run_history(env)
        self.assertEqual(r["pages_fetched"], 2)
        self.assertEqual(r["taste_profile"]["visits_analyzed"], 2)
        self.assertEqual(r["taste_profile"]["excluded_not_visited"], 1)
        self.assertTrue(r["sync"]["visited_list_discovered"])
        self.assertFalse(r["sync"]["has_next_page"])  # page 2 fetched
        blob = json.dumps(r, ensure_ascii=False)
        self.assertNotIn(MARKER, blob)
        self.assertNotIn("架空", blob)
        self.assertNotIn("visited_restaurants", blob)  # hrefs not printed

    def test_visited_list_pages_count_as_visited(self):
        env = {"pages": [hist_page(
            [["架空そば 浅草", "そば", "2026/09/01", "¥1,500"],
             ["架空未来 渋谷", "焼肉", "2099/01/01", "¥8,000"]],
            url="https://s.tabelog.com/smartphone/reviewer/fictional/visited_restaurants/list",
            purpose="visited-list", text="行った")]}
        r = run_history(env)
        self.assertEqual(r["taste_profile"]["visits_analyzed"], 1)
        self.assertEqual(r["taste_profile"]["excluded_not_visited"], 1)

    def test_text_fallback_when_no_rows(self):
        env = {"pages": [hist_page([], text="架空寿司 銀座\n寿司\n2026/12/01\n来店済み\n¥12,000")]}
        r = run_history(env)
        self.assertEqual(r["taste_profile"]["visits_analyzed"], 1)

    def test_more_pages_available_flagged(self):
        env = {"pages": [hist_page(
            [["架空寿司 銀座", "寿司", "2026/12/01", "来店済み"]],
            links=[{"text": "次へ",
                    "href": "https://s.tabelog.com/smartphone/booking/mypage/index?page=2"}])]}
        r = run_history(env)
        self.assertTrue(r["more_pages_available"])


class EnvelopePointsTest(unittest.TestCase):
    def test_points_envelope(self):
        env = {"pages": [{
            "purpose": "points",
            "final_url": "https://tabelog.com/setting/tpoint/history/",
            "title": MARKER,
            "visible_text": "保有Vポイント 1,250 pt\n有効期限 2027/01/28",
            "links": [{"text": "evil", "href": "https://example.com/x"}],
            "rows": [["2026/12/01", "ネット予約来店", "+100 pt"]]}]}
        r = points(SimpleNamespace(envelope_stdin=True), today=TODAY,
                   stdin=io.StringIO(json.dumps(env, ensure_ascii=False)))
        self.assertEqual(r["balance"], 1250)
        self.assertEqual(r["sync"]["dropped_links"], 1)
        self.assertNotIn(MARKER, json.dumps(r, ensure_ascii=False))

    def test_combined_envelope_serves_both_commands(self):
        env = {"version": 1, "pages": [
            {"purpose": "points",
             "final_url": "https://tabelog.com/setting/tpoint/history/",
             "visible_text": "保有Vポイント 500 pt 有効期限 2027/01/28",
             "links": [], "rows": []},
            hist_page([["架空寿司 銀座", "寿司", "2026/12/01", "来店済み"]]),
        ]}
        raw = json.dumps(env, ensure_ascii=False)
        rp = points(SimpleNamespace(envelope_stdin=True), today=TODAY,
                    stdin=io.StringIO(raw))
        rh = history(SimpleNamespace(consent=True, envelope_stdin=True,
                                     visited_list=False,
                                     save_profile=False, revoke=False),
                     today=TODAY, stdin=io.StringIO(raw))
        self.assertEqual(rp["balance"], 500)
        self.assertEqual(rp["sync"]["skipped_other_purpose"], 1)
        self.assertEqual(rh["taste_profile"]["visits_analyzed"], 1)
        self.assertEqual(rh["sync"]["skipped_other_purpose"], 1)


class EnvelopeValidationTest(unittest.TestCase):
    def test_non_tabelog_host_rejected(self):
        env = {"pages": [hist_page([], url="https://example.com/booking")]}
        r = run_history(env)
        self.assertEqual(r["envelope_error"], "envelope_host_rejected")
        self.assertNotIn("example.com", json.dumps(r))

    def test_http_and_lookalike_host_rejected(self):
        for url in ("http://tabelog.com/setting/tpoint/history/",
                    "https://tabelog.com.example.com/setting/"):
            with self.assertRaises(EnvelopeError):
                parse_envelope(json.dumps({"pages": [
                    {"final_url": url, "visible_text": "x"}]}), "points")

    def test_login_redirect_is_login_required(self):
        env = {"pages": [hist_page(
            [], url="https://tabelog.com/account/login/?next=/mypage",
            text="無料会員登録・ログイン")]}
        r = run_history(env)
        self.assertTrue(r["login_required"])
        self.assertFalse(r["fetched"])

    def test_page_caps_and_size_caps(self):
        many = {"pages": [hist_page([], url=f"https://s.tabelog.com/smartphone/booking/mypage/index?page={i}",
                                    text=f"マイページ {i}")
                          for i in range(6)]}
        self.assertEqual(run_history(many)["envelope_error"],
                         "envelope_too_many_pages")
        with self.assertRaises(EnvelopeError) as cm:
            parse_envelope("x" * (2 * 1024 * 1024 + 1), "history")
        self.assertEqual(cm.exception.code, "envelope_too_large")
        with self.assertRaises(EnvelopeError):
            parse_envelope("not json", "history")
        with self.assertRaises(EnvelopeError):
            parse_envelope('{"pages": []}', "history")

    def test_duplicate_pages_removed(self):
        page = hist_page([["架空寿司 銀座", "寿司", "2026/12/01", "来店済み"]])
        r = run_history({"pages": [page, dict(page)]})
        self.assertEqual(r["sync"]["duplicates_removed"], 1)
        self.assertEqual(r["pages_fetched"], 1)

    def test_no_consent_reads_nothing(self):
        args = SimpleNamespace(consent=False, envelope_stdin=True,
                               visited_list=False, save_profile=False,
                               revoke=False)
        r = history(args, stdin=io.StringIO(MARKER))
        self.assertTrue(r["consent_required"])


if __name__ == "__main__":
    unittest.main()
