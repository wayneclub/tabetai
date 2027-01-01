"""The daily runner exports only fixed-panel evidence and complete validated menus."""
import json
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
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

    def claim(self):
        return dict(day="2027-01-01", lease="synthetic",
                    cases=daily.manifest()["cases"], providers=daily.manifest()["providers"],
                    sources=[], prior={}, aggregate_only=True)

    def test_daily_panel_requires_exact_aggregate_contract(self):
        claim = self.claim()
        self.assertEqual(len(daily.leased_panel(claim)), 54)
        for bad in ({}, dict(claim, cases=claim["cases"][:-1]), dict(claim, aggregate_only=False),
                    dict(claim, providers=claim["providers"][:-1]),
                    dict(claim, cases=claim["cases"][:-1]+[claim["cases"][0]]),
                    dict(claim, sources=["https://example.invalid"]), dict(claim, prior={"source": "hash"})):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                daily.leased_panel(bad)
        with patch.object(daily, "call", return_value={"day":claim["day"], "lease":"old"}) as call, \
                patch.object(daily.subprocess, "run") as probes, patch.object(daily, "trial") as trial:
            self.assertEqual(daily.run(), 1)
            call.assert_called_once_with("/claim", {})
            probes.assert_not_called()
            trial.assert_not_called()

    def test_aggregate_rejects_inconsistent_counts_and_never_keeps_raw_evidence(self):
        valid = dict(count=2, menu_titles=1, base=0, delivery=1, options=0, location=2,
                     distinct_urls=2, provider="kakao", seconds=0.5,
                     branches=[{"id":"private_branch", "title":"source text"}], fallback="private")
        self.assertEqual(daily.aggregate(valid), {k:v for k,v in valid.items() if k not in ("branches", "fallback")})
        for bad in (dict(valid, count=True), dict(valid, menu_titles=3), dict(valid, delivery=2),
                    dict(valid, base=2), dict(valid, distinct_urls=3), {"error":"raw detail"}, None):
            self.assertEqual(daily.aggregate(bad), {"error":"trial_failed"})

    def test_actual_runner_sends_counts_only_and_does_not_fetch_official_menus(self):
        claim = self.claim()
        valid = dict(count=1, menu_titles=1, base=0, delivery=0, options=0, location=1, distinct_urls=1,
                     branches=[{"id":"not sent"}], menu="not sent")
        def probes(args, **kwargs):
            self.assertNotIn("LEARN_KEY", kwargs["env"])
            Path(args[-1]).write_text(json.dumps({k:["ok", "not sent"] for k in claim["providers"]}))
            return SimpleNamespace(returncode=0)
        with patch.object(daily, "call", side_effect=[claim, {"errors": 0}]) as call, \
                patch.object(daily.subprocess, "run", side_effect=probes), \
                patch.object(daily, "trial", return_value=valid) as trial, \
                patch.object(daily, "menus", side_effect=AssertionError("raw menu fetch")), \
                patch("builtins.print"):
            self.assertEqual(daily.run(), 0)
        self.assertEqual(trial.call_count, 54)
        self.assertTrue(all(not c.kwargs for c in trial.call_args_list))
        route,payload=call.call_args_list[-1].args
        self.assertEqual(route,"/complete")
        self.assertEqual(payload["menus"], {})
        self.assertEqual(set(payload["quality"]), set(claim["cases"]))
        self.assertTrue(all(set(row)==set(daily.COUNTERS) for row in payload["quality"].values()))
