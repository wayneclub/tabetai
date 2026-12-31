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

    def test_only_unverified_healthy_branches_enter_budget(self):
        gaps = [{"branch": "KR/naver/123", "rank": 1}, {"branch": "KR/kakao/123", "rank": 2}]
        report = {"quality": {"KR/삼계탕/search": {"branches": gaps}, "KR/삼계탕/recommend": {"branches": gaps}},
                  "providers": {"naver": "ok", "kakao": "blocked"}}
        self.assertEqual(targets(report, {}, {"samgyetang": 0}, set()), {"KR/naver/123": {"삼계탕"}})

    def test_feed_failure_leaves_bundled_data_usable(self):
        query = SimpleNamespace(market="KR", keyword="삼계탕")
        with patch.object(learned_menu.CACHE, "read_json", return_value=None), \
                patch.object(learned_menu, "urlopen", side_effect=TimeoutError) as get:
            self.assertEqual(learned_menu.read(query), {})
            self.assertEqual(get.call_args.args[0].full_url, learned_menu.URL)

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
