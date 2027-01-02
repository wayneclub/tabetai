"""Synthetic tests for prospective manual comparator metadata, not live results."""
from collections import Counter
import json
from pathlib import Path
import sys
from unittest import TestCase
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
from food_eval.comparator import (ARMS,RUBRIC,WEIGHTS,adjudicate,blind_id,paired_ci,report,
                                  review_index,schedule,validate_capture,validate_schedule)
from food_eval.contracts import Invalid,digest

KEY=b"fixture-key-32-bytes-long-not-real-secret"
PACK="c"*64
START="2027-01-02T01:00:00Z"
END="2027-01-02T01:00:08Z"

def capture(c,arm="google_search",**changes):
    return dict(schema=1,case_id=c["case_id"],arm=arm,mode="native_manual",status="ok",
                availability="eligible",query_sha256=digest(c["prompt"]),started_at=START,finished_at=END,
                locale=c["locale"],requested_market=c["market"],observed_region="US",
                session_scope="signed_out" if arm in ARMS[:4] else "isolated",version=None,
                checkout_sha256=None if arm in ARMS[:4] else "a"*40,
                knowledge_sha256=None if arm in ARMS[:4] else "b"*64,packet_sha256=PACK,
                provider_calls=None,cost_usd_micros=0)|changes
def judge(r,name,**changes):
    return dict(blind_id=blind_id(r,KEY),rater_id=name,rubric=RUBRIC,packet_sha256=r["packet_sha256"],
                scores={k:2 for k in WEIGHTS},critical=False,actionable=True,asserted_verified=2,
                supported_verified=2,unknown_claims=0,relevance_at_5=[2,2,1])|changes

