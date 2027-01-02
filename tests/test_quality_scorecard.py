"""Contract and generation tests for the isolated, unpublished quality page."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import quality_scorecard as quality  # noqa: E402


def fixture():
    """Synthetic test data only; never a scorecard publication source."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    stamp = lambda value: value.isoformat().replace("+00:00", "Z")
    counts = {key: 0 for key in quality.COUNT_KEYS}
    counts.update(planned=11, captured=9, eligible=8, judged=7, excluded=1,
                  abstained=1, insufficient=1, checked_claims=20, unknown_claims=2,
                  exact_dish_planned=5, exact_dish_judged=2)
    return {
        "schema_version": 1, "kind": "public_quality_aggregate",
        "run_id": "synthetic-test-only", "run_kind": "synthetic",
        "release": {"version": "0.0.0", "sha": "a" * 40},
        "benchmark": {"dataset": "test-data-only", "rubric": "test-rubric-only",
                      "started_at_utc": stamp(now - timedelta(days=2)),
                      "ended_at_utc": stamp(now - timedelta(days=1)),
                      "expires_at_utc": stamp(now + timedelta(days=2))},
        "sections": [{
            "id": "fixture-JP", "lane": "fixture", "arm": "not_comparison",
            "market": "JP", "locale": "en", "task": "mixed", "unit": "queries",
            "platform": "fixture-host", "model": None,
            "conditions": {"session": "unknown", "tool_profile": None, "budget_profile": None},
            "source": {"kind": "test_fixture", "schema_version": 1,
                       "report_sha256": "b" * 64, "artifact_sha256": "c" * 64},
            "comparison_status": "not_comparison", "counts": counts,
            "metrics": [
                {"id": "evidence_actionable_all", "numerator": 4, "denominator": 11, "reason": None},
                {"id": "exact_dish_all", "numerator": 0, "denominator": 5, "reason": None},
                {"id": "verified_claim_precision", "numerator": None, "denominator": 20,
                 "reason": "withheld"},
            ],
        }],
    }


def observed_contract_fixture():
    """Hypothetical shape just for exercising the approval branch in memory."""
    data = fixture()
    data["run_kind"] = "observed"
    sec = data["sections"][0]
    sec["lane"] = "live"
    sec["source"]["kind"] = "live_evaluation"
    return data


def approval_for(data, digest, evidence_sha, review_sha):
    return {
        "schema_version": 1, "kind": "independent_aggregate_review",
        "scope": "public_quality_candidate", "aggregate_sha256": digest,
        "release_sha": data["release"]["sha"], "dataset": data["benchmark"]["dataset"],
        "report_sha256s": sorted({sec["source"]["report_sha256"] for sec in data["sections"]}),
        "evidence_receipt_sha256": evidence_sha, "human_review_receipt_sha256": review_sha,
        "reviewed_at_utc": data["benchmark"]["ended_at_utc"],
        "locales": quality.LANGS.copy(), "status": "reviewed_real_capture_and_public_rights",
    }


def comparator_fixture():
    data = observed_contract_fixture()
    one = data["sections"][0]
    one.update(lane="comparator", arm="tabi_skill", id="one", model="test-model",
               comparison_status="withheld")
    one["source"].update(kind="same_host_skill_comparator", schema_version=2)
    one["conditions"].update(session="fresh", tool_profile="test-tool", budget_profile="test-budget")
    other = deepcopy(one)
    other.update(arm="assistant_native", id="two")
    data["sections"].append(other)
    return data


