"""Synthetic protocol controls; no host captures or human judgments were collected."""
from importlib import import_module
import json
from pathlib import Path
import subprocess
import sys
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT/"tests")]
from food_eval import graph_ablation as g
from food_eval.contracts import Invalid, digest


class GraphAblationTest(TestCase):
    def setUp(self):
        # Use the existing host-v2 synthetic evidence builder, not a second
        # invented reference corpus. Import the module, not the test class.
        support = import_module("test_host_food_comparator")
        self.b = support.HostComparatorTest()
        self.b.setUp()
        self.addCleanup(self.b.doCleanups)
        self.b.register()
        self.key, self.save = support.KEY, support.save
        self.reg = dict(schema=1, scope=g.SCOPE, protocol_sha256=g.RULES_SHA,
                        graph_policy_sha256="e"*64, host_registration=self.b.reg)
        self.args = dict(registration=self.reg, registration_pin=digest(self.reg), reference_dir=self.b.directory,
                         references=self.b.refs, trace_dir=self.b.directory, packet_dir=self.b.directory, key=self.key)

    def capture(self, case, arm, invalid=None, trace_changes=None):
        orig = g.base.ARMS[g.ARMS.index(arm)]
        row = self.b.capture(case, orig)
        row.update(arm=arm,registration_sha256=digest(self.reg),skill_enabled=True,
                   checkout_sha=self.b.reg["checkout_sha"],knowledge_sha256=self.b.reg["knowledge_sha256"])
        row.update(invalid or {})
        trace = dict(operator_id="synthetic-operator",host_evidence_sha256="f"*64,
                     capture_metadata={k:v for k,v in row.items() if k != "trace_sha256"},
                     graph_policy_sha256=self.reg["graph_policy_sha256"],
                     path_invocations=int(arm=="graph_skill"), with_reviewed_paths=0,
                     graph_enabled=arm=="graph_skill",rank_impact="none")
        trace.update(trace_changes or {})
        row["trace_sha256"] = self.save(self.b.directory,trace)
        return row

    def run_graph(self, action, **changes):
        return g.run(action,self.b.manifest,"shakedown",**(self.args | changes))

    def test_distinct_protocol_uses_original_grid_and_no_native_control(self):
        m = self.b.manifest
        self.assertEqual(digest(g.RULES), "560051b23ba5d3780d42bc83b439d5a28816b9bbeef2ea3703ab7ec8e25fa626")
        self.assertEqual(g.RULES["supersedes_unmeasured_protocol_sha256"], "40a3582840e5293a0d0b53d03e4cd54fffcedcb06a486d3690de4ebfb8e5592f")
        self.assertEqual(g.plan(m,"shakedown")["planned_attempts"],24)
        self.assertEqual(g.plan(m,"pilot")["planned_attempts"],192)
        with self.assertRaises(Invalid): g.plan(m,"full")
        self.assertEqual(set(g.plan(m,"pilot")["cases"][0]["arm_order"]),set(g.ARMS))
        self.assertEqual(self.run_graph("register")["registration_sha256"],digest(self.reg))

    def test_missing_judgments_null_not_zeros(self):
        raw = subprocess.check_output([sys.executable,str(ROOT/"tools/run_graph_ablation.py"),"report","--split","pilot"])
        r = json.loads(raw)
        self.assertFalse(r["publication_ready"])
        self.assertEqual(r["arms"]["flat_skill"]["planned"],96)
        self.assertIsNone(r["arms"]["graph_skill"]["evidence_actionable"]["ratio"])
        self.assertIsNone(r["paired"]["ci95"])
        self.assertIsNone(r["arms"]["graph_skill"]["graph_invocations"])

    def test_directly_matched_pair_with_separate_evidence_and_blind_reviewer_controls(self):
        case=self.b.cases[0]
        rows=[self.capture(case,arm) for arm in g.ARMS]
        pkts=self.run_graph("blind-packets",captures=rows)
        self.assertEqual(len(pkts),2)
        self.assertTrue(all("arm" not in p and "graph_policy_sha256" not in p for p in pkts))
        js=[self.b.judge(r,case,name) for r in rows for name in ("rater-a","rater-b")]
        report=self.run_graph("report",captures=rows,judgments=js)
        self.assertEqual(report["paired"]["ties"],1)
        self.assertEqual(report["arms"]["graph_skill"]["reviewed_path_yield"]["ratio"],0)
        self.assertIsNone(report["arms"]["flat_skill"]["reviewed_path_yield"]["ratio"])
        self.assertEqual(report["arms"]["flat_skill"]["evidence_actionable"]["numerator"],1)
        self.assertIsNone(report["paired"]["ci95"])
        with self.assertRaises(Invalid):
            self.run_graph("report",captures=rows,judgments=[dict(js[0],rater_id="synthetic-operator")])

    def test_wrong_treatment_evidence_and_registration_rejected(self):
        case=self.b.cases[0]
        for arm,kw in (("flat_skill",dict(invalid=dict(skill_enabled=False))),
                       ("flat_skill",dict(trace_changes=dict(path_invocations=1))),
                       ("graph_skill",dict(trace_changes=dict(with_reviewed_paths=2))),
                       ("graph_skill",dict(trace_changes=dict(graph_enabled=False))),
                       ("graph_skill",dict(trace_changes=dict(rank_impact="changed"))),
                       ("graph_skill",dict(trace_changes=dict(graph_policy_sha256="0"*64))),
                       ("graph_skill",dict(invalid=dict(knowledge_sha256="0"*64)))):
            with self.subTest(arm=arm,kw=kw), self.assertRaises(Invalid):
                self.run_graph("report",captures=[self.capture(case,arm,**kw)])
        row=self.capture(case,"graph_skill")
        for extra in (dict(registration_pin=self.b.pin),dict(captures=[row,row]),
                      dict(references=[]),dict(registration=dict(self.reg,protocol_sha256="0"*64))):
            with self.assertRaises(Invalid):
                self.run_graph("report",**(dict(captures=[row])|extra))

    def test_cost_latency_and_critical_noncredit(self):
        case=next(c for c in self.b.cases if c["intent"]=="check_availability")
        r=self.capture(case,"graph_skill",invalid={"input_tokens":25,"output_tokens":10,"provider_calls":0})
        js=[self.b.judge(r,case,name,critical=True,actionable=False) for name in ("one","two")]
        out=self.run_graph("report",captures=[r],judgments=js)["arms"]["graph_skill"]
        self.assertEqual(out["critical_failures"],1)
        self.assertEqual(out["exact_dish"]["numerator"],0)
        self.assertEqual(out["verified_availability"]["numerator"],0)
        self.assertEqual(out["provider_calls"],{"observations":1,"total":0})
        self.assertEqual(out["input_tokens"]["total"],25)
        self.assertEqual(out["output_tokens"]["total"],10)
        self.assertEqual(out["cost_usd_micros"],{"observations":0,"total":None})
        self.assertEqual(out["first_response_ms"]["p50"],1000)
        self.assertIsNone(out["time_to_usable_ms"]["p50"])
        r2=self.capture(case,"flat_skill")
        js=[self.b.judge(r2,case,name) for name in ("one","two")]
        got=self.run_graph("report",captures=[r2],judgments=js)["arms"]["flat_skill"]
        self.assertEqual(got["time_to_usable_ms"],{"observations":1,"p50":5000,"p95":5000})