class ComparatorTest(TestCase):
    def setUp(self):
        self.cases=schedule();self.case=self.cases[0]
    def test_schedule(self):
        m=json.loads((ROOT/"evals/food/comparator-v1/manifest.json").read_text())
        self.assertEqual(validate_schedule(m),self.cases)
        self.assertEqual(Counter(r["split"] for r in self.cases),dict(shakedown=12,pilot=96,full=240))
        self.assertEqual(set(Counter((r["split"],r["market"]) for r in self.cases).values()),{3,24,60})
        self.assertTrue(all(r["context_basis"]=="synthetic_assumption" for r in self.cases))
    def test_tamper(self):
        m=json.loads((ROOT/"evals/food/comparator-v1/manifest.json").read_text())
        m["cases"][0]["prompt"]="changed";m["case_sha256"]=digest(m["cases"])
        with self.assertRaises(Invalid):validate_schedule(m)
    def test_key_blind(self):
        a=validate_capture(capture(self.case),self.case)
        self.assertNotEqual(blind_id(a,KEY),blind_id(a,b"another-key-fixture-long-enough-123"))
        self.assertNotIn("arm",review_index([a],{self.case["case_id"]:self.case},KEY)[0])
        with self.assertRaises(Invalid):blind_id(a,b"short")
    def test_invalid_native(self):
        for d in (dict(session_scope="personalized"),dict(session_scope="unknown"),
                  dict(observed_region=None),dict(mode="tool_fallback"),dict(packet_sha256=None),
                  dict(query_sha256="a"*64)):
            with self.assertRaises(Invalid):validate_capture(capture(self.case,**d),self.case)
    def test_unavailable_modes(self):
        for status,mode,scope in (("personalized","native_manual","personalized"),("fallback_only","tool_fallback","unknown")):
            self.assertEqual(validate_capture(capture(self.case,mode=mode,session_scope=scope,availability=status,
                                                            status="not_available",packet_sha256=None),self.case)["availability"],status)
    def test_tabi_pins(self):
        with self.assertRaises(Invalid):validate_capture(capture(self.case,"tabi_new",knowledge_sha256=None),self.case)
    def test_no_raw_content(self):
        with self.assertRaises(Invalid):validate_capture(capture(self.case,raw_result="not allowed"),self.case)
    def test_missing_denominator(self):
        r=report(self.cases,[],[],arms=["google_search","tabi_new"],split="shakedown")
        a=r["arms"]["google_search"];self.assertEqual(a["planned"],12)
        self.assertEqual(a["native_capture"]["numerator"],0);self.assertEqual(a["judged"]["denominator"],12)
        self.assertIsNone(a["mean_score"]);self.assertIsNone(r["paired_vs_tabi_new"]["google_search"]["ci95"])
    def test_duplicates(self):
        a=capture(self.case)
        with self.assertRaises(Invalid):report(self.cases,[a,a],[],arms=["google_search"],split="shakedown",key=KEY)
    def test_one_rater(self):
        a=capture(self.case)
        r=report(self.cases,[a],[judge(a,"rater-a")],arms=["google_search"],split="shakedown",key=KEY)
        self.assertEqual(r["arms"]["google_search"]["judged"]["numerator"],0)
        self.assertIsNone(r["arms"]["google_search"]["mean_score"])
    def test_same_rater_wrong_packet(self):
        a=capture(self.case);x=judge(a,"rater-a")
        for y in (x,judge(a,"rater-b",packet_sha256="b"*64)):
            with self.assertRaises(Invalid):adjudicate(a,[x,y],KEY)
    def test_critical_zero(self):
        a=capture(self.case);r=adjudicate(a,[judge(a,"rater-a",critical=True),judge(a,"rater-b",critical=True)],KEY)
        self.assertEqual(r["score"],0);self.assertFalse(r["actionable"])
    def test_rater_disagreement(self):
        a=capture(self.case)
        self.assertEqual(adjudicate(a,[judge(a,"rater-a",critical=True),judge(a,"rater-b")],KEY)["state"],"adjudication_required")
    def test_preseal(self):
        a=capture(self.case);r=dict(case_id=self.case["case_id"],feasible=True,reference_sha256=PACK,frozen_at=END)
        with self.assertRaises(Invalid):report(self.cases,[a],[],arms=["google_search"],split="shakedown",key=KEY,references=[r])
    def test_quality_coverage(self):
        a=capture(self.case);r=dict(case_id=self.case["case_id"],feasible=True,reference_sha256=PACK,frozen_at=START)
        out=report(self.cases,[a],[judge(a,"rater-a"),judge(a,"rater-b")],arms=["google_search"],split="shakedown",key=KEY,references=[r])["arms"]["google_search"]
        self.assertEqual(out["mean_score"],100);self.assertEqual(out["actionable_feasible"]["ratio"],1)
        self.assertEqual(out["actionable_all"]["ratio"],1/12);self.assertEqual(out["median_time_to_usable_ms"],8000)
        self.assertEqual(out["reference_unknown"],11);self.assertEqual(out["ranked_relevance_at_5"]["ratio"],.5)
    def test_incomplete_pair(self):
        c=next(c for c in self.cases if c["split"]=="pilot")
        a,b=capture(c,"google_search"),capture(c,"tabi_new")
        j=[judge(r,i) for r in (a,b) for i in ("rater-a","rater-b")]
        out=report(self.cases,[a,b],j,arms=["google_search","tabi_new"],split="pilot",key=KEY)
        self.assertEqual(out["paired_vs_tabi_new"]["google_search"]["paired_cases"]["numerator"],0)
    def test_matched_region_time(self):
        cluster=next(c["cluster_id"] for c in self.cases if c["split"]=="pilot")
        cs=[c for c in self.cases if c["cluster_id"]==cluster]
        def compare(**changes):
            rows=[capture(c,a,**(changes if a=="google_search" else {})) for c in cs for a in ("google_search","tabi_new")]
            j=[judge(r,i) for r in rows for i in ("rater-a","rater-b")]
            return report(self.cases,rows,j,arms=["google_search","tabi_new"],split="pilot",key=KEY)["paired_vs_tabi_new"]["google_search"]["paired_cases"]["numerator"]
        self.assertEqual(compare(),2);self.assertEqual(compare(observed_region="JP"),0)
        self.assertEqual(compare(started_at="2027-01-02T02:00:00Z",finished_at="2027-01-02T02:00:10Z"),0)
    def test_unknown_reference(self):
        a=capture(self.case);r=report(self.cases,[a],[judge(a,"rater-a"),judge(a,"rater-b")],arms=["google_search"],split="shakedown",key=KEY)["arms"]["google_search"]
        self.assertEqual(r["judged_actionable_all"]["numerator"],1);self.assertEqual(r["actionable_all"]["numerator"],0)
    def test_cluster_ci(self):
        groups={(m,f"{m}-{k}"):[10,10] for m in ("JP","KR","TW","US") for k in range(3)}
        self.assertEqual(paired_ci(groups)["ci95"],[10,10]);self.assertIsNone(paired_ci(dict(list(groups.items())[:4]))["ci95"])