class ContractTest(unittest.TestCase):
    def test_fixture_counts_and_unknown(self):
        data = fixture()
        self.assertEqual(quality.validate(data), data)

    def test_rejects_unrecognized_private_raw_fields(self):
        data = fixture()
        data["sections"][0]["raw_answers"] = ["test"]
        with self.assertRaises(ValueError):
            quality.validate(data)

    def test_rejects_untrusted_identifier_and_invalid_timestamp(self):
        for path, value in (("market", "<script>"), ("platform", "https://x.example"),
                            ("id", 'x" y')):
            data = fixture()
            data["sections"][0][path] = value
            with self.assertRaises(ValueError):
                quality.validate(data)
        data = fixture()
        data["benchmark"]["ended_at_utc"] = "2026-02-30T00:00:00Z"
        with self.assertRaises(ValueError):
            quality.validate(data)

    def test_rejects_bad_count_accounting(self):
        for key, value in (("planned", 5), ("captured", 100), ("eligible", True),
                           ("judged", 9), ("excluded", 0), ("abstained", 7),
                           ("insufficient", -1), ("exact_dish_planned", 99),
                           ("exact_dish_judged", 6)):
            with self.subTest(key=key):
                data = fixture()
                data["sections"][0]["counts"][key] = value
                with self.assertRaises(ValueError):
                    quality.validate(data)

    def test_rejects_bad_denominator_or_unlabeled_unknown(self):
        for key, value in (("numerator", -1), ("numerator", 9), ("numerator", None),
                           ("numerator", True), ("denominator", 9), ("denominator", 0),
                           ("reason", "not_measured")):
            with self.subTest(key=key):
                data = fixture()
                data["sections"][0]["metrics"][0][key] = value
                with self.assertRaises(ValueError):
                    quality.validate(data)

    def test_null_is_distinct_from_measured_zero(self):
        data = fixture()
        section = data["sections"][0]
        # No adjudicated exact-dish answer means no zero rate.
        section["counts"]["exact_dish_judged"] = 0
        with self.assertRaises(ValueError):
            quality.validate(data)
        section["metrics"][1].update(numerator=None, reason="insufficient_evidence")
        quality.validate(data)
        en = quality._page("en", data)
        self.assertIn("Insufficient evidence", en)
        self.assertNotIn('data-numerator="0" data-denominator="5"', en)
        self.assertIn('data-numerator="0" data-denominator="5"', quality._page("en", fixture()))

    def test_invalid_metric_lane(self):
        data = fixture()
        data["sections"][0]["metrics"][0]["id"] = "unique_typed"
        with self.assertRaises(ValueError):
            quality.validate(data)

    def test_inventory_partitions_and_search_subset(self):
        data = fixture()
        section = data["sections"][0]
        section.update(lane="knowledge_inventory", task="food_knowledge", unit="rows")
        section["source"].update(kind="knowledge_inventory_not_accuracy", schema_version=1)
        section["counts"] = {key: 0 for key in quality.COUNT_KEYS}
        section["counts"].update(planned=15, captured=15, eligible=15)
        section["metrics"] = [
            {"id": key, "numerator": value, "denominator": 15, "reason": None}
            for key, value in (("unique_typed", 8), ("ambiguous_typed", 2),
                               ("no_typed_match", 5), ("search_only_without_typed", 3))]
        quality.validate(data)
        section["metrics"][3]["numerator"] = 6
        with self.assertRaises(ValueError):
            quality.validate(data)
        section["metrics"][3]["numerator"] = 3
        section["metrics"][1]["numerator"] = 3
        with self.assertRaises(ValueError):
            quality.validate(data)

    def test_duplicate_cohort_or_metric(self):
        data = fixture()
        data["sections"].append(deepcopy(data["sections"][0]))
        data["sections"][1]["id"] = "different-id"
        with self.assertRaises(ValueError):
            quality.validate(data)
        data = fixture()
        data["sections"][0]["metrics"].append(deepcopy(data["sections"][0]["metrics"][0]))
        with self.assertRaises(ValueError):
            quality.validate(data)

    def test_comparator_pair_is_same_source_and_planned_denominator(self):
        data = comparator_fixture()
        quality.validate(data)
        data["sections"][1]["source"]["report_sha256"] = "d" * 64
        with self.assertRaises(ValueError):
            quality.validate(data)

    def test_strict_json_rejects_duplicate_keys_and_nonfinite_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "bad.json")
            for raw in ('{"x": 1, "x": 2}', '{"x": NaN}'):
                path.write_text(raw)
                with self.assertRaises(ValueError):
                    quality.strict_json(path)


