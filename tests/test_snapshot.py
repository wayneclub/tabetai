"""Directory preview never falls back to HTTP or presents saved availability."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.application.search.snapshot import MAX_AGE_SECONDS, run_search


class SnapshotTest(unittest.TestCase):
    def arguments(self, **updates):
        return argparse.Namespace(**({"area": "Ginza", "keyword": None, "genre": "sushi",
                                      "locale": "en", "min_rating": 3.6, "pages": 1, "limit": 3,
                                      "max_lunch_budget": None, "vacancy_date": None,
                                      "vacancy_time": None, "people": None, "snapshot": None,
                                      "save_snapshot": None} | updates))

    def test_hit_keeps_only_directory_data_and_never_calls_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "search.json"
            provider = Mock(return_value={"results": [{"name": "Sample",
                "url": "https://tabelog.com/en/tokyo/12345678/", "rating": 3.8,
                "available_times": ["12:00"], "available": True}]})
            self.assertTrue(run_search(self.arguments(save_snapshot=path), provider)["snapshot_saved"])
            snapshot = run_search(self.arguments(snapshot=path), provider)
            provider.assert_called_once()
            self.assertEqual(snapshot["availability_status"], "not_checked")
            self.assertEqual(snapshot["results"], [{"name": "Sample",
                "url": "https://tabelog.com/en/tokyo/12345678/", "rating": 3.8}])

            record = json.loads(path.read_text())
            record["saved_at"] = time.time() - MAX_AGE_SECONDS - 10
            path.write_text(json.dumps(record))
            self.assertEqual(run_search(self.arguments(snapshot=path), provider)["reason"], "expired_snapshot")
            self.assertEqual(run_search(self.arguments(snapshot=path, area="Shinjuku"), provider)["reason"], "different_query")
            provider.assert_called_once()

    def test_missing_and_dated_preview_do_not_call_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missing.json"
            provider = Mock(side_effect=AssertionError("unexpected live lookup"))
            self.assertEqual(run_search(self.arguments(snapshot=path), provider)["status"], "cache_miss")
            with self.assertRaises(ValueError):
                run_search(self.arguments(snapshot=path, vacancy_date="2027-01-05"), provider)
            provider.assert_not_called()

    def test_snapshot_disabled_by_default(self):
        provider = Mock(return_value={"results": []})
        args = self.arguments()
        self.assertEqual(run_search(args, provider), {"results": []})
        provider.assert_called_once_with(args)
