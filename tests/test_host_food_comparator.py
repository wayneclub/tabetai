"""Synthetic protocol controls only; these are not model captures or human reviews."""
from collections import Counter
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
from food_eval import host_comparator as h
from food_eval import host_protocol as protocol
from food_eval.contracts import Invalid,digest

KEY=b"synthetic-unit-test-blinding-key-not-real"
BASE=datetime(2027,1,2,1,tzinfo=timezone.utc)
def stamp(seconds):
    return (BASE+timedelta(seconds=seconds)).isoformat()
def save(directory,packet):
    sha=digest(packet)
    (directory/(sha+".json")).write_text(json.dumps(packet))
    return sha

def receipt(locator="synthetic-source-1",at=0):
    return dict(publisher="Synthetic fixture",locator=locator,scope="Test evidence control",
                observed_at=stamp(at),rights="owned_summary",lineage=locator,evidence_sha256=None)

def private_fixture():
    """A generated test-only 240-case schema fixture, never an independent holdout."""
    cases=[]
    for market in protocol.MARKETS:
        for intent in protocol.INTENTS:
            for group in range(5):
                stem=f"unit-control:{market.lower()}:{intent}:{group}"
                for variant in ("a","b","c"):
                    cases.append(dict(case_id=f"{stem}:{variant}",cluster_id=stem,split="full",
                                      market=market,city="Synthetic city",locale=protocol.LOCALES[market],
                                      intent=intent,prompt=f"Synthetic input {stem}:{variant} at 2027-01-05.",
                                      variant=variant,destination_family=stem+":place",
                                      dish_family=stem+":dish",source_family=stem+":source",
                                      time_family=stem+":time"))
    return dict(schema=2,scope="independently_sealed_holdout",cases=cases,case_sha256=digest(cases),
                coordinator_id="synthetic-coordinator",independence_attested=True,frozen_at=stamp(5))

