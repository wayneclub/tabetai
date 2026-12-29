"""Offline checks for lower-count shadow comparisons."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tools.review_probes import Traffic, choose, compete


def venue(i, count=100):
    return dict(url=str(i), reviews=count, rating=4.5, reputation={"source": "example"})


class ReviewProbeTests(TestCase):
    def test_preserve_first_five_and_exclude_unknown_small_and_duplicate(self):
        base = [venue(i) for i in range(5)]
        rest = [venue(i, n) for i, n in enumerate([0, 19, 20, 99, 100], 5)]
        slate = SimpleNamespace(pool=base + rest + [venue(1, 40)], pool_all=[],
                                summary={"rating_threshold_used": 3}, ctx=None, tier=lambda r: 0)
        with patch("tools.review_probes._score", return_value=1), patch("tools.review_probes.Cooldown") as cooldown:
            cooldown.return_value.remaining.return_value = 0
            cooldown.return_value.refused.return_value = False
            protected, options, audit = choose(SimpleNamespace(args=None), slate)
        self.assertEqual(base, protected)
        self.assertEqual(options, rest[2:4])
        self.assertEqual(audit["unknown"], {"example": 1})

    def test_require_completed_network_read_and_protect_tiers(self):
        traffic = Traffic()
        base = [venue(i) for i in range(5)]
        extras = [venue(5, 30), venue(6, 50)]
        items = [(r, {}, None, None, i) for i, r in enumerate(base + extras)]
        traffic.ends = {str(i): i for i in range(7)}
        traffic.calls["6"] = 3

        def replay():
            return compete(base, extras, items, lambda x: x[0], lambda x: x[4],
                           lambda x: (x[4] == 6, False), traffic)

        arms = replay()["arms"]
        self.assertEqual(arms[1]["readable"], 0)
        self.assertEqual(arms[2]["requests"], 3)
        self.assertEqual(arms[2]["tail_ms"], 2000)
        self.assertEqual(arms[2]["menu"], 0)
        self.assertEqual(arms[2]["overlap"], 5)
        traffic.calls["5"] = 1
        self.assertEqual(replay()["arms"][1]["overlap"], 4)
        items[0][1]["_enrich_failed"] = True
        self.assertFalse(replay()["complete"])
        self.assertNotIn("overlap", replay()["arms"][2])