class ApprovalTest(unittest.TestCase):
    def gate(self, data, approval=None, now=None):
        args = ("d" * 64, "e" * 64, "f" * 64)
        return quality.approval_gate(
            data, args[0], approval or approval_for(data, *args),
            as_of=now or datetime.now(timezone.utc),
            evidence_sha256=args[1], human_review_sha256=args[2])

    def test_synthetic_and_empty_observed_cannot_publish(self):
        with self.assertRaises(ValueError):
            self.gate(fixture())
        data = observed_contract_fixture()
        section = data["sections"][0]
        section["counts"] = {key: 0 for key in quality.COUNT_KEYS}
        section["counts"]["planned"] = 96
        section["metrics"] = [{"id": "evidence_actionable_all", "numerator": None,
                               "denominator": 96, "reason": "not_measured"}]
        with self.assertRaisesRegex(ValueError, "no reviewed real-capture"):
            self.gate(data)

    def test_receipt_binding_and_expiry(self):
        data = observed_contract_fixture()
        self.gate(data)
        for key, value in (("aggregate_sha256", "a" * 64), ("release_sha", "b" * 40),
                           ("dataset", "wrong"), ("locales", ["en"]),
                           ("human_review_receipt_sha256", "a" * 64),
                           ("report_sha256s", []), ("status", "pending")):
            with self.subTest(key=key):
                approval = approval_for(data, "d" * 64, "e" * 64, "f" * 64)
                approval[key] = value
                with self.assertRaises(ValueError):
                    self.gate(data, approval)
        with self.assertRaisesRegex(ValueError, "expired"):
            self.gate(data, now=datetime.now(timezone.utc) + timedelta(days=3))

    def test_self_declared_comparator_match_cannot_replace_source_gate(self):
        data = comparator_fixture()
        report = {"schema": 2, "scope": "same_host_skill_comparator", "split": "pilot",
                  "run_kind": "public_development", "claim_gate": {"passed": False,
                  "reasons": ["no_preregistered_run"]}, "publication_ready": False}
        for sec in data["sections"]:
            sec["comparison_status"] = "matched_reviewed"
        # The editorial receipt alone is not the machine evidence.
        with self.assertRaisesRegex(ValueError, "sealed full-workload"):
            quality.bound_source_reports(data, {"b" * 64: report})

    def test_comparator_bound_metrics_and_profiles(self):
        # Hypothetical positive shape: no actual comparator evidence is present.
        data = comparator_fixture()
        data["benchmark"]["rubric"] = "same-host-blind-food-v2"
        for sec in data["sections"]:
            sec.update(comparison_status="matched_reviewed", platform="test-host+1",
                       model="test-model+2", market="MULTI", locale="MULTI")
            sec["conditions"].update(tool_profile="d" * 64, budget_profile="e" * 64)
            sec["counts"].update(planned=240, captured=240, eligible=240, judged=240, excluded=0,
                                 abstained=None, insufficient=None, checked_claims=480, unknown_claims=2,
                                 exact_dish_planned=120, exact_dish_judged=120)
            sec["metrics"][0].update(numerator=160, denominator=240)
            sec["metrics"][1].update(numerator=100, denominator=120)
            sec["metrics"][2].update(numerator=450, denominator=480, reason=None)
            sec["metrics"].append({"id": "critical_failures", "numerator": 0,
                                   "denominator": 240, "reason": None})
        arm = dict(planned=240, captured=240, eligible={"numerator": 240},
                   judged={"numerator": 240}, unknown_claims=2, exact_dish_judged=120,
                   evidence_actionable_all={"numerator": 160, "denominator": 240, "ratio": 160 / 240},
                   exact_dish_all={"numerator": 100, "denominator": 120, "ratio": 100 / 120},
                   verified_claim_precision={"numerator": 450, "denominator": 480, "ratio": 450 / 480},
                   critical_failures=0)
        report = {
            "schema": 2, "scope": "same_host_skill_comparator", "split": "full",
            "run_kind": "independently_sealed_holdout",
            "claim_gate": {"passed": True, "reasons": []}, "publication_ready": False,
            "registration_sha256": "e" * 64, "references_sha256": "1" * 64,
            "captures_sha256": "2" * 64, "judgments_sha256": "3" * 64,
            "metadata": {"checkout_sha": data["release"]["sha"], "host": "test-host",
                         "host_version": "1", "model": "test-model", "model_version": "2",
                         "settings_sha256": "d" * 64},
            "workload_sha256": "c" * 64, "rubric": data["benchmark"]["rubric"],
            "sample_unit": "prompt", "markets": ["JP", "KR"], "locales": ["en", "ja"],
            "captured_from": data["benchmark"]["started_at_utc"],
            "captured_until": data["benchmark"]["ended_at_utc"],
            "arms": {"tabi_skill": deepcopy(arm), "assistant_native": deepcopy(arm)},
        }
        quality.validate(data)
        quality.bound_source_reports(data, {"b" * 64: report})
        # No fictitious measured zeros for unreported query-level outcomes.
        for sec in data["sections"]:
            self.assertIn(quality.labels("en")["reason"]["not_measured"], quality.section_html(sec, quality.labels("en")))
        changed_data=deepcopy(data)
        changed_data["sections"][0]["counts"]["abstained"]=0
        with self.assertRaisesRegex(ValueError,"must remain null"):
            quality.bound_source_reports(changed_data,{"b" * 64:report})
        changed=deepcopy(report)
        changed["arms"]["tabi_skill"]["planned"]=11
        with self.assertRaisesRegex(ValueError,"full registered workload"):
            quality.bound_source_reports(data,{"b" * 64:changed})
        # Not enough to reuse an approved report hash for a different statistic.
        for key, value in (("captured", 10), ("unknown_claims", 3)):
            changed = deepcopy(report)
            changed["arms"]["tabi_skill"][key] = value
            with self.assertRaisesRegex(ValueError, "counts differ"):
                quality.bound_source_reports(data, {"b" * 64: changed})
        changed = deepcopy(report)
        changed["arms"]["tabi_skill"]["evidence_actionable_all"]["numerator"] = 5
        with self.assertRaisesRegex(ValueError, "metric differs"):
            quality.bound_source_reports(data, {"b" * 64: changed})
        changed = deepcopy(report)
        changed["metadata"]["model_version"] = "other"
        with self.assertRaisesRegex(ValueError, "host/model"):
            quality.bound_source_reports(data, {"b" * 64: changed})

    def test_inventory_bound_counts_do_not_invent_human_review(self):
        data=fixture()
        sec=data["sections"][0]
        sec.update(lane="knowledge_inventory",market="KR",task="food_knowledge",unit="rows",platform="kfpi")
        sec["source"].update(kind="knowledge_inventory_not_accuracy",schema_version=1)
        counts=dict.fromkeys(quality.COUNT_KEYS,0)
        counts.update(planned=800,captured=800,eligible=800)
        sec["counts"]=counts
        row=dict(rows=800,unique_typed=124,ambiguous_typed=0,no_typed_match=676,search_only_without_typed=5)
        sec["metrics"]=[dict(id=k,numerator=row[k],denominator=800,reason=None) for k in sorted(quality.KNOWLEDGE_METRICS)]
        report=dict(schema_version=1,scope="knowledge_inventory_not_accuracy",runtime=dict(
            catalog_db_sha256=sec["source"]["artifact_sha256"],kfpi_exact_typed=row))
        quality.validate(data)
        quality.bound_source_reports(data,{"b" * 64:report})
        sec["counts"]["judged"]=1
        with self.assertRaisesRegex(ValueError,"invents adjudication"):
            quality.bound_source_reports(data,{"b" * 64:report})

    def test_comparator_gate_must_be_independently_passed(self):
        data = comparator_fixture()
        with self.assertRaisesRegex(ValueError, "gate is closed"):
            self.gate(data)
        for sec in data["sections"]:
            sec["comparison_status"] = "matched_reviewed"
        self.gate(data)
        data["sections"][1]["conditions"]["session"] = "personalized"
        with self.assertRaisesRegex(ValueError, "session"):
            self.gate(data)


