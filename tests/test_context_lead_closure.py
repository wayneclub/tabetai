"""Flexible general leads must respect closures even without a requested time."""

from unittest import TestCase

from test_context_direction_routing import CASES, QueryCatalog, argv, context, parsed


class GeneralLeadClosureTest(TestCase):
    def test_lead_closures_do_not_require_a_clock(self):
        market = CASES[-1]
        args = parsed(argv(market, "--context-direction", market[-1], "--context-flexible"))
        ranker = context(args)
        query = type("FixtureQuery", (), {"keyword": ""})()
        row = QueryCatalog().search(query)[0]
        self.assertIsNotNone(ranker.general_alternative(row, {}))
        for page in ({"closed": "Temporarily Closed"}, {"google": {"hours": "permanently closed"}}):
            self.assertIsNone(ranker.general_alternative(row, page))
        args.date = "2027-01-02"
        page = {"counterpart_hours": [{"provider": "tabelog", "closed": "12/31~1/3休業"}]}
        self.assertIsNone(ranker.general_alternative(row, page))
        args.date = "2027-01-10"
        self.assertIsNotNone(ranker.general_alternative(row, page))
