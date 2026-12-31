"""The daily runner exports only fixed-panel evidence and complete validated menus."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "src")]
import daily_learning as daily


class DailyLearningTest(unittest.TestCase):
    def test_manifest_matches_probe_and_panel_definitions(self):
        self.assertEqual(daily.manifest(), json.loads((ROOT / "infra/learn/manifest.json").read_text()))

    def test_evidence_omits_unknown_ids_and_unrelated_fields(self):
        row = {"provider": "kakao", "id": "123", "address": "Example", "url": "https://example.org",
               "food_match": {"item": "아이스 아메리카노", "basis": "menu"}}
        data = {"results": [row, dict(row, id="https://example.org/")]}
        case = ("서울", "아이스 아메리카노", "서울", "아이스 *아메리카노")
        self.assertEqual(daily.evidence("KR", data, case)["branches"], [
            {"id": "123", "provider": "kakao", "title": "아이스 아메리카노", "rank": 1, "basis": "menu"}])

    def test_unchanged_titles_skip_upload_and_missing_anchor_requires_review(self):
        page = ("https://example.org", ("titles", ["Steak"]))
        with patch.object(daily.official, "read", return_value='<div class="food-item-title">Steak</div>'):
            first = daily.menu(page, None)
            self.assertEqual(daily.menu(page, first["digest"]), {"digest": first["digest"]})
        with patch.object(daily.official, "read", return_value='<div class="food-item-title">Pie</div>'):
            self.assertEqual(daily.menu(page, None), {"error": "review"})

    def test_daily_panel_negotiates_before_worker_upgrade(self):
        legacy = daily.leased_panel({})
        self.assertEqual(len(legacy), 46)
        self.assertNotIn("JP/ラーメン/search", legacy)
        modern = daily.leased_panel({"cases": daily.manifest()["cases"]})
        self.assertEqual(len(modern), 54)
        with self.assertRaises(ValueError):
            daily.leased_panel({"cases": ["JP/ramen/search"]})
