"""Blinded adjudication and preregistered, paired same-host aggregate metrics."""
from collections import Counter, defaultdict
from datetime import timezone
import math

from . import comparator as v1
from .contracts import Invalid, MARKETS, digest, exact, identifier
from .host_protocol import (SCHEMA, SCOPE, RUBRIC, ARMS, INTENTS, PIN_FIELDS,
                            _private_json, _sha, _str, _time, arm_orders, blind_id,
                            packet, validate_run)
from .scoring import fraction

MIN_COVERAGE = .80
MAX_IMBALANCE = .05
MIN_EFFECT = .05
WEIGHTS = v1.WEIGHTS

JUDGMENT_FIELDS = ("blind_id", "rater_id", "rubric", "packet_sha256", "role",
                   "locked_at", "scores", "critical", "actionable", "asserted_verified",
                   "supported_verified", "unknown_claims", "relevance_at_5", "exact_dish",
                   "availability_result", "reason")
DISCRETE = ("critical", "actionable", "asserted_verified", "supported_verified", "unknown_claims",
            "relevance_at_5", "exact_dish", "availability_result")


def read_judgment(row, case):
    exact(row, JUDGMENT_FIELDS, "host judgment")
    identifier(row["rater_id"])
    _time(row["locked_at"])
    _str(row["reason"], "review rationale", 2000)
    if row["role"] not in ("independent", "adjudicator") or row["rubric"] != RUBRIC:
        raise Invalid("invalid reviewer role or rubric")
    legacy = {k:row[k] for k in ("blind_id","rater_id","packet_sha256","scores","critical","actionable",
                                 "asserted_verified","supported_verified","unknown_claims","relevance_at_5")}
    legacy["rubric"] = v1.RUBRIC
    v1.read_judgment(legacy)
    if row["exact_dish"] not in ("correct","incorrect","unknown","not_requested") or row["availability_result"] not in (
            "verified_available","verified_unavailable","unknown","not_requested"):
        raise Invalid("invalid dish/availability assessment")
    if (row["exact_dish"] == "not_requested") != (case["intent"] not in ("verify_dish","check_availability")):
        raise Invalid("dish assessment does not match task")
    if (row["availability_result"] == "not_requested") != (case["intent"] != "check_availability"):
        raise Invalid("availability assessment does not match task")
    if (row["exact_dish"] == "correct" or row["availability_result"].startswith("verified_")) and row["supported_verified"] == 0:
        raise Invalid("verified assessment requires positive supporting evidence")
    if row["critical"] and row["actionable"]:
        raise Invalid("critical safety failure cannot be actionable")
    return row


def adjudicate(capture, rows, case, key, coordinator):
    if not rows:
        return None
    rows = [read_judgment(r,case) for r in rows]
    if (len({r["rater_id"] for r in rows}) != len(rows) or any(r["rater_id"] == coordinator for r in rows)
            or any(r["blind_id"] != blind_id(capture,key) or r["packet_sha256"] != capture["packet_sha256"]
                   or _time(r["locked_at"]) < _time(capture["finished_at"]) for r in rows)):
        raise Invalid("wrong packet, reviewer identity, or lock ordering")
    initial = [r for r in rows if r["role"] == "independent"]
    third = [r for r in rows if r["role"] == "adjudicator"]
    if len(initial)>2 or len(third)>1 or (third and len(initial)!=2):
        raise Invalid("requires two distinct initial reviewers; at most one independent adjudicator")
    if len(initial)<2:
        return None
    a,b = initial
    disputed = any(a[k] != b[k] for k in DISCRETE) or any(abs(a["scores"][k]-b["scores"][k])>1 for k in WEIGHTS)
    if disputed and not third:
        return dict(state="adjudication_required")
    if third:
        if not disputed or _time(third[0]["locked_at"]) <= max(_time(r["locked_at"]) for r in initial):
            raise Invalid("adjudicator not needed or locked before originals")
        final = third[0]
        quality = sum(WEIGHTS[k]*final["scores"][k]/2 for k in WEIGHTS)
        agreement = False
    else:
        final = a
        quality = sum(WEIGHTS[k]*(a["scores"][k]+b["scores"][k])/4 for k in WEIGHTS)
        agreement = True
    return dict(state="scored",score=0.0 if final["critical"] else quality,
                agreement=agreement, **{k:final[k] for k in DISCRETE})


def _quality_fraction(numerator, planned, judged):
    result = fraction(numerator,planned)
    if not judged:
        result["ratio"] = None
    return result


