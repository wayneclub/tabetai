"""Fictional fixed-clock regressions of the policy, not historical opening records."""

from argparse import Namespace
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.integration.combined import completed
from tabetai.application.recommendation.alternatives import alternatives
from tabetai.application.recommendation.candidates import _Discovery
from tabetai.domain.visit_policy import assess_visit
from tests.test_holiday_now import DAY, OPEN, simulate


def request(day=DAY, clock="07:00", lang="en", genre=None):
    return Namespace(date=day, time=clock, market="US", lang=lang, limit=5, now=True, genre=genre)


def branch(n, **fields):
    return {"id": str(n), "provider": "opentable", "name": f"Sample {n}", "market": "US",
            "url": f"https://example.invalid/branch/{n}", "geo": {"lat": 34.1+n*.01, "lng": -118.2}, **fields}


class VisitPolicyTest(TestCase):
    def test_ordinary_positive_evidence_not_a_holiday_confirmation(self):
        row = branch(1, hours="Daily 06:00-20:00")
        found = assess_visit(row, {}, request())
        self.assertEqual(found["tier"], "check_first")
        self.assertEqual(found["open_then"]["status"], "unknown")
        self.assertEqual(set(found["risk_context"]), {"holiday", "early"})
        on_an_ordinary_day = assess_visit(row, {}, request("2027-01-08", "12:00"))
        self.assertEqual(on_an_ordinary_day["tier"], "confirmed")
        uncertain = branch(1, hours=row["hours"], dated_hours={"2027-01-08": {"status": "uncertain"}})
        self.assertEqual(assess_visit(uncertain, {}, request("2027-01-08", "12:00"))["tier"], "likely")

    def test_explicit_closed_conflicting_missing_and_after_last_order_are_not_leads(self):
        regular = "Daily 06:00-20:00"
        cases = [
            (branch(1, hours=regular, dated_hours={DAY: {"status": "closed"}}, available_times=["07:00"]), {}),
            (branch(2, hours=regular, dated_hours={DAY: OPEN}), {"google": {"dated_hours": {DAY: {"status": "closed"}}}}),
            (branch(3), {}),
            (branch(4, hours="Daily 06:00-20:00 L.O. 06:45"), {}),
            (branch(5, hours="Daily 10:00-20:00"), {}),
        ]
        for row, info in cases:
            with self.subTest(row=row["id"]):
                self.assertEqual(assess_visit(row, info, request())["tier"], "excluded")
        row = branch(6, hours=regular)
        verified_closed = {"provider": "yelp", "url": "https://example.invalid/yelp", "proven": True, "closed": "Permanently closed"}
        self.assertEqual(assess_visit(row, completed({}, [verified_closed]), request())["tier"], "excluded")

    def test_only_proven_branch_hours_help_and_no_known_closed_duplicate(self):
        row = branch(1)
        other = {"provider": "yelp", "url": "https://example.invalid/yelp", "hours": "Daily 06:00-20:00"}
        for page in (other, {**other, "same_place": True, "state": "failed"}):
            self.assertEqual(assess_visit(row, completed({}, [page]), request())["tier"], "excluded")
        proven = completed({}, [{**other, "same_place": True}])
        self.assertEqual(assess_visit(row, proven, request())["tier"], "check_first")
        closed = {**row, "dated_hours": {DAY: {"status": "closed"}}}
        output, _ = alternatives(request(), [], [(row, proven)], [(closed, {})], count=0)
        self.assertEqual(output, [])
        unlocated = branch(3, geo=None, hours="Daily 06:00-20:00")
        self.assertFalse(alternatives(request(), [], [(unlocated, {})], [], count=0)[0])

    def test_midnight_last_order_and_closing_margin(self):
        row = branch(1, hours="Daily 20:00-02:00")
        for clock in ("23:30", "00:30"):
            found = assess_visit(row, {}, request("2027-01-08", clock))
            self.assertEqual(found["tier"], "confirmed")
            self.assertIn("early" if clock == "00:30" else "late", found["risk_context"])
        found = assess_visit(row, {}, request("2027-01-08", "01:50"))
        self.assertIn("closing_soon", found["risk_context"])
        self.assertEqual(assess_visit(row, {}, request("2027-01-08", "02:00"))["tier"], "excluded")
        drinks = branch(2, hours="17:00 - 02:00 L.O. 料理23:00 飲品01:30")
        self.assertEqual(assess_visit(drinks, {}, request("2027-01-08", "23:30"))["tier"], "excluded")
        self.assertEqual(assess_visit(drinks, {}, request("2027-01-08", "23:30", genre="bar"))["tier"], "confirmed")

    def test_late_night_closed_examples_never_fill_the_ranks(self):
        # Three fictional dinner-only rows with ordinary early closing.
        rows = [branch(n, hours="Daily 17:00-23:00") for n in range(1, 4)]
        for row in rows:
            self.assertEqual(assess_visit(row, {}, request("2026-12-29", "01:00"))["tier"], "excluded")
        # A different fixture with evidence covering 23:00 on December 31.
        for n in range(1, 6):
            self.assertEqual(assess_visit(branch(n, hours="Daily 19:00-02:00"), {},
                                          request("2026-12-31", "23:00"))["tier"], "confirmed")

    def test_locale_and_maximum_never_change_the_evidence_tier(self):
        leads = [(branch(n, hours="Daily 06:00-20:00"), {}) for n in range(1, 7)]
        for language in ("en", "zh-TW", "zh-CN", "ja", "ko", "es"):
            with self.subTest(language=language):
                output, metrics = alternatives(request(lang=language), [], leads, [], count=4)
                self.assertEqual(len(output), 1)
                assessment = output[0]["visit_assessment"]
                self.assertEqual(assessment["tier"], "check_first")
                self.assertTrue(assessment["label"])
                self.assertNotIn("rank", output[0])
                self.assertNotIn("requested_slot", output[0])
                self.assertEqual(metrics["unfilled_confirmed"], 1)
        self.assertFalse(alternatives(request(), [], leads, [], count=5)[0])

    def test_now_does_not_expand_landmark_to_parent(self):
        class Catalog:
            filters_ayce = False
            def landmark(self, area):
                return {"area_path": "us/los-angeles/local"}
        candidate = type("Fixture", (), {})()
        candidate.catalog, candidate.page_history = Catalog(), [1]
        candidate.args = Namespace(area="Local", now=True)
        candidate.direction, candidate.ayce_mode = False, "any"
        candidate.pool_all, candidate.plan = [], Namespace(output_count=5)
        with patch("tabetai.application.recommendation.candidates.candidate_pool") as widen:
            _Discovery.widen(candidate)
        widen.assert_not_called()


