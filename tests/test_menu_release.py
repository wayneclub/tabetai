"""Fixed-panel joins and branch-scoped menu releases."""
from datetime import date
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"src"), str(ROOT/"tools")]
from daily_learning import evidence
from learn_menu_gaps import graph_index, targets
from tabetai.domain.menu_release import apply, eligible
from tabetai.providers import learned_menu


class ReleaseTest(unittest.TestCase):
    def test_graph_resolves_names_without_turning_links_into_availability(self):
        graph = graph_index()
        self.assertTrue(all(e["from"] in graph.nodes and e["to"] in graph.nodes for e in graph.edges))
        self.assertEqual(graph.links["dish:oden"][0], "dish_family:oden")
        self.assertEqual(graph.resolve("sushi", "JP")["entity"], "sushi")
        self.assertIn("dish:sushi", graph.resolve("寿司", "JP")["nodes"])
        self.assertIn("ingredients", graph.resolve("牛肉麵", "TW")["recipe"])

    def test_graph_uses_approved_same_id_crosswalk(self):
        graph = graph_index()
        self.assertEqual(graph.links["dish:sushi"], ("dish_family:sushi", "sushi"))
        # The same shared label refers to different Japanese and Taiwanese foods.
        self.assertEqual(graph.links["dish:onigiri"], ("dish_family:onigiri", None))
        self.assertEqual(graph.resolve("飯糰", "TW")["entity"], "fan_tuan")
        self.assertNotIn("dish:onigiri", graph.resolve("飯糰", "TW")["nodes"])
        self.assertIn("dish:onigiri", graph.resolve("おにぎり", "JP")["nodes"])
        self.assertEqual(graph.links["dish:okonomiyaki_osaka"], ("dish_family:okonomiyaki_osaka", None))

    def test_same_branch_and_valid_date_only(self):
        row = {"place": {"id": "123"}, "provider": "naver", "url": "https://example.org/123"}
        entries = {"KR/naver/123/삼계탕": {"day": "2026-12-30", "title": "土俗村参鸡汤"}}
        for wrong in (dict(row, provider="kakao"), dict(row, place={"id": "456"})):
            apply([wrong], "KR", "삼계탕", entries, date(2026, 12, 31))
            self.assertNotIn("food_match", wrong)
        for invalid in (date(2026, 12, 29), date(2027, 1, 6)):
            apply([row], "KR", "삼계탕", entries, invalid)
            self.assertNotIn("food_match", row)
        apply([row], "KR", "삼계탕", entries, date(2027, 1, 5))
        self.assertTrue(row["food_match"]["learned"])
        collected = evidence("KR", {"restaurants": [row]}, ("Seoul", "삼계탕", "서울", "参鸡汤"))
        self.assertEqual(collected["branches"][0]["id"], "123")

    def test_never_upgrade_an_option_or_a_plain_coffee(self):
        self.assertFalse(eligible("KR", "아이스 카페라떼", "拿铁"))
        self.assertFalse(eligible("US", "steak", "Rib Steak Sandwich"))
        self.assertFalse(eligible("US", "Buffalo wings", "Wings"))
        row = {"provider": "naver", "id": "3", "food_match": {"basis": "option"}}
        apply([row], "KR", "삼계탕", {"KR/naver/3/삼계탕": {"title": "삼계탕", "day": "2026-12-30"}},
              date(2026, 12, 30))
        self.assertEqual(row["food_match"], {"basis": "option"})

    def test_explicitly_unavailable_dishes_and_flavored_products_are_not_evidence(self):
        for market, term, title in (
            ("TW", "牛肉麵", "牛肉麵風味洋芋片"),
            ("TW", "牛肉麵", "不提供牛肉麵"),
            ("TW", "牛肉麵", "牛肉麵 不供應"),
            ("US", "Buffalo wings", "No Buffalo Wings"),
            ("US", "Buffalo wings", "Buffalo Wings unavailable"),
            *(("KR", "아이스 아메리카노", "아이스 아메리카노 " + suffix) for suffix in
              ("없음", "맛 젤리", "판매 종료", "미판매", "제공 안 함")),
        ):
            self.assertFalse(eligible(market, term, title), title)
            row = {"provider": "naver", "id": "3", "url": "https://example.org/3"}
            apply([row], market, term, {f"{market}/naver/3/{term}": {"title": title, "day": "2026-12-30"}},
                  date(2026, 12, 31))
            self.assertNotIn("food_match", row)
        for market, term, title in (
            ("TW", "牛肉麵", "風味牛肉麵"),
            ("US", "Buffalo wings", "No. 1 Buffalo Wings"),
            ("KR", "아이스 아메리카노", "No sugar Iced Americano"),
            ("KR", "아이스 아메리카노", "아이스 아메리카노 무설탕"),
            ("KR", "아이스 아메리카노", "아이스 아메리카노 (설탕 없음)"),
            ("KR", "삼계탕", "土俗村参鸡汤"),
        ):
            self.assertTrue(eligible(market, term, title), title)

    def test_unverified_link_is_not_used_or_learned(self):
        rows = [{"provider": "naver", "id": "3", "url": "https://example.org/3", "link_status": s}
                for s in ("stale", "unconfirmed", "withdrawn", "verified", None)]
        entries = {"KR/naver/3/삼계탕": {"title": "삼계탕", "day": "2026-12-30"}}
        apply(rows, "KR", "삼계탕", entries, date(2026, 12, 31))
        self.assertEqual(["food_match" in row for row in rows], [False, False, False, True, True])
        panel = evidence("KR", {"restaurants": rows}, ("Seoul", "삼계탕", "서울", "삼계탕"))
        self.assertEqual([r["rank"] for r in panel["branches"]], [4, 5])

    def test_only_unverified_healthy_branches_enter_budget(self):
        gaps = [{"branch": "KR/naver/123", "rank": 1}, {"branch": "KR/kakao/123", "rank": 2}]
        report = {"quality": {"KR/삼계탕/search": {"branches": gaps}, "KR/삼계탕/recommend": {"branches": gaps}},
                  "providers": {"naver": "ok", "kakao": "blocked"}}
        self.assertEqual(targets(report, {}, {"samgyetang": 0}, set()), {"KR/naver/123": {"삼계탕"}})

    def test_priority_markets_share_the_branch_budget(self):
        from collections import Counter
        quality = {"KR/삼계탕/search": {"branches": [{"branch": f"KR/naver/{i}", "rank": 1} for i in range(1, 9)]},
                   "JP/寿司/search": {"branches": [{"branch": "JP/tabelog/a", "rank": 5}]},
                   "US/steak/search": {"branches": [{"branch": "US/opentable/b", "rank": 5}]},
                   "TW/牛肉麵/search": {"branches": [{"branch": "TW/inline/c", "rank": 5}]}}
        report = {"quality": quality, "providers": dict.fromkeys(("naver", "tabelog", "opentable", "inline"), "ok")}
        with patch("learn_menu_gaps.LIMIT", 4):
            chosen = targets(report, {}, Counter(), set())
            self.assertEqual(set(chosen), {"KR/naver/1", "JP/tabelog/a", "US/opentable/b", "TW/inline/c"})
            report["providers"]["inline"] = "blocked"
            chosen = targets(report, {}, Counter(), set())
            self.assertEqual(len(chosen), 4)
            self.assertNotIn("TW/inline/c", chosen)

    def test_priority_market_extra_terms_require_exact_evidence(self):
        from daily_learning import panel
        labels = set(dict(panel()))
        for market, term, title, invalid in (("JP", "ラーメン", "らーめん", "ラーメン sauce"),
                ("JP", "焼鳥", "焼き鳥", "焼き鳥風味"),
                ("US", "burger", "hamburger", "burger sauce"),
                ("TW", "滷肉飯", "魯肉飯", "滷肉飯套餐")):
            self.assertIn(f"{market}/{term}/search", labels)
            self.assertIn(f"{market}/{term}/recommend", labels)
            self.assertTrue(eligible(market, term, title), (market, term, title))
            self.assertFalse(eligible(market, term, invalid), (market, term, invalid))

    def test_search_provider_scope_and_snapshot_do_not_mix_sources(self):
        from tabetai.cli import _Commands
        from datetime import datetime, timezone
        current = datetime.now(timezone.utc).date().isoformat()
        row = {"id": "123", "url": "https://tabelog.com/tokyo/123/"}
        entries = {"JP/tabelog/123/ラーメン": {"day": current, "title": "ラーメン"}}
        opts = SimpleNamespace(market="JP", keyword="ラーメン", genre=None, provider="tabelog")
        commands = _Commands()
        with patch.object(commands, "_search_unfiltered", return_value={"provider": "tabelog", "results": [dict(row)]}), \
             patch("tabetai.providers.learned_menu.read", return_value=entries):
            result = commands._search(opts)
            self.assertTrue(result["results"][0]["food_match"]["learned"])
        with patch.object(commands, "_search_unfiltered", return_value={"provider": "tabelog", "results": [dict(row)]}), \
             patch("tabetai.providers.learned_menu.read", side_effect=AssertionError("offline snapshot")) as read:
            opts.snapshot = "snapshot.json"
            self.assertNotIn("food_match", commands._search(opts)["results"][0])
            read.assert_not_called()
        foreign = dict(row, provider="hotpepper")
        apply([foreign], "JP", "ラーメン", entries, provider="tabelog")
        self.assertNotIn("food_match", foreign)

    def test_shared_title_feed_denied_even_if_legacy_cache_or_env_enabled(self):
        import os
        query = SimpleNamespace(market="KR", keyword="삼계탕")
        with patch.dict(os.environ, {"TABETAI_MENU_RELEASE": "1"}), \
                patch("tabetai.providers.transport.disk_cache.DiskCache.read_json",
                      side_effect=AssertionError("legacy cache must not be read")) as cache, \
                patch("tabetai.providers.venue_index.urlopen",
                      side_effect=AssertionError("legacy feed must not be requested")) as get:
            self.assertEqual(learned_menu.read(query), {})
            cache.assert_not_called()
            get.assert_not_called()

    def test_scheduled_branch_title_recheck_denied_before_loading_legacy_study(self):
        from learn_menu_gaps import run
        with patch("learn_menu_gaps.call", side_effect=AssertionError("no shared title API")) as call, \
                patch("learn_menu_gaps.study", side_effect=AssertionError("no marketplace recheck")) as study:
            run()
            call.assert_not_called()
            study.assert_not_called()

    def test_paired_replay_excludes_failed_reads_and_direct_hits(self):
        from collections import Counter
        from learn_menu_gaps import study
        data = {"day": "2026-12-31", "providers": {"naver": "ok"}, "quality": {
            "KR/삼계탕/search": {"menu_titles": 0, "branches": [{"branch": "KR/naver/3", "rank": 1}]},
            "KR/삼계탕/recommend": {"menu_titles": 1, "branches": [
                {"branch": "KR/naver/3", "rank": 1, "title": "参鸡汤"}]}}}
        with patch("learn_menu_gaps.priorities", return_value=(Counter(), set(), {})):
            result = study(data, {}, date(2026, 12, 31), lambda _: [("KR/naver/3", [{"name": "参鸡汤"}])])
            self.assertEqual(result["paired"], {"KR/삼계탕/search": [0, 1], "KR/삼계탕/recommend": [1, 1]})
            active = {"KR/naver/3/삼계탕": {"day": "2026-12-30", "title": "参鸡汤"}}
            result = study(data, active, date(2026, 12, 31), lambda _: [("KR/naver/3", [])])
            self.assertEqual(result["missing"], [])
            self.assertEqual(result["paired"]["KR/삼계탕/search"], [1, 1])
