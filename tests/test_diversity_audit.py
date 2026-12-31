"""Tests for the offline platform-penalty audit."""
from unittest import TestCase

from tools.diversity_audit import MODES, matched, rank, stability


def row(p, points, key, tier=0):
    return dict(provider=p, points=points, match=key, tie=key, tier=[tier], cuisine=0,
                chain=0, feed=p, reviews=200, rating=4, quality=.6)


class DiversityAudit(TestCase):
    def test_close_challenger_gets_priority_but_distant_one_does_not(self):
        rows = [row("A",80,1), row("A",70,2), row("B",68,3)]
        self.assertEqual(rank(rows,"adaptive"), [0,2,1])
        rows[2]["points"] = 66
        self.assertEqual(rank(rows,"adaptive"), [0,1,2])
        self.assertEqual(rank(rows,6), [0,2,1])

    def test_tiers_and_first_choice_are_invariant(self):
        rows = [row("A",80,1), row("A",70,2), row("B",99,3,1)]
        for mode in MODES:
            self.assertEqual(rank(rows,mode), [0,1,2])

    def test_movement_is_not_replacement(self):
        rows = [row("A",80,1), row("B",79,2), row("C",75,3)]
        self.assertEqual(stability(rows,rows,[0,1],[1,0]), dict(matched=3, flips=0, moves=2))
        self.assertEqual(stability(rows,rows,[0,1],[0,2])["flips"], 2)

    def test_close_comparisons_require_equal_tier_and_known_counts(self):
        rows = [row("A",80,1), row("B",79,2), row("C",80,3,1), row("D",80,4)]
        rows[3]["reviews"] = None
        scores = matched(rows,[0])
        self.assertEqual(set(scores), {"A","B"})
        self.assertEqual((scores["A"]["wins"], scores["B"]["losses"]), (1,1))