class DeliveryTest(TestCase):
    def test_one_confirmed_three_separate_leads_in_cli_delivery(self):
        result, delivery = simulate(0, with_delivery=True)
        self.assertEqual(len(result["restaurants"]), 1)
        self.assertEqual(len(result["alternatives"]), 3)
        self.assertEqual(delivery["alternatives"], result["alternatives"])
        self.assertEqual(len(delivery["cards"]), 1)
        self.assertEqual(result["pick"]["name"], result["restaurants"][0]["name"])
        self.assertEqual(delivery["restaurants"][0]["open_then"]["status"], "open")
        self.assertTrue(all(row["visit_assessment"]["tier"] == "check_first" for row in delivery["alternatives"]))
        self.assertTrue(set(delivery["visit_actions"]) <= set(delivery["options"]))
        self.assertTrue(all(row["name"] != result["pick"]["name"] for row in result["alternatives"]))

    def test_zero_confirmed_still_delivers_checkable_candidates_or_explicit_choices(self):
        for hours, expected in (("Daily 06:00-20:00", 3), (None, 0)):
            result, delivery = simulate(0, has_seat=False, hours=hours, with_delivery=True)
            self.assertEqual(result["restaurants"], [])
            self.assertIsNone(result["pick"])
            self.assertEqual(len(delivery["alternatives"]), expected)
            self.assertEqual(delivery["cards"], [])
            self.assertTrue(delivery["visit_actions"])

    def test_explicit_confirmed_only_omits_leads_but_retains_the_choices(self):
        result, delivery = simulate(0, with_delivery=True, confirmed_only=True)
        self.assertEqual(len(result["restaurants"]), 1)
        self.assertEqual(delivery["alternatives"], [])
        self.assertEqual(len(delivery["visit_actions"]), 2)

    def test_five_confirmed_has_no_alternatives(self):
        result, delivery = simulate(4, with_delivery=True)
        self.assertEqual(len(result["restaurants"]), 5)
        self.assertEqual(delivery["alternatives"], [])
        self.assertEqual(result["visit_metrics"]["confirmed_count"], 5)
        self.assertTrue(all(r["visit_assessment"]["tier"] == "confirmed" for r in result["restaurants"]))
