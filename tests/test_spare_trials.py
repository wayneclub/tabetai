"""Candidate eligibility, deadline and request accounting on fixed anonymous rows."""
from unittest import TestCase

from tools.spare_trials import eligible, measurable, outcome


class SpareTrials(TestCase):
    def test_only_unscheduled_uncached_rows_in_original_range(self):
        rows = [dict(id=i, url=f"/{i}", provider="yelp") for i in range(1, 12)]
        rows[5]["_review_stats"] = {"records": 3}
        rows[7]["id"] = 2
        rows[8]["rating_source"] = "linked"
        self.assertEqual(list(eligible(rows, {"/7"}, "US")), [(10, rows[9])])
        self.assertEqual(list(eligible(rows[:5], set(), "US")), [])

    def test_same_window_late_reads_cost_requests_without_credit(self):
        rows = [dict(known=(i==7), checks=2 if i==7 else 0) for i in range(10)]
        trials = [dict(requests=3, stats=True, checks=2, flags=0, on_time=False, ms=201),
                  dict(requests=2, stats=True, checks=1, flags=0, on_time=True, ms=99)]
        data = dict(market="US", size=10, arm=2, prepare_ms=100, probes=trials, pool=rows)
        self.assertEqual(outcome(data, 0)["requests"], 0)
        first = outcome(data, 1)
        self.assertEqual((first["gained"], first["requests"], first["late_requests"]), (0, 3, 3))
        both = outcome(data, 2)
        self.assertEqual((both["gained"], both["requests"], both["gained_eligible"]), (1, 5, 0))
        self.assertEqual(both["exposed_tail_ms"], 101)
        self.assertEqual(both["existing_eligible"], 1)
        with self.assertRaises(ValueError):
            outcome(data, 3)

    def test_no_eligible_store_and_incomplete_evidence(self):
        data = dict(market="JP", size=2, pool=[], arm=2, prepare_ms=11, probes=[])
        self.assertEqual(outcome(data, 2)["exposed_tail_ms"], 0)
        self.assertEqual(measurable({"records": 400}), 0)
        self.assertEqual(measurable(dict(long_texts=3, known_history=10, votes=100)), 3)

    def test_long_card_load_cannot_extend_partner_budget(self):
        trial = dict(requests=2, stats=True, checks=2, flags=0, on_time=True, ms=7000)
        data = dict(market="JP", size=8, pool=[], arm=1, prepare_ms=14000, probes=[trial])
        result = outcome(data, 1)
        self.assertEqual(result["gained"], 0)
        self.assertEqual(result["late_requests"], 2)
        self.assertEqual(result["exposed_tail_ms"], 0)

    def test_only_subsequent_searches_count_as_reuse(self):
        import json
        from pathlib import Path
        import tempfile
        from tools.spare_trials import panel_rows

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "panel"
            folder.mkdir()
            (folder / "orders.json").write_text(json.dumps({"US": [1, 0, 2]}))
            for arm in range(3):
                path = folder / str(arm)
                path.mkdir()
                probe = dict(requests=1, stats=True, checks=2, flags=0, on_time=True, ms=10, rank=6)
                data = dict(market="US", arm=arm, prepare_ms=100, size=6, pool=[],
                            probes=[probe] if arm else [], top=["x"] if not arm else [None],
                            ids=[None]*5+["x"], total_ms=100+arm)
                (path / "US.json").write_text(json.dumps(data))
            _, first, last = panel_rows(Path(tmp))
            self.assertEqual((first["seen_again_ids"], first["seen_again_top"]), (1, 1))
            self.assertEqual((last["followable"], last["seen_again_ids"]), (0, 0))
            self.assertEqual(last["delta_total_ms"], 2)