class PageTest(unittest.TestCase):
    def test_six_locales_share_exact_count_data_and_have_no_public_identity(self):
        data = fixture()
        quality.validate(data)
        for lang in quality.LANGS:
            with self.subTest(lang=lang):
                html = quality._page(lang, data)
                self.assertIn(f'<html lang="{quality.ABOUT_META[lang][1]}">', html)
                self.assertIn(quality.labels(lang)["preview"], html)
                self.assertEqual(re.findall(r'data-numerator="(\d+)" data-denominator="(\d+)"', html),
                                 [("4", "11"), ("0", "5")])
                self.assertIn(quality.labels(lang)["reason"]["withheld"], html)
                self.assertIn('name="robots" content="noindex,nofollow"', html)
                self.assertNotIn('rel="canonical"', html)
                self.assertNotIn('rel="alternate"', html)
                self.assertNotIn("googletagmanager", html)
                for other in quality.LANGS:
                    self.assertIn(f'href="{quality.route(other)}"', html)
                self.assertIn("<details>", html)
                self.assertIn("<time datetime=", html)

    def test_methodology_cli_never_writes_public_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp, "preview")
            run = subprocess.run([sys.executable, str(ROOT / "tools/quality_scorecard.py"),
                                  "--output", str(output)], capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr.decode())
            self.assertEqual(len(list(output.rglob("index.html"))), 6)
            self.assertFalse((output / "quality-sitemap.fragment.xml").exists())
            for page in output.rglob("index.html"):
                self.assertNotIn("data-numerator=", page.read_text())
        self.assertFalse((ROOT / "site/quality").exists())
        self.assertNotIn("/quality/", (ROOT / "site/sitemap.xml").read_text())
        self.assertNotIn("/quality/", (ROOT / "site/llms.txt").read_text())

    def test_output_cannot_be_under_site_or_overwrite_existing_directory(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            quality.write_candidate(ROOT / "site/quality")
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "untouched").write_text("sample")
            with self.assertRaisesRegex(ValueError, "empty"):
                quality.write_candidate(tmp)

    def test_public_candidate_metadata_requires_bound_independent_receipts(self):
        # This hypothetical contract test does not publish or imply a real capture.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = observed_contract_fixture()
            sec = data["sections"][0]
            source_report = root / "source.json"
            source_report.write_text(json.dumps({
                "schema_version": 1, "scope": "live_evaluation",
                "release_sha": data["release"]["sha"], "dataset": data["benchmark"]["dataset"],
                "artifact_sha256": sec["source"]["artifact_sha256"],
                "sections": {sec["id"]: {key: sec[key] for key in (
                    "counts", "metrics", "market", "locale", "task", "unit",
                    "platform", "model", "conditions")}}}))
            sec["source"]["report_sha256"] = hashlib.sha256(source_report.read_bytes()).hexdigest()
            aggregate = root / "aggregate.json"
            aggregate.write_text(json.dumps(data))
            evidence, human = root / "evidence", root / "human"
            evidence.write_text("synthetic contract test receipt")
            human.write_text("separate synthetic contract test receipt")
            digests = [hashlib.sha256(path.read_bytes()).hexdigest()
                       for path in (aggregate, evidence, human)]
            approval = root / "approval.json"
            approval.write_text(json.dumps(approval_for(data, *digests)))
            output = root / "candidate"
            with self.assertRaisesRegex(ValueError, "requires separate"):
                quality.write_candidate(output, aggregate_path=aggregate, approval_path=approval)
            self.assertFalse(output.exists())
            with self.assertRaisesRegex(ValueError, "preview accepts synthetic"):
                quality.write_candidate(output, aggregate_path=aggregate)
            self.assertFalse(output.exists())
            with self.assertRaisesRegex(ValueError, "source reports"):
                quality.write_candidate(output, aggregate_path=aggregate, approval_path=approval,
                                        evidence_receipt=evidence, human_review_receipt=human)
            self.assertFalse(output.exists())
            self.assertEqual(
                quality.write_candidate(output, aggregate_path=aggregate, approval_path=approval,
                                        evidence_receipt=evidence, human_review_receipt=human,
                                        source_report_paths=[source_report]),
                "reviewed candidate")
            sitemap = (output / "quality-sitemap.fragment.xml").read_text()
            for lang in quality.LANGS:
                html = (output / quality.route(lang).lstrip("/") / "index.html").read_text()
                self.assertIn(f'rel="canonical" href="{quality.ORIGIN}{quality.route(lang)}"', html)
                self.assertIn(f'<loc>{quality.ORIGIN}{quality.route(lang)}</loc>', sitemap)
                self.assertNotIn('name="robots" content="noindex', html)
                for other in quality.LANGS:
                    self.assertIn(f'hreflang="{quality.ABOUT_META[other][1]}" href="{quality.ORIGIN}{quality.route(other)}"', html)
            self.assertFalse((output / "aggregate.json").exists())
            self.assertFalse((output / "human").exists())
            self.assertFalse((output / "evidence").exists())
            self.assertFalse((output / "source.json").exists())


if __name__ == "__main__":
    unittest.main()
