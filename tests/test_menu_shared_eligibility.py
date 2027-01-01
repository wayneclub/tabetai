"""The offline shared-translation projection never operates on a real source."""
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from tools import benchmark_menu_shared_eligibility as bench


class MenuSharedEligibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result=bench.benchmark()

    def test_deterministic_synthetic_cohorts_and_denominators(self):
        self.assertEqual(self.result["kind"],"synthetic_offline_shadow_ceiling")
        self.assertEqual(self.result["rights_evidence"],"no_demonstrated_real_menu_translation_grants")
        self.assertEqual(self.result["shared_service"],"not_implemented")
        self.assertEqual(self.result["actual_network_requests"],0)
        self.assertEqual(self.result["actual_model_calls"],0)
        self.assertEqual(self.result["locales"],list(bench.LOCALES))
        self.assertEqual(set(self.result["markets"]),set(bench.MARKETS))
        for scenario,expected_hits,projected_batches,expected_bytes in zip(self.result["scenarios"],(0,42,112),(48,42,32),(0,20606,55002),strict=True):
            with self.subTest(overlap=scenario["fixture_overlap_pct"]):
                row=scenario["totals"]
                self.assertEqual(row["requests"],80)
                self.assertEqual(row["field_occurrences"],1280)
                self.assertEqual(row["unique_request_fields"],720)
                self.assertEqual(row["residual"],336)
                self.assertEqual(row["eligible_residual"],252)
                self.assertEqual(row["denied_no_grant"],84)
                self.assertEqual(row["shadow_hits"],expected_hits)
                self.assertEqual(row["projected_residual"],336-expected_hits)
                self.assertEqual(row["shadow_key_builds"],252)
                self.assertEqual(row["baseline_batches"],48)
                self.assertEqual(row["projected_batches"],projected_batches)
                # Nested options carry a 44-byte locale-policy discriminator
                # (two option fields × 48 baseline batches). Field/batch
                # counts and rights outcomes above must remain identical.
                self.assertEqual(row["baseline_prompt_bytes"],165456)
                self.assertEqual(row["saved_prompt_bytes"],expected_bytes)
                self.assertEqual(row["oracle_conflicts"],0)
                self.assertEqual(scenario["phases"]["warm"]["residual"],0)
                self.assertEqual(sum(x["residual"] for x in scenario["by_target"].values()),336)
                self.assertEqual(sum(x["shadow_hits"] for x in scenario["by_market"].values()),expected_hits)
        # The report is aggregate-only: no fixture menu, source URL, grant or key.
        encoded=json.dumps(self.result,ensure_ascii=False)
        self.assertNotIn("authored-fixture.invalid",encoded)
        self.assertNotIn("Fixture seasonal special",encoded)
        self.assertNotIn("fixture:",encoded)
        self.assertNotRegex(encoded,r"[0-9a-f]{64}")

    def test_scope_locale_expiry_and_unresolved_controls(self):
        rows=self.result["controls"]
        for key in ("different_branch","different_market","different_channel","different_service_schedule",
                    "different_source_scope","different_target_locale","different_source_locale",
                    "different_grant_partition","simplified_target_new_profile","shadow_expiry","local_expiry"):
            self.assertEqual(rows[key]["shadow_hits"],0,key)
        self.assertEqual(rows["same_profile_price_only"]["residual"],0)
        self.assertEqual(rows["independent_profile_price_only"]["shadow_hits"],rows["independent_profile_price_only"]["residual"])
        self.assertEqual(rows["shadow_expiry"]["shadow_expired"],7)
        self.assertEqual(rows["local_before_expiry"]["residual"],0)
        self.assertGreater(rows["local_expiry"]["residual"],0)
        self.assertEqual(rows["semantic_same_key_conflict"]["oracle_conflicts"],1)
        self.assertEqual(rows["special_unresolved_replay"]["unresolved"],3)
        self.assertLess(rows["special_unresolved_replay"]["shadow_hits"],rows["special_unresolved_replay"]["residual"])
        self.assertEqual(rows["multi_batch_independent"]["saved_batches"],2)
        self.assertEqual(rows["multi_batch_independent"]["projected_batches"],0)
        for mode in ("none","revoked","expired","wrong_scope","wrong_branch","wrong_provider","wrong_locale","not_started","no_shared_use","reactivation_blocked_revoked","reactivation_blocked_expired"):
            row=rows["grant_"+mode]
            self.assertGreater(row["residual"],0)
            self.assertEqual(row["shadow_key_builds"],0,mode)
            self.assertEqual(row["shadow_hits"],0,mode)
            self.assertEqual(row["shadow_writes"],0,mode)

    def test_exact_food_positive_and_ambiguous_negative_controls(self):
        # The independent positive oracle is explicit in every locale.
        for source, text in bench.FOOD_LABELS.items():
            for target, expected in bench.FOOD_LABELS.items():
                with self.subTest(source=source,target=target):
                    self.assertEqual(bench.flow.exact_food_label(text,source,target),expected)
        self.assertIsNone(bench.flow.exact_food_label(bench.AMBIGUOUS_FOOD_LABEL,"en","ja"))
        row=self.result["controls"]["ambiguous_food_label"]
        self.assertEqual(row["food_known_fields"],0)
        self.assertEqual(row["residual"],8)
        self.assertEqual(row["unresolved"],1)
        self.assertEqual(row["shadow_key_builds"],0)
        self.assertEqual(row["shadow_hits"],0)
        self.assertEqual(row["shadow_writes"],0)

    def test_denials_and_unreviewed_answers_do_not_even_call_production_key_builder(self):
        shadow=bench.Shadow()
        cache=Mock()
        cache._translation_path.side_effect=AssertionError("denied shadow attempted key construction")
        for mode in ("none","revoked","expired","wrong_scope","wrong_branch","wrong_provider","wrong_locale","not_started","no_shared_use"):
            case=bench.case_for("user","TW","en","branch",grant_mode=mode)
            entry=bench.slots(case,case.items)[0][3]
            stats=Counter()
            hit,write=shadow.probe(case,entry,bench.expected(case,entry),cache,1,stats)
            self.assertIsNone(hit)
            self.assertIsNone(write)
            self.assertEqual(stats["shadow_key_builds"],0)
        case=bench.case_for("user","TW","en","branch")
        entry=bench.slots(case,case.items)[0][3]
        for bad in (None,"unreviewed candidate",entry["text"]):
            hit,write=shadow.probe(case,entry,bad,cache,1,Counter())
            self.assertIsNone(hit);self.assertIsNone(write)
        cache._translation_path.assert_not_called()

    def test_actual_cache_identity_not_run_local_id_and_grant_partition(self):
        with TemporaryDirectory() as folder:
            replay=bench.Replay(Path(folder))
            original=bench.case_for("a","TW","en","branch")
            first,_=replay.play(original)
            self.assertGreater(first["shadow_writes"],0)
            other=bench.case_for("b","TW","en","branch",grant_mode="other")
            # Identical local translation identity, but a distinct grant scope
            # must not hit a translation approved under another grant.
            left=bench.slots(original,original.items)[0][3]
            right=bench.slots(other,other.items)[0][3]
            self.assertEqual(bench.residual_key(original,left),bench.residual_key(other,right))
            result,_=replay.play(other)
            self.assertEqual(result["shadow_hits"],0)
            known=bench.case_for("c","TW","en","branch")
            result,_=replay.play(known)
            self.assertGreater(result["shadow_hits"],0)

    def test_known_food_regression_cannot_inflate_shadow_residual(self):
        with TemporaryDirectory() as folder, patch.object(bench.flow,"exact_food_label",return_value=None):
            replay=bench.Replay(Path(folder))
            original=bench.case_for("a","JP","en","branch")
            with self.assertRaisesRegex(AssertionError,"deterministic label unexpectedly became residual"):
                replay.play(original)
            self.assertEqual(replay.shadow.entries,{})
