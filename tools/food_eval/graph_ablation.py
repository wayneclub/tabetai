"""Private, preregistered flat-skill vs shadow-graph comparison, separate from host-v2."""
from collections import Counter, defaultdict
import json
from pathlib import Path

from . import comparator as v1, host_comparator as host, host_protocol as base
from .contracts import Invalid, digest, exact, identifier
from .scoring import fraction

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "evals/food/graph-ablation-v1.1/protocol.json"
ARMS = ("flat_skill", "graph_skill")
SCOPE = "food-graph-ablation-v1.1"
GRAPH_FIELDS = ("schema", "scope", "protocol_sha256", "host_registration", "graph_policy_sha256")
TRACE_FIELDS = ("operator_id", "host_evidence_sha256", "capture_metadata", "graph_policy_sha256",
                "path_invocations", "with_reviewed_paths", "graph_enabled", "rank_impact")
RULES = json.loads(CONTRACT.read_text(encoding="utf-8"))
RULES_SHA = digest(RULES)


def plan(manifest, split):
    original = base.plan(manifest, split)
    if manifest["scope"] == "public_development" and manifest["case_sha256"] != RULES["development_case_sha256"]:
        raise Invalid("development workload differs from the preregistered graph protocol")
    arm_names = dict(zip(base.ARMS, ARMS))
    return dict(original, schema=1, experiment=SCOPE, protocol_sha256=RULES_SHA,
                cases=[dict(c, arm_order=[arm_names[a] for a in c["arm_order"]])
                       for c in original["cases"]])


def register(reg, manifest, split, references, reference_dir):
    exact(reg, GRAPH_FIELDS, "graph registration")
    if (type(reg["schema"]) is not int or reg["schema"] != 1 or reg["scope"] != SCOPE
            or reg["protocol_sha256"] != RULES_SHA):
        raise Invalid("wrong graph protocol/version")
    base._sha(reg["graph_policy_sha256"])
    # Host-v2 already enforces pinned host/model/knowledge, cost/booking limits,
    # independently committed private references and no holdout leakage.
    return base.validate_run(manifest, split, reg["host_registration"], references, [],
                             reference_dir=reference_dir)


def measured(captures, plan_, reg, pin, trace_dir):
    if captures and (not reg or pin != digest(reg)):
        raise Invalid("an independently archived graph registration pin is required")
    by_case = {c["case_id"]: c for c in plan_["cases"]}
    attempts, operators, traces, sessions = {}, set(), {}, set()
    for row in captures:
        exact(row, base.CAPTURE_FIELDS, "graph capture")
        pair = row["case_id"], row["arm"]
        if pair in attempts or pair[0] not in by_case or pair[1] not in ARMS:
            raise Invalid("unknown, duplicate or out-of-plan graph attempt")
        if row["registration_sha256"] != pin:
            raise Invalid("capture belongs to a different graph run")
        # Both arms run the same skill and checkout. Reuse host-v2's validation
        # of the candidate arm only, never the native-assistant comparator.
        common = reg["host_registration"]
        proxy = dict(row, arm="tabi_skill", registration_sha256=digest(common))
        base.validate_capture(proxy, by_case[pair[0]], common)
        session = row["session_sha256"]
        if any((row[k] or 0) > 0 for k in ("bookings", "paid_requests", "cost_usd_micros")):
            raise Invalid("paid or state-changing execution is out of scope")
        if session:
            if session in sessions:
                raise Invalid("session reused")
            sessions.add(session)
        if row["availability"] == "eligible":
            trace = base._private_json(trace_dir, row["trace_sha256"])
            exact(trace, TRACE_FIELDS, "graph execution receipt")
            identifier(trace["operator_id"])
            base._sha(trace["host_evidence_sha256"])
            for key in ("path_invocations", "with_reviewed_paths"):
                base._nonneg(trace[key])
            metadata = {k: row[k] for k in base.CAPTURE_FIELDS if k != "trace_sha256"}
            if (trace["capture_metadata"] != metadata or trace["graph_policy_sha256"] != reg["graph_policy_sha256"]
                    or trace["graph_enabled"] is not (pair[1] == "graph_skill") or trace["rank_impact"] != "none"
                    or trace["with_reviewed_paths"] > trace["path_invocations"]
                    or (pair[1] == "flat_skill" and trace["path_invocations"])):
                raise Invalid("graph treatment/trace mismatch")
            # Zero on the graph arm is an important measured no-op, not a missing record.
            operators.add(trace["operator_id"])
            traces[pair] = trace
        attempts[pair] = row
    return attempts, traces, operators


