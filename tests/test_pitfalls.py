"""Pitfall regressions: Japan-time dates, safe removal, expired waitlist."""
import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.application.workspace import _remove_unique, waitlist


class RemoveUniqueTest(unittest.TestCase):
    def test_substring_matching_many_removes_nothing(self):
        items = [{"name": "Sushi A Ginza"}, {"name": "Sushi A Shinjuku"}]
        with self.assertRaises(ValueError):
            _remove_unique(items, None, "Sushi A", "favorite")
        self.assertEqual(len(items), 2)

    def test_exact_name_wins(self):
        items = [{"name": "Sushi A"}, {"name": "Sushi A Ginza"}]
        removed = _remove_unique(items, None, "Sushi A", "favorite")
        self.assertEqual([x["name"] for x in removed], ["Sushi A"])
        self.assertEqual(len(items), 1)

    def test_bad_index_and_no_match(self):
        with self.assertRaises(ValueError):
            _remove_unique([{"name": "x"}], 5, None, "favorite")
        with self.assertRaises(ValueError):
            _remove_unique([{"name": "x"}], None, "y", "favorite")


class WaitlistExpiryTest(unittest.TestCase):
    def test_expired_entry_not_queried(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "w.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"waitlist": [{"name": "Old", "url": None, "area": None,
                                         "date": "2020-01-01", "time": "19:00",
                                         "people": 2, "status": "watching"}]}, f)
            def boom(_args):
                raise AssertionError("expired entry must not be queried")
            out = waitlist(argparse.Namespace(file=path, locale="tw",
                                              wait_cmd="check", index=None),
                           check_availability=boom)
            self.assertEqual(out["results"][0]["availability_status"], "expired")
            self.assertEqual(out["results"][0]["action"], "expired_remove_watch")


if __name__ == "__main__":
    unittest.main()
