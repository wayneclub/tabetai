"""Counterfactual ranking on source-local evidence and unambiguous identifiers."""
from collections import defaultdict
from unittest import TestCase

from tools.platform_audit import keyed, marginal, rank, score
from tabetai.domain.discovery_rank import reputation
from tabetai.providers.registry import rating_scales


class PlatformAudit(TestCase):
    def test_never_pair_duplicates_or_missing_identity(self):
        self.assertEqual(keyed([dict(match=k) for k in (None, "a", "a", "b")]), {"b": 3})

    def test_replay_diversity_never_overrides_tier(self):
        rows = [dict(provider=p, points=v, tier=t, chain=0, cuisine=0, tie=i,
                     rating=4, quality=.6, volume=.5, reviews=100) for i, (p,v,t) in
                enumerate([("a",60,0), ("a",58,0), ("b",54,0), ("c",80,1)])]
        self.assertEqual(rank(rows, "base"), [0, 2, 1, 3])
        self.assertEqual(rank(rows, "step0"), [0, 1, 2, 3])

    def test_missing_count_adjustment_excludes_no_rating_and_explicit_zero(self):
        for rating, count, loss in ((4,None,2.5),(4,0,0),(None,None,0)):
            row = dict(quality=.5, volume=.5, rating=rating, reviews=count)
            self.assertAlmostEqual(score(row, "base")-score(row, "missing25"), loss)

    def test_sweep_restores_peers_for_each_candidate(self):
        rows = [dict(provider="google_maps", rating=4.5, reviews=n) for n in range(100,110)]
        reputation(rows, "", rating_scales())
        items = [dict(provider=r["provider"],feed=r["provider"],**r["reputation"]) for r in rows]
        effects = defaultdict(list)
        marginal(items, effects)
        self.assertEqual(len(effects["ALL",5000]), 10)
        self.assertTrue(all(v < 0 for v in effects["ALL",1]))