def run(action, manifest, split, *, registration=None, registration_pin=None, references=(),
        captures=(), judgments=(), reference_dir=None, trace_dir=None, packet_dir=None, key=None):
    design = plan(manifest, split)
    if action == "plan":
        return design
    cases = {r["case_id"]: r for r in design["cases"]}
    refs = {}
    if registration is not None:
        _, refs, _ = register(registration, manifest, split, references, reference_dir)
        if registration_pin is not None and digest(registration) != registration_pin:
            raise Invalid("registration commitment mismatch")
    elif references or registration_pin or judgments:
        raise Invalid("evidence requires prior registration")
    if action == "register":
        if registration is None or captures or judgments:
            raise Invalid("register before capture or scoring")
        return dict(protocol_sha256=RULES_SHA, registration_sha256=digest(registration),
                    split=split, planned=len(cases), scope=SCOPE)
    attempts, traces, operators = measured(captures, design, registration, registration_pin, trace_dir)
    neutral = base.blind_packets(attempts.values(), cases, key, packet_dir)
    if action == "blind-packets":
        return neutral
    if action != "report":
        raise Invalid("unknown graph action")
    known = {base.blind_id(row, key): pair for pair, row in attempts.items()
             if pair in traces and row["packet_sha256"]}
    packets = {p["blind_id"]: p for p in neutral}
    reviews = defaultdict(list)
    for row in judgments:
        bid = row.get("blind_id")
        if bid not in known or row.get("rater_id") in operators:
            raise Invalid("unbound or non-independent review")
        pair = known[bid]
        host.read_judgment(row, cases[pair[0]])
        receipts = packets[bid]["receipts"]
        if row["supported_verified"] and not receipts:
            raise Invalid("supported claims require receipts")
        if row["availability_result"].startswith("verified_") and not any(
                base._time(attempts[pair]["started_at"]) <= base._time(r["observed_at"])
                <= base._time(attempts[pair]["finished_at"]) for r in receipts):
            raise Invalid("live slot needs contemporaneous evidence")
        reviews[pair].append(row)
    judged, unresolved = {}, 0
    for pair, rows in reviews.items():
        decision = host.adjudicate(attempts[pair], rows, cases[pair[0]], key,
                                   registration["host_registration"]["coordinator_id"])
        if decision and decision["state"] == "scored":
            judged[pair] = decision
        else:
            unresolved += 1
    win = {p: host._is_actionable(attempts[p], j, refs.get(p[0]), cases[p[0]]) for p, j in judged.items()}
    output = {}
    n = len(cases)
    for arm in ARMS:
        scored = {cid: j for (cid, a), j in judged.items() if a == arm}
        rows = [r for (_, a), r in attempts.items() if a == arm]
        paths = [r for (_, a), r in traces.items() if a == arm]
        def count(field):
            return sum(j[field] for j in scored.values()) if scored else None

        def timings(records, end):
            return host._percentiles([
                round((base._time(r[end]) - base._time(r["started_at"])).total_seconds() * 1000)
                for r in records if r[end] is not None and r["started_at"] is not None
            ])
        def rate(num, den, observed):
            return host._quality_fraction(num, den, observed)
        dishes = {i for i, c in cases.items() if c["intent"] in ("verify_dish", "check_availability")}
        slots = {i for i, c in cases.items() if c["intent"] == "check_availability"}
        output[arm] = dict(planned=n, logged=len(rows), eligible=len(paths), judged=len(scored),
            evidence_actionable=rate(sum(win[cid,arm] for cid in scored), n, scored),
            claim_precision=fraction(count("supported_verified") or 0, count("asserted_verified") or 0),
            exact_dish=rate(sum(j["exact_dish"] == "correct" and not j["critical"] for j in scored.values()), len(dishes), dishes & scored.keys()),
            verified_availability=rate(sum(j["availability_result"] == "verified_available" and not j["critical"] for j in scored.values()),
                                       len(slots), slots & scored.keys()),
            critical_failures=count("critical"), unknown_claims=count("unknown_claims"),
            latency_ms=timings(rows, "finished_at"), first_response_ms=timings(rows, "first_response_at"),
            time_to_usable_ms=timings([attempts[cid,arm] for cid in scored if win[cid,arm]], "finished_at"),
            **{k: host._total(rows, k) for k in ("input_tokens","output_tokens","cost_usd_micros","provider_calls")},
            graph_invocations=sum(t["path_invocations"] > 0 for t in paths) if paths else None,
            reviewed_path_yield=fraction(sum(t["with_reviewed_paths"] for t in paths), sum(t["path_invocations"] for t in paths)))
    sizes = Counter((c["market"], c["cluster_id"]) for c in cases.values())
    blocks = defaultdict(list)
    for cid, c in cases.items():
        a, b = (cid, ARMS[0]), (cid, ARMS[1])
        if (a in win and b in win and refs[cid]["feasible"] is not None
                and host._matched(attempts[a], attempts[b], c, c["arm_order"])):
            blocks[c["market"], c["cluster_id"]].append(int(win[b]) - int(win[a]))
    complete = {k: v for k, v in blocks.items() if len(v) == sizes[k]}
    values = [d for v in complete.values() for d in v]
    missing = n - len(values)
    return dict(scope=SCOPE, protocol_sha256=RULES_SHA, workload_sha256=design["case_sha256"], split=split,
                registration_sha256=digest(registration) if registration else None, arms=output,
                reviews_unresolved=unresolved, paired=dict(paired_cases=fraction(len(values), n),
                    wins=values.count(1), ties=values.count(0), losses=values.count(-1),
                    all_planned_bounds=[(sum(values)-missing)/n,(sum(values)+missing)/n] if values else None,
                    **v1.paired_ci(complete)), publication_ready=False)