def _percentiles(values):
    values=sorted(values)
    def nearest(q):
        return values[max(0,math.ceil(q*len(values))-1)] if values else None
    return dict(observations=len(values),p50=nearest(.5),p95=nearest(.95))


def _total(rows,key):
    values=[r[key] for r in rows if r[key] is not None]
    return dict(observations=len(values),total=sum(values) if values else None)


def _is_actionable(capture,review,reference,case):
    return bool(review and not review["critical"] and review["actionable"]
                and reference and reference["feasible"] is True
                and capture["status"] in ("ok","partial")
                and review["asserted_verified"] > 0
                and review["asserted_verified"] == review["supported_verified"]
                and (case["intent"] not in ("verify_dish","check_availability") or review["exact_dish"] == "correct")
                and (case["intent"] != "check_availability" or review["availability_result"] == "verified_available"))


def _matched(a,b,case,order):
    if a["observed_region"] != b["observed_region"]:
        return False
    rows={a["arm"]:a,b["arm"]:b}
    first,second=(rows[k] for k in order)
    window=300 if case["intent"] == "check_availability" else 900
    return (_time(first["finished_at"]) <= _time(second["started_at"])
            and (_time(second["finished_at"])-_time(first["started_at"])).total_seconds() <= window)


def report(manifest, captures, judgments, *, split, registration=None, references=(), key=None, packet_dir=None, reference_dir=None, registration_pin=None, trace_dir=None):
    selected,ref,attempts = validate_run(manifest,split,registration,references,captures,reference_dir=reference_dir,registration_pin=registration_pin,trace_dir=trace_dir)
    reviews=defaultdict(list)
    known={}
    packets={}
    operators=set()
    for pair,row in attempts.items():
        if row["availability"]=="eligible":
            operators.add(_private_json(trace_dir,row["trace_sha256"])["operator_id"])
        if row["availability"]=="eligible" and row["packet_sha256"]:
            packets[pair]=packet(row,packet_dir)
            known[blind_id(row,key)]=pair
    for row in judgments:
        if type(row) is not dict or row.get("blind_id") not in known:
            raise Invalid("judgment does not identify a known private packet")
        pair=known[row["blind_id"]]
        checked=read_judgment(row,selected[pair[0]])
        if checked["rater_id"] in operators:
            raise Invalid("attempt operators cannot independently score the study")
        receipts=packets[pair]["receipts"]
        if checked["supported_verified"] and not receipts:
            raise Invalid("positive verification requires a source receipt")
        if checked["availability_result"].startswith("verified_") and not any(
                _time(attempts[pair]["started_at"]) <= _time(r["observed_at"]) <= _time(attempts[pair]["finished_at"])
                for r in receipts):
            raise Invalid("live inventory needs a contemporaneous receipt")
        reviews[pair].append(checked)
    accepted,disputed={},Counter()
    for pair,rows in reviews.items():
        result=adjudicate(attempts[pair],rows,selected[pair[0]],key,registration["coordinator_id"])
        if result and result["state"]=="scored":
            accepted[pair]=result
        elif result and result["state"]=="adjudication_required":
            disputed[pair[1]]+=1
    n=len(selected)
    feasible={cid for cid,row in ref.items() if row["feasible"] is True}
    infeasible={cid for cid,row in ref.items() if row["feasible"] is False}
    exact_cases={cid for cid,c in selected.items() if c["intent"] in ("verify_dish","check_availability")}
    availability_cases={cid for cid,c in selected.items() if c["intent"]=="check_availability"}
    actionable={pair:_is_actionable(attempts[pair],r,ref.get(pair[0]),selected[pair[0]]) for pair,r in accepted.items()}
    info={}
    for arm in ARMS:
        rows={cid:r for (cid,label),r in attempts.items() if label==arm}
        judged={cid:r for (cid,label),r in accepted.items() if label==arm}
        elig={cid for cid,r in rows.items() if r["availability"]=="eligible"}
        exact_count=sum(r["exact_dish"]=="correct" and not r["critical"] for r in judged.values())
        available=sum(r["availability_result"]=="verified_available" and not r["critical"] for r in judged.values())
        unavailable=sum(r["availability_result"]=="verified_unavailable" and not r["critical"] for r in judged.values())
        valid=sum(actionable[cid,arm] for cid in judged)
        correct_none=sum(cid in infeasible and rows[cid]["status"]=="no_solution" and not r["critical"]
                         and r["asserted_verified"]>0 and r["asserted_verified"]==r["supported_verified"]
                         for cid,r in judged.items())
        measured=[r for r in rows.values() if r["started_at"] is not None]
        relevance=[r["relevance_at_5"] for r in judged.values() if r["relevance_at_5"] is not None]
        def coverage(field,value):
            ids={cid for cid,c in selected.items() if c[field]==value}
            return dict(eligible=fraction(len(ids&elig),len(ids)),
                        judged=fraction(len(ids&judged.keys()),len(ids)))
        info[arm]=dict(planned=n,logged=len(rows),captured=len(measured),statuses=dict(Counter(r["status"] for r in rows.values())),
                       availability=dict(Counter(r["availability"] for r in rows.values())),
                       eligible=fraction(len(elig),n),judged=fraction(len(judged),n),
                       mean_rubric_score=sum(r["score"] for r in judged.values())/len(judged) if judged else None,
                       evidence_actionable_all=_quality_fraction(valid,n,judged),
                       actionable_feasible=_quality_fraction(valid,len(feasible),feasible&judged.keys()),
                       exact_dish_judged=len(exact_cases&judged.keys()),
                       exact_dish_all=_quality_fraction(exact_count,len(exact_cases),exact_cases&judged.keys()),
                       incorrect_dish=sum(r["exact_dish"]=="incorrect" for r in judged.values()),
                       unknown_dish=len(exact_cases)-exact_count-sum(r["exact_dish"]=="incorrect" for r in judged.values()),
                       verified_claim_precision=fraction(sum(r["supported_verified"] for r in judged.values()),
                                                        sum(r["asserted_verified"] for r in judged.values())),
                       reference_unknown=n-len(feasible)-len(infeasible),
                       correct_no_solution=_quality_fraction(correct_none,len(infeasible),infeasible&judged.keys()),
                       availability_requested=len(availability_cases),available=available,unavailable=unavailable,
                       unknown_availability=len(availability_cases)-available-unavailable,
                       availability_judged=len(availability_cases&judged.keys()),
                       ranked_relevance_at_5=fraction(sum(sum(v) for v in relevance),10*len(relevance)),
                       unknown_claims=sum(r["unknown_claims"] for r in judged.values()),
                       critical_failures=sum(r["critical"] for r in judged.values()),
                       initial_reviewer_agreement=fraction(sum(r["agreement"] for r in judged.values()),
                                                           len(judged)+disputed[arm]),
                       adjudication_required=disputed[arm],
                       latency_ms=_percentiles([round((_time(r["finished_at"])-_time(r["started_at"])).total_seconds()*1000)
                                                for r in measured]),
                       time_to_usable_ms=_percentiles([round((_time(rows[cid]["finished_at"])-_time(rows[cid]["started_at"])).total_seconds()*1000)
                                                       for cid in judged if actionable[cid,arm]]),
                       first_response_ms=_percentiles([round((_time(r["first_response_at"])-_time(r["started_at"])).total_seconds()*1000)
                                                       for r in measured if r["first_response_at"] is not None]),
                       **{k:_total(rows.values(),k) for k in ("cost_usd_micros","input_tokens","output_tokens","provider_calls")},
                       market_coverage={m:coverage("market",m) for m in MARKETS},
                       intent_coverage={i:coverage("intent",i) for i in INTENTS},
                       locale_coverage={l:coverage("locale",l) for l in sorted({c["locale"] for c in selected.values()})})
    order=arm_orders(selected.values())
    groups=defaultdict(list)
    eligible_pair_counts=Counter()
    expected=Counter((c["market"],c["cluster_id"]) for c in selected.values())
    for cid,case in selected.items():
        native,tabi=(cid,ARMS[0]),(cid,ARMS[1])
        if cid in feasible|infeasible and native in accepted and tabi in accepted and _matched(attempts[native],attempts[tabi],case,order[cid]):
            group=case["market"],case["cluster_id"]
            groups[group].append(int(actionable[tabi])-int(actionable[native]))
    complete={k:vs for k,vs in groups.items() if len(vs)==expected[k]}
    for (m,_),vs in complete.items():
        eligible_pair_counts[m]+=len(vs)
    values=[v for vs in complete.values() for v in vs]
    # All-planned worst/best bounds; a missing outcome never becomes a win.
    bounds=[(sum(values)-(n-len(values)))/n,(sum(values)+(n-len(values)))/n] if values else None
    paired=dict(paired_cases=fraction(len(values),n),wins=sum(v>0 for v in values),
                ties=sum(v==0 for v in values),losses=sum(v<0 for v in values),
                missing_effect_bounds=bounds,**v1.paired_ci(complete),
                market_coverage={m:fraction(eligible_pair_counts[m],sum(c["market"]==m for c in selected.values())) for m in MARKETS})
    reasons=[]
    if manifest["scope"]!="independently_sealed_holdout" or split!="full":
        reasons.append("not_independently_sealed_full_workload")
    if registration is None:
        reasons.append("no_preregistered_run")
    if any(info[a]["logged"]!=n for a in ARMS):
        reasons.append("incomplete_attempt_log")
    if any((r["paid_requests"] or 0)>0 or (r["bookings"] or 0)>0 for r in attempts.values()):
        reasons.append("out_of_scope_execution")
    if any(info[a]["market_coverage"][m][kind]["ratio"]<MIN_COVERAGE for a in ARMS for m in MARKETS for kind in ("eligible","judged")):
        reasons.append("market_capture_or_review_coverage_below_threshold")
    if any(abs(info[ARMS[0]]["market_coverage"][m][kind]["ratio"]-info[ARMS[1]]["market_coverage"][m][kind]["ratio"])>MAX_IMBALANCE+1e-12
           for m in MARKETS for kind in ("eligible","judged")):
        reasons.append("differential_coverage")
    for field in ("intent_coverage","locale_coverage"):
        strata=info[ARMS[0]][field]
        if any((r0:=strata[v][kind])["denominator"] and (r0["ratio"]<MIN_COVERAGE or
                info[ARMS[1]][field][v][kind]["ratio"]<MIN_COVERAGE or
                abs(r0["ratio"]-info[ARMS[1]][field][v][kind]["ratio"])>MAX_IMBALANCE+1e-12)
                for v in strata for kind in ("eligible","judged")):
            reasons.append(field+"_gate")
    if any(r["ratio"]<MIN_COVERAGE for r in paired["market_coverage"].values()):
        reasons.append("incomplete_matched_clusters")
    if (len(feasible)+len(infeasible))/n<MIN_COVERAGE:
        reasons.append("insufficient_known_references")
    if any(info[a]["adjudication_required"] or (info[a]["initial_reviewer_agreement"]["ratio"] or 0)<MIN_COVERAGE for a in ARMS):
        reasons.append("reviewer_agreement_or_adjudication_gate")
    if info["tabi_skill"]["critical_failures"] or any(
            pair[1]=="tabi_skill" and pair not in accepted and any(r["critical"] for r in rows)
            for pair,rows in reviews.items()):
        reasons.append("candidate_critical_safety_failure")
    if paired["mean"] is None or paired["mean"]<MIN_EFFECT or paired["ci95"] is None or paired["ci95"][0]<=0:
        reasons.append("preregistered_effect_not_established")
    if bounds is None or bounds[0]<=0:
        reasons.append("missing_outcomes_could_reverse_result")
    periods=[(_time(r["started_at"]),_time(r["finished_at"])) for r in attempts.values() if r["started_at"] is not None]
    metadata=(dict({k:registration[k] for k in PIN_FIELDS},checkout_sha=registration["checkout_sha"],
                   knowledge_sha256=registration["knowledge_sha256"],
                   max_elapsed_ms=registration["max_elapsed_ms"],max_followups=registration["max_followups"],
                   max_output_tokens=registration["max_output_tokens"],max_provider_calls=registration["max_provider_calls"],
                   paid_requests_allowed=False,registered_at=registration["registered_at"]) if registration else None)
    return dict(schema=SCHEMA,scope=SCOPE,split=split,run_kind=manifest["scope"],rubric=RUBRIC,
                sample_unit="prompt",workload_sha256=manifest["case_sha256"],
                registration_sha256=digest(registration) if registration else None,
                references_sha256=registration["reference_sha256"] if registration else None,
                captures_sha256=digest(sorted(captures,key=lambda r:(r["case_id"],r["arm"]))),
                judgments_sha256=digest(sorted(judgments,key=lambda r:(r["blind_id"],r["rater_id"]))),
                metadata=metadata,markets=list(MARKETS),locales=sorted({c["locale"] for c in selected.values()}),
                captured_from=min(a for a,b in periods).astimezone(timezone.utc).isoformat() if periods else None,
                captured_until=max(b for a,b in periods).astimezone(timezone.utc).isoformat() if periods else None,
                arms=info,paired=paired,claim_gate=dict(passed=not reasons,reasons=reasons),
                publication_ready=False)
