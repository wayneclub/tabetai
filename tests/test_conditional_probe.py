"""Conditional waits, with no network."""
from pathlib import Path
import sys
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tools.conditional_probe import evidence
from tools.conditional_replay import replay


class ConditionalTests(TestCase):
    def test_inactive_matcher_is_not_a_menu_match(self):
        def priority(n):
            return (False, n)

        self.assertIsNone(evidence([False] * 5, priority))
        self.assertIsNone(evidence([0] * 4, priority))
        self.assertEqual(evidence([0, 0, 1, 2, 3, 0], priority), 2)

    def test_deadline_does_not_refund_work(self):
        case = dict(city="Bangkok", market="TH", genre="pizza", wall=8,
                    probes=dict(cap=None, provider="wongnai", status="read", ms=750,
                                requests=2, before=1, after=2, entered=True, first=True))
        self.assertEqual(replay(case, 0)["requests"], 0)
        short = replay(case, 500)
        self.assertEqual((short["requests"], short["gain"], short["wait_ms"]), (2, 0, 500))
        self.assertEqual(replay(case, 750)["gain"], 1)
        self.assertEqual(replay(case, None)["first"], 1)
        case["probes"]["cap"] = 500
        with self.assertRaises(ValueError):
            replay(case, 1000)