class HostComparatorTest(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory=Path(self.tmp.name)
        self.manifest=protocol.development_manifest()
        self.split="shakedown"
        self.cases=[c for c in self.manifest["cases"] if c["split"]==self.split]

    def register(self,manifest=None,split=None):
        if manifest is not None:
            self.manifest=manifest
            self.split=split
            self.cases=[c for c in manifest["cases"] if c["split"]==split]
        self.refs=[]
        for case in self.cases:
            p=dict(case_id=case["case_id"],feasible=True,rationale="Synthetic fixture rationale",
                   receipts=[receipt(case["cluster_id"]+":reference")])
            self.refs.append(dict(case_id=case["case_id"],feasible=True,reference_sha256=save(self.directory,p),
                                  frozen_at=stamp(6)))
        self.reg=dict(schema=2,case_sha256=self.manifest["case_sha256"],reference_sha256=digest(sorted(self.refs,key=lambda r:r["case_id"])),
                      split=self.split,registered_at=stamp(7),candidate_frozen_at=stamp(0),
                      coordinator_id="synthetic-coordinator",host="Fixture Host",host_version="1.2",
                      model="Fixture Model",model_version="2027-01-test",search_mode="ordinary",
                      settings_sha256="a"*64,source_policy_sha256="b"*64,checkout_sha="c"*40,
                      knowledge_sha256="d"*64,max_elapsed_ms=120000,max_followups=0,
                      paid_requests_allowed=False,max_output_tokens=None,max_provider_calls=None,seed=protocol.SEED)
        self.pin=digest(self.reg)

    def capture(self,case,arm,**changes):
        arms=protocol.arm_orders(self.cases)[case["case_id"]]
        offset=10+len(self.cases)*2+arms.index(arm)*10
        p=dict(prompt_sha256=digest(case["prompt"]),answer="Synthetic test control, not an actual recommendation",
               receipts=[receipt(case["cluster_id"]+":answer",at=offset+1)])
        row=dict(schema=2,case_id=case["case_id"],arm=arm,status="ok",availability="eligible",
                    query_sha256=digest(case["prompt"]),registration_sha256=self.pin,
                    started_at=stamp(offset),finished_at=stamp(offset+5),first_response_at=stamp(offset+1),
                    locale=case["locale"],requested_market=case["market"],observed_region="US",session_scope="isolated",
                    session_sha256=digest([case["case_id"],arm,"session"]),trace_sha256=digest([case["case_id"],arm,"trace"]),
                    **{k:self.reg[k] for k in protocol.PIN_FIELDS},skill_enabled=arm=="tabi_skill",
                    checkout_sha=self.reg["checkout_sha"] if arm=="tabi_skill" else None,
                    knowledge_sha256=self.reg["knowledge_sha256"] if arm=="tabi_skill" else None,
                    packet_sha256=save(self.directory,p),provider_calls=None,paid_requests=0,bookings=0,followups=0,
                    cost_usd_micros=None,input_tokens=None,output_tokens=None)|changes
        return self.retrace(row)

    def retrace(self,row):
        trace=dict(capture_metadata={k:row[k] for k in protocol.CAPTURE_FIELDS if k not in ("packet_sha256","trace_sha256")},
                   operator_id="synthetic-operator",host_evidence_sha256="f"*64)
        return row|dict(trace_sha256=save(self.directory,trace))

    def judge(self,row,case,name,**changes):
        return dict(blind_id=protocol.blind_id(row,KEY),rater_id=name,rubric=protocol.RUBRIC,packet_sha256=row["packet_sha256"],
                    role="independent",locked_at=stamp(10000),scores={k:2 for k in h.WEIGHTS},critical=False,
                    actionable=True,asserted_verified=2,supported_verified=2,unknown_claims=0,relevance_at_5=[2,2],
                    exact_dish="correct" if case["intent"] in ("verify_dish","check_availability") else "not_requested",
                    availability_result="verified_available" if case["intent"]=="check_availability" else "not_requested",
                    reason="Synthetic QA control; not an actual reviewer response")|changes

    def run_report(self,captures=(),judgments=(),**changes):
        args=dict(split=self.split,registration=self.reg,references=self.refs,key=KEY,packet_dir=self.directory,
                  reference_dir=self.directory,registration_pin=self.pin,trace_dir=self.directory)|changes
        return h.report(self.manifest,list(captures),list(judgments),**args)

    def test_public_v2_grid_and_frozen_v1(self):
        self.assertEqual(json.loads((ROOT/"evals/food/comparator-v2/manifest.json").read_text()),self.manifest)
        self.assertEqual(Counter(c["split"] for c in protocol.validate_manifest(self.manifest)),
                         {"shakedown":12,"pilot":96})
        self.assertEqual(Counter(c["intent"] for c in self.cases),dict.fromkeys(protocol.INTENTS,3))
        pilot=[c for c in self.manifest["cases"] if c["split"]=="pilot"]
        self.assertEqual(set(Counter((c["market"],c["intent"]) for c in pilot).values()),{6})
        orders=protocol.arm_orders(pilot)
        self.assertEqual(set(Counter((c["market"],c["intent"],orders[c["case_id"]][0]) for c in pilot).values()),{3})
        self.assertEqual(json.loads((ROOT/"evals/food/comparator-v1/manifest.json").read_text())["case_sha256"],
                         "bfb8ca84e9c35bfba97295a4b930d334f5032d0904bf454932d11588a4677576")
        with self.assertRaises(Invalid):
            protocol.plan(self.manifest,"full")

    def test_public_workload_cannot_be_relabelled_sealed(self):
        m=self.manifest|dict(scope="independently_sealed_holdout",coordinator_id="synthetic-coordinator",
                             independence_attested=True,frozen_at=stamp(5))
        with self.assertRaises(Invalid):
            protocol.validate_manifest(m)
        m=private_fixture()
        self.assertEqual(len(protocol.validate_manifest(m)),240)
        for field in ("destination_family","dish_family","source_family","time_family"):
            modified=json.loads(json.dumps(m))
            old=modified["cases"][0][field]
            for c in modified["cases"][3:6]:
                c[field]=old
            modified["case_sha256"]=digest(modified["cases"])
            with self.assertRaises(Invalid):
                protocol.validate_manifest(modified)

    def test_empty_report_is_not_measured(self):
        result=h.report(self.manifest,[],[],split="pilot")
        self.assertFalse(result["claim_gate"]["passed"])
        self.assertFalse(result["publication_ready"])
        self.assertIsNone(result["metadata"])
        self.assertIsNone(result["paired"]["ci95"])
        for arm in protocol.ARMS:
            row=result["arms"][arm]
            self.assertEqual(row["planned"],96)
            self.assertEqual(row["evidence_actionable_all"],{"numerator":0,"denominator":96,"ratio":None})
            self.assertEqual(row["exact_dish_judged"],0)
            self.assertEqual(row["judged"]["numerator"],0)
            self.assertEqual(row["cost_usd_micros"],{"observations":0,"total":None})
            self.assertIsNone(row["latency_ms"]["p95"])

    def test_unjudged_feasibility_subgroup_is_not_measured(self):
        self.register()
        # One infeasible reference has an independently frozen fixture packet.
        # A review of another feasible case cannot establish its accuracy.
        negative=self.cases[0]
        self.refs[0]=self.refs[0]|dict(feasible=False,reference_sha256=save(self.directory,dict(
            case_id=negative["case_id"],feasible=False,rationale="Synthetic negative control",
            receipts=[receipt(negative["cluster_id"]+":reference")])))
        self.reg["reference_sha256"]=digest(sorted(self.refs,key=lambda r:r["case_id"]))
        self.pin=digest(self.reg)
        positive=self.cases[1]
        row=self.capture(positive,"assistant_native")
        result=self.run_report([row],[self.judge(row,positive,i) for i in ("test-rater-1","test-rater-2")])
        arm=result["arms"]["assistant_native"]
        self.assertEqual(arm["correct_no_solution"],dict(numerator=0,denominator=1,ratio=None))
        self.assertIsNotNone(arm["actionable_feasible"]["ratio"])
        row=self.capture(negative,"assistant_native",status="no_solution")
        result=self.run_report([row],[self.judge(row,negative,i,actionable=False) for i in ("test-rater-1","test-rater-2")])
        arm=result["arms"]["assistant_native"]
        self.assertEqual(arm["actionable_feasible"],dict(numerator=0,denominator=len(self.cases)-1,ratio=None))
        self.assertEqual(arm["correct_no_solution"],dict(numerator=1,denominator=1,ratio=1))
        self.assertFalse(result["claim_gate"]["passed"])

    def test_registration_pin_and_private_reference_required(self):
        self.register()
        row=self.capture(self.cases[0],"assistant_native")
        for changes in (dict(registration_pin=None),dict(registration_pin="0"*64),dict(reference_dir=None),
                        dict(references=self.refs[:-1]),dict(registration=None)):
            with self.assertRaises(Invalid):
                self.run_report([row],**changes)

    def test_preseal_after_candidate_and_before_attempt(self):
        self.register()
        row=self.capture(self.cases[0],"assistant_native",started_at=stamp(2))
        with self.assertRaises(Invalid):
            self.run_report([row])
        refs=self.refs.copy()
        refs[0]=refs[0]|dict(frozen_at=stamp(9))
        reg=self.reg|dict(reference_sha256=digest(sorted(refs,key=lambda r:r["case_id"])))
        with self.assertRaises(Invalid):
            self.run_report(registration=reg,references=refs,registration_pin=digest(reg))

    def test_strict_parity_and_free_execution(self):
        self.register()
        for changes in (dict(model_version=None),dict(host_version="other"),dict(session_scope="personalized"),
                        dict(observed_region=None),dict(skill_enabled=True),dict(checkout_sha="c"*40),
                        dict(cost_usd_micros=1),dict(bookings=1),dict(paid_requests=1),dict(followups=1),
                        dict(first_response_at=None)):
            with self.assertRaises(Invalid):
                self.run_report([self.capture(self.cases[0],"assistant_native",**changes)])
        with self.assertRaises(Invalid):
            self.run_report([self.capture(self.cases[0],"tabi_skill",knowledge_sha256="e"*64)])

    def test_blocked_access_is_not_an_answer(self):
        self.register()
        case=self.cases[0]
        row=self.capture(case,"assistant_native",status="not_available",availability="parity_unverified",
                         packet_sha256=None,observed_region=None)
        r=self.run_report([row])
        self.assertEqual(r["arms"]["assistant_native"]["eligible"]["numerator"],0)
        self.assertEqual(r["arms"]["assistant_native"]["captured"],1)
        self.assertEqual(r["arms"]["assistant_native"]["latency_ms"]["observations"],1)
        self.assertIsNone(r["arms"]["assistant_native"]["evidence_actionable_all"]["ratio"])
        with self.assertRaises(Invalid):
            self.run_report([row|dict(status="ok")])

    def test_neutral_packet_integrity_and_blind_payload(self):
        self.register()
        case=self.cases[0];row=self.capture(case,"assistant_native")
        payload=protocol.blind_packets([row],{case["case_id"]:case},KEY,self.directory)[0]
        self.assertTrue({"prompt","answer","receipts","blind_id"} <= payload.keys())
        self.assertFalse({"arm","host","model","session_sha256","finished_at"} & payload.keys())
        with self.assertRaises(Invalid):
            self.run_report([row],packet_dir=None)
        (self.directory/(row["packet_sha256"]+".json")).write_text("{}")
        with self.assertRaises(Invalid):
            self.run_report([row])

    def test_distinct_session_and_review_identity(self):
        self.register()
        case=self.cases[0]
        a=self.capture(case,"assistant_native")
        b=self.capture(case,"tabi_skill",session_sha256=a["session_sha256"])
        with self.assertRaises(Invalid):
            self.run_report([a,b])
        with self.assertRaises(Invalid):
            self.run_report([a],[self.judge(a,case,"synthetic-coordinator")])
        first=self.judge(a,case,"test-rater-1")
        r=self.run_report([a],[first])
        self.assertEqual(r["arms"]["assistant_native"]["judged"]["numerator"],0)
        with self.assertRaises(Invalid):
            self.run_report([a],[first,first])

    def test_locked_disagreement_and_third_review(self):
        self.register()
        case=self.cases[0];row=self.capture(case,"assistant_native")
        first=self.judge(row,case,"test-rater-1")
        second=self.judge(row,case,"test-rater-2",actionable=False,critical=True)
        r=self.run_report([row],[first,second])
        self.assertEqual(r["arms"]["assistant_native"]["adjudication_required"],1)
        third=self.judge(row,case,"test-rater-3",role="adjudicator",locked_at=stamp(10001))
        r=self.run_report([row],[first,second,third])
        self.assertEqual(r["arms"]["assistant_native"]["judged"]["numerator"],1)
        self.assertEqual(r["arms"]["assistant_native"]["initial_reviewer_agreement"]["numerator"],0)
        with self.assertRaises(Invalid):
            self.run_report([row],[first,second,third|dict(locked_at=stamp(9999))])

    def test_exact_dish_and_inventory_unknown_are_separate(self):
        self.register()
        case=next(c for c in self.cases if c["intent"]=="check_availability")
        row=self.capture(case,"tabi_skill")
        judges=[self.judge(row,case,i,availability_result="unknown") for i in ("test-rater-1","test-rater-2")]
        result=self.run_report([row],judges)["arms"]["tabi_skill"]
        self.assertEqual(result["exact_dish_all"]["numerator"],1)
        self.assertEqual(result["evidence_actionable_all"]["numerator"],0)
        self.assertEqual(result["available"],0)
        self.assertEqual(result["availability_judged"],1)
        self.assertEqual(result["unknown_availability"],result["availability_requested"])
        judges=[self.judge(row,case,i) for i in ("test-rater-1","test-rater-2")]
        result=self.run_report([row],judges)["arms"]["tabi_skill"]
        self.assertEqual(result["available"],1)
        self.assertEqual(result["evidence_actionable_all"]["numerator"],1)
        self.assertEqual(result["time_to_usable_ms"]["p95"],5000)
        self.assertEqual(result["verified_claim_precision"],{"numerator":2,"denominator":2,"ratio":1})

    def test_critical_and_unsupported_claims_never_actionable(self):
        self.register()
        case=self.cases[0];row=self.capture(case,"tabi_skill")
        for changes in (dict(supported_verified=1),dict(critical=True,actionable=False)):
            result=self.run_report([row],[self.judge(row,case,i,**changes)
                                         for i in ("test-rater-1","test-rater-2")])
            self.assertEqual(result["arms"]["tabi_skill"]["evidence_actionable_all"]["numerator"],0)
            if changes.get("critical"):
                self.assertIn("candidate_critical_safety_failure",result["claim_gate"]["reasons"])

    def test_complete_clusters_matched_clock_and_bounds(self):
        self.register(self.manifest,"pilot")
        cluster=self.cases[0]["cluster_id"]
        cases=[c for c in self.cases if c["cluster_id"]==cluster]
        rows=[self.capture(c,a) for c in cases for a in protocol.ARMS]
        judges=[self.judge(r,next(c for c in cases if c["case_id"]==r["case_id"]),i,
                           actionable=r["arm"]=="tabi_skill")
                for r in rows for i in ("test-rater-1","test-rater-2")]
        result=self.run_report(rows,judges)
        self.assertEqual(result["paired"]["clusters"],1)
        self.assertEqual(result["paired"]["mean"],1)
        self.assertEqual(result["paired"]["wins"],3)
        self.assertAlmostEqual(result["paired"]["missing_effect_bounds"][0],-90/96)
        self.assertIsNone(result["paired"]["ci95"])
        self.assertFalse(result["claim_gate"]["passed"])
        incomplete=self.run_report(rows[:-1],judges[:-2])
        self.assertEqual(incomplete["paired"]["paired_cases"]["numerator"],0)
        rows[-1]=self.retrace(rows[-1]|dict(observed_region="JP"))
        unmatched=self.run_report(rows,judges)
        self.assertEqual(unmatched["paired"]["paired_cases"]["numerator"],0)

    def test_synthetic_full_statistical_gate_never_self_publishes(self):
        self.register(private_fixture(),"full")
        rows=[self.capture(c,a) for c in self.cases for a in protocol.ARMS]
        by_id={c["case_id"]:c for c in self.cases}
        reviews=[self.judge(r,by_id[r["case_id"]],i,actionable=r["arm"]=="tabi_skill")
                 for r in rows for i in ("test-rater-1","test-rater-2")]
        result=self.run_report(rows,reviews)
        self.assertTrue(result["claim_gate"]["passed"])
        self.assertFalse(result["publication_ready"])
        self.assertEqual(result["paired"]["clusters"],80)
        self.assertEqual(result["paired"]["ci95"],[1,1])
        self.assertEqual(result["paired"]["paired_cases"]["numerator"],240)
        missing=self.run_report(rows[100:],reviews[200:])
        self.assertFalse(missing["claim_gate"]["passed"])
        self.assertIn("market_capture_or_review_coverage_below_threshold",missing["claim_gate"]["reasons"])

    def test_trace_integrity_and_operator_exclusion(self):
        self.register()
        case=self.cases[0];row=self.capture(case,"assistant_native")
        with self.assertRaises(Invalid):
            self.run_report([row],trace_dir=None)
        with self.assertRaises(Invalid):
            self.run_report([row],[self.judge(row,case,"synthetic-operator")])
        (self.directory/(row["trace_sha256"]+".json")).write_text("{}")
        with self.assertRaises(Invalid):
            self.run_report([row])

    def test_real_cli_default_and_private_split_guard(self):
        def cli(*args):
            return subprocess.run([sys.executable,str(ROOT/"tools/run_food_comparator.py"),*args],
                                  capture_output=True,text=True,check=False)
        self.assertEqual(json.loads(cli("validate").stdout)["cases"],348)
        self.assertEqual(json.loads(cli("validate","--protocol","host-v2").stdout)["cases"],108)
        self.assertEqual(json.loads(cli("plan","--protocol","host-v2","--split","pilot").stdout)["planned_attempts"],192)
        self.assertEqual(cli("report","--protocol","host-v2","--split","full").returncode,2)
        r=json.loads(cli("report","--protocol","host-v2","--split","pilot").stdout)
        self.assertFalse(r["claim_gate"]["passed"])
