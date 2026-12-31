from unittest import TestCase

from tools.signal_audit import measure, removal


class SignalAudit(TestCase):
    def test_unknown_and_insufficient_do_not_count_as_controls(self):
        result = measure([{}, {"stats": {"known_history": 9, "signals": []}},
                          {"stats": {"known_history": 10, "limited_history": 8,
                                     "signals": ["limited_history"]}}])
        self.assertEqual(result["candidates"], 3)
        self.assertEqual(result["limited_history_tested"], 1)
        self.assertEqual(result["limited_history_unmeasurable"], 1)
        self.assertEqual(result["multi_tested"], 0)

    def test_deleting_one_low_history_review_can_cross_threshold(self):
        self.assertEqual(removal(dict(known_history=15, limited_history=12), "limited_history"), "fragile")
        self.assertEqual(removal(dict(known_history=15, limited_history=13), "limited_history"), "stable")

    def test_complete_period_with_no_burst_is_measurable(self):
        result = measure([{"stats": dict(week=0, signals=[], votes=120, top_votes=118)}])
        self.assertEqual((result["burst_tested"], result["burst"], result["multi_tested"]), (1, 0, 1))
