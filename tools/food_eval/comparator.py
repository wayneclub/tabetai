"""Developer-only prospective manual comparator; no provider interaction."""
from collections import Counter, defaultdict
from datetime import datetime
import hmac
from random import Random
from statistics import median
from .contracts import Invalid, MARKETS, STATUSES, digest, exact, identifier
from .scoring import fraction

SCHEMA=1
RUBRIC="prospective-blind-food-v1"
SPLIT_SIZES={"shakedown":12,"pilot":96,"full":240}
WEIGHTS=dict(cuisine=25,preferences=25,context=20,evidence=15,actionable=15)
ARMS=("google_search","google_maps","google_ai_overview","gemini","tabi_legacy","tabi_new",
      "tabi_no_context","tabi_no_knowledge","tabi_no_profile")
GOOGLE=set(ARMS[:4])
MARKET_CITIES={
    "JP": ("Kyoto", ("Tokyo", "Nagoya", "Osaka", "Fukuoka"),
           ("Sapporo", "Sendai", "Kobe", "Hiroshima", "Kanazawa")),
    "KR": ("Seoul", ("Busan", "Incheon", "Jeonju", "Daegu"),
           ("Suwon", "Daejeon", "Gwangju", "Gangneung", "Jeju City")),
    "TW": ("Taipei", ("Taichung", "Tainan", "Kaohsiung", "Hsinchu"),
           ("Keelung", "Chiayi", "Hualien", "Taitung", "Yilan City")),
    "US": ("Los Angeles, CA", ("New York, NY", "Chicago, IL", "Boston, MA", "Austin, TX"),
           ("Seattle, WA", "Portland, OR", "San Diego, CA", "Denver, CO", "Minneapolis, MN")),
}
AXES = (
    ("temperature", "It is 8°C.", "It is 31°C."),
    ("rain", "No rain.", "Heavy rain; avoid outdoor waiting."),
    ("season", "Assume it is January 15.", "Assume it is July 15."),
    ("meal_time", "It is 08:00 local time.", "It is 23:30 local time."),
    ("no_alcohol", "No beverage preference.", "No alcohol, including cooking alcohol."),
    ("no_raw", "No preparation preference.", "I do not eat raw food."),
    ("allergy", "No stated allergy.", "Severe sesame allergy; never assume safety."),
    ("budget", "Budget is flexible.", "Use modest everyday prices; say if price is unknown."),
    ("companions", "Dining alone.", "Dining with two young children."),
    ("time_budget", "No stated time limit.", "Only 35 minutes before I must leave."),
    ("distance", "Flexible travel.", "Within a ten-minute walk of the main train station."),
    ("explicit_food", "Suggest a local dish.", "I specifically want cooked fish; do not replace that craving."),
)
SMOKE = (
    ("what", "What meal might suit a rainy day? Assume rain; do not infer live weather."),
    ("where", "Where might I get lunch? Do not claim a booking or verified availability."),
    ("where", "Find a simple meal without alcohol; flag anything requiring verification."),
)

def schedule():
    """Original frozen public prospective workload; no gold answers."""
    rows = []
    for market in MARKETS:
        smoke, pilot, full = MARKET_CITIES[market]
        for i, (intent, situation) in enumerate(SMOKE):
            cluster = f"comparator:shakedown:{market.lower()}:{i:02}"
            rows.append(dict(case_id=f"{cluster}:single", cluster_id=cluster, split="shakedown",
                             market=market, city=smoke, locale="en", intent=intent, axis="smoke",
                             variant="single", context_basis="synthetic_assumption",
                             destination_basis="real_public_destination",
                             prompt=f"In {smoke}, {market}. {situation}"))
        for split, cities, count in (("pilot", pilot, 12), ("full", full, 30)):
            for i in range(count):
                city = cities[i % len(cities)]
                axis, a, b = AXES[i % len(AXES)]
                intent = "what" if i % 2 == 0 else "where"
                base = ("What should I eat and why?" if intent == "what" else
                        "Suggest places for a meal, and state what must be checked.")
                cluster = f"comparator:{split}:{market.lower()}:{i:02}"
                for variant, condition in (("a", a), ("b", b)):
                    rows.append(dict(case_id=f"{cluster}:{variant}", cluster_id=cluster, split=split,
                                     market=market, city=city, locale="en", intent=intent, axis=axis,
                                     variant=variant, context_basis="synthetic_assumption",
                                     destination_basis="real_public_destination",
                                     prompt=f"In {city}, {market}. {condition} {base} "
                                            "Treat stated circumstances as assumptions; do not make a booking."))
    return rows

def validate_schedule(manifest):
    exact(manifest,("schema","scope","cases","case_sha256"),"comparator manifest")
    if (manifest["schema"]!=SCHEMA or manifest["scope"]!="public_prospective_not_sealed"
            or digest(manifest["cases"])!=manifest["case_sha256"] or manifest["cases"]!=schedule()):
        raise Invalid("schedule changed; version and freeze a new manifest")
    cases=manifest["cases"]
    if Counter(r["split"] for r in cases)!=Counter(SPLIT_SIZES) or len({r["case_id"] for r in cases})!=len(cases):
        raise Invalid("invalid split/grid")
    for key in ("city","cluster_id","prompt"):
        splits=defaultdict(set)
        for r in cases: splits[r[key].casefold()].add(r["split"])
        if any(len(v)>1 for v in splits.values()): raise Invalid(f"{key} cross-split leakage")
    return cases

def _instant(value):
    if type(value) is not str: raise Invalid("missing timestamp")
    try: stamp=datetime.fromisoformat(value.replace("Z","+00:00"))
    except ValueError as e: raise Invalid("invalid timestamp") from e
    if stamp.tzinfo is None: raise Invalid("timestamp requires offset")
    return stamp

def _sha(value,*,nullable=False,length=64):
    if value is None and nullable: return
    if type(value) is not str or len(value)!=length or any(c not in "0123456789abcdef" for c in value):
        raise Invalid("invalid digest")

def _count(value):
    if value is not None and (type(value) is not int or value<0): raise Invalid("invalid count")

CAPTURE_FIELDS=("schema","case_id","arm","mode","status","availability","query_sha256","started_at",
                "finished_at","locale","requested_market","observed_region","session_scope","version",
                "checkout_sha256","knowledge_sha256","packet_sha256","provider_calls","cost_usd_micros")

def validate_capture(row,case):
    """Only deidentified capture metadata, never raw output or account data."""
    exact(row,CAPTURE_FIELDS,"capture")
    if (row["schema"]!=SCHEMA or row["case_id"]!=case["case_id"] or row["arm"] not in ARMS
            or row["status"] not in STATUSES or row["query_sha256"]!=digest(case["prompt"])
            or row["locale"]!=case["locale"] or row["requested_market"]!=case["market"]):
        raise Invalid("attempt does not match frozen prompt or arm")
    if row["mode"] not in {"native_manual","tool_fallback","not_run"}:
        raise Invalid("unknown execution mode")
    if row["availability"] not in {"eligible","not_run","personalized","sign_in_required","access_unavailable",
                                  "captcha","feature_not_shown","unverified_region","unsupported","fallback_only","error"}:
        raise Invalid("unknown availability")
    if row["session_scope"] not in {"signed_out","isolated","personalized","unknown"}:
        raise Invalid("unknown session scope")
    region=row["observed_region"]
    if region is not None and (type(region) is not str or len(region)!=2 or not region.isupper() or not region.isalpha()):
        raise Invalid("region must be verified country or null")
    _sha(row["checkout_sha256"],nullable=True,length=40)
    for name in ("knowledge_sha256","packet_sha256"): _sha(row[name],nullable=True)
    for name in ("provider_calls","cost_usd_micros"): _count(row[name])
    v=row["version"]
    if v is not None and (type(v) is not str or not 1<=len(v)<=80 or
                          any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ._+-/" for c in v)):
        raise Invalid("version must be short product label or null")
    if row["mode"]=="not_run":
        if (row["status"]!="not_available" or row["availability"]!="not_run" or row["started_at"] is not None
                or row["finished_at"] is not None or row["packet_sha256"] is not None):
            raise Invalid("unattempted row cannot masquerade as result")
    elif _instant(row["finished_at"])<_instant(row["started_at"]): raise Invalid("reversed clock")
    if row["mode"]=="tool_fallback" and row["availability"]!="fallback_only": raise Invalid("fallback is not native")
    if row["availability"]=="eligible":
        scope={"signed_out"} if row["arm"] in GOOGLE else {"isolated"}
        if row["mode"]!="native_manual" or row["session_scope"] not in scope or region is None:
            raise Invalid("native comparator requires verified isolation and region")
        if row["arm"] not in GOOGLE and (not row["checkout_sha256"] or not row["knowledge_sha256"]):
            raise Invalid("Tabi requires code and knowledge pins")
        if row["status"] in {"ok","partial","no_solution"} and row["packet_sha256"] is None:
            raise Invalid("missing blinded licensed evidence packet")
    elif row["packet_sha256"] is not None or row["status"] in {"ok","partial","no_solution"}:
        raise Invalid("unavailable/fallback/personalized is not a native answer")
    return row

def blind_id(row,key):
    if type(key) is not bytes or len(key)<32: raise Invalid("private 32+ byte blinding key required")
    return hmac.new(key,digest(["blind-v1",row["case_id"],row["arm"],row["packet_sha256"]]).encode(),"sha256").hexdigest()

def review_index(captures,cases,key):
    return sorted([dict(blind_id=blind_id(r,key),case_id=r["case_id"],
                        prompt=cases[r["case_id"]]["prompt"],packet_sha256=r["packet_sha256"])
                   for r in captures if r["availability"]=="eligible" and r["packet_sha256"]],
                  key=lambda r:r["blind_id"])

def read_judgment(row):
    exact(row,("blind_id","rater_id","rubric","packet_sha256","scores","critical","actionable",
               "asserted_verified","supported_verified","unknown_claims","relevance_at_5"),"judgment")
    _sha(row["blind_id"]);_sha(row["packet_sha256"]);identifier(row["rater_id"])
    if row["rubric"]!=RUBRIC or type(row["critical"]) is not bool or type(row["actionable"]) is not bool:
        raise Invalid("invalid rubric/flags")
    exact(row["scores"],WEIGHTS,"rubric dimensions")
    if any(type(v) is not int or v not in (0,1,2) for v in row["scores"].values()): raise Invalid("invalid rubric score")
    for name in ("asserted_verified","supported_verified","unknown_claims"):
        if type(row[name]) is not int or row[name]<0: raise Invalid("invalid claim count")
    if row["supported_verified"]>row["asserted_verified"]: raise Invalid("inconsistent claim count")
    v=row["relevance_at_5"]
    if v is not None and (type(v) is not list or len(v)>5 or any(type(x) is not int or x not in (0,1,2) for x in v)):
        raise Invalid("invalid relevance@5")
    return row

def adjudicate(capture,judgments,key):
    """Two independent raters required. Discordance stays unscored."""
    rows=[read_judgment(r) for r in judgments]
    if len(rows)!=2 or len({r["rater_id"] for r in rows})!=2: raise Invalid("two distinct raters required")
    if any(r["blind_id"]!=blind_id(capture,key) or r["packet_sha256"]!=capture["packet_sha256"] for r in rows):
        raise Invalid("wrong evidence packet")
    discrete=("critical","actionable","asserted_verified","supported_verified","unknown_claims","relevance_at_5")
    if any(rows[0][k]!=rows[1][k] for k in discrete) or any(abs(rows[0]["scores"][k]-rows[1]["scores"][k])>1 for k in WEIGHTS):
        return {"state":"adjudication_required"}
    critical=rows[0]["critical"]
    score=sum(WEIGHTS[k]*(rows[0]["scores"][k]+rows[1]["scores"][k])/4 for k in WEIGHTS)
    return dict(state="scored",score=0.0 if critical else score,
                **{k:rows[0][k] if k!="actionable" else rows[0][k] and not critical for k in discrete})

def read_reference(row):
    exact(row,("case_id","feasible","reference_sha256","frozen_at"),"reference")
    identifier(row["case_id"])
    if row["feasible"] is not None and type(row["feasible"]) is not bool: raise Invalid("invalid feasibility")
    _sha(row["reference_sha256"]);_instant(row["frozen_at"])
    return row

def paired_ci(deltas,*,seed=90210,repetitions=2000):
    by_market=defaultdict(list)
    for (market,_),values in deltas.items():
        if values: by_market[market].append(sum(values)/len(values))
    values=[v for rows in by_market.values() for v in rows]
    mean=sum(values)/len(values) if values else None
    if len(values)<12 or len(by_market)!=len(MARKETS) or min(map(len,by_market.values()))<3:
        return dict(clusters=len(values),mean=mean,ci95=None)
    rng,boot=Random(seed),[]
    for _ in range(repetitions):
        draw=[x for rows in by_market.values() for x in rng.choices(rows,k=len(rows))]
        boot.append(sum(draw)/len(draw))
    boot.sort()
    return dict(clusters=len(values),mean=mean,ci95=[boot[int(.025*(repetitions-1))],boot[int(.975*(repetitions-1))]])

def report(cases,captures,judgments,*,arms,split,key=None,references=()):
    """Preserve planned denominators; only eligible, blinded native packets score."""
    if split not in SPLIT_SIZES or not arms or len(set(arms))!=len(arms) or not set(arms)<=set(ARMS):
        raise Invalid("invalid split/arms")
    selected={c["case_id"]:c for c in cases if c["split"]==split}
    reference,attempts={},{}
    for row in references:
        cid=read_reference(row)["case_id"]
        if cid not in selected or cid in reference: raise Invalid("out-of-plan/duplicate reference")
        reference[cid]=row
    for row in captures:
        exact(row,CAPTURE_FIELDS,"capture")
        pair=row["case_id"],row["arm"]
        if pair in attempts or pair[0] not in selected or pair[1] not in arms: raise Invalid("duplicate/out-of-plan attempt")
        attempts[pair]=validate_capture(row,selected[pair[0]])
        ref=reference.get(pair[0])
        if ref and row["started_at"] and _instant(ref["frozen_at"])>_instant(row["started_at"]):
            raise Invalid("reference sealed after attempt")
    reviews=defaultdict(list)
    for row in judgments: reviews[read_judgment(row)["blind_id"]].append(row)
    known={blind_id(r,key) for r in attempts.values() if r["packet_sha256"]}
    if set(reviews)-known: raise Invalid("judgment references unknown packet")
    accepted,info={},{}
    for arm in arms:
        arm_rows={cid:attempts[cid,arm] for cid in selected if (cid,arm) in attempts}
        statuses=Counter(r["status"] for r in arm_rows.values())
        scored,disputed=[],0
        for cid,row in arm_rows.items():
            rr=reviews.get(blind_id(row,key)) if row["packet_sha256"] else None
            if row["availability"]=="eligible" and rr and len(rr)>=2:
                score=adjudicate(row,rr,key)
                if score["state"]=="scored":
                    accepted[cid,arm]=score;scored.append(score)
                else: disputed+=1
        n=len(selected)
        def coverage(subset):
            return fraction(sum((cid,arm) in accepted for cid in subset),len(subset))
        feasible={cid for cid,r in reference.items() if r["feasible"] is True}
        infeasible={cid for cid,r in reference.items() if r["feasible"] is False}
        valid={cid for cid in selected if (item:=accepted.get((cid,arm))) and item["actionable"]
               and arm_rows[cid]["status"] in ("ok","partial")}
        correct_none=sum(cid in infeasible and r["status"]=="no_solution"
                         and (item:=accepted.get((cid,arm))) is not None and not item["critical"]
                         for cid,r in arm_rows.items())
        elapsed=sorted((_instant(r["finished_at"])-_instant(r["started_at"])).total_seconds()*1000
                       for cid,r in arm_rows.items() if cid in valid)
        relevance=[r["relevance_at_5"] for r in scored if r["relevance_at_5"] is not None]
        calls=[r["provider_calls"] for r in arm_rows.values() if r["provider_calls"] is not None]
        cost=[r["cost_usd_micros"] for r in arm_rows.values() if r["cost_usd_micros"] is not None]
        info[arm]=dict(planned=n,statuses=dict(statuses),not_captured=n-len(arm_rows),
            availability=dict(Counter(r["availability"] for r in arm_rows.values())),
            native_capture=fraction(sum(r["availability"]=="eligible" for r in arm_rows.values()),n),
            judged=coverage(selected),mean_score=sum(r["score"] for r in scored)/len(scored) if scored else None,
            actionable_all=fraction(len(valid&feasible),n),judged_actionable_all=fraction(len(valid),n),
            actionable_feasible=fraction(len(valid&feasible),len(feasible)),
            correct_no_solution=fraction(correct_none,len(infeasible)),reference_unknown=n-len(feasible)-len(infeasible),
            verified_claim_precision=fraction(sum(r["supported_verified"] for r in scored),sum(r["asserted_verified"] for r in scored)),
            unknown_claims=sum(r["unknown_claims"] for r in scored),
            ranked_relevance_at_5=fraction(sum(sum(v) for v in relevance),10*len(relevance)),
            median_time_to_usable_ms=median(elapsed) if elapsed else None,
            cost_known=fraction(len(cost),n),reported_cost_usd_micros=sum(cost) if cost else None,
            provider_calls_known=fraction(len(calls),n),reported_provider_calls=sum(calls) if calls else None,
            critical_failures=sum(r["critical"] for r in scored),adjudication_required=disputed,
            market_coverage={m:coverage([cid for cid,c in selected.items() if c["market"]==m]) for m in MARKETS},
            intent_coverage={i:coverage([cid for cid,c in selected.items() if c["intent"]==i]) for i in ("what","where")})
    paired={}
    for arm in arms:
        if arm=="tabi_new" or "tabi_new" not in arms: continue
        clusters=defaultdict(list)
        for cid,case in selected.items():
            a,b=accepted.get((cid,"tabi_new")),accepted.get((cid,arm))
            if a and b:
                left,right=attempts[cid,"tabi_new"],attempts[cid,arm]
                if left["observed_region"]!=right["observed_region"] or abs((_instant(left["started_at"])-_instant(right["started_at"])).total_seconds())>900:
                    continue
                if arm.startswith("tabi_no_") and any(left[k]!=right[k] for k in ("checkout_sha256","knowledge_sha256")): continue
                clusters[case["market"],case["cluster_id"]].append(a["score"]-b["score"])
        complete={k:v for k,v in clusters.items() if len(v)==sum(c["cluster_id"]==k[1] for c in selected.values())}
        values=[v for vs in complete.values() for v in vs]
        paired[arm]=dict(paired_cases=fraction(len(values),len(selected)),wins=sum(v>0 for v in values),
                         ties=sum(v==0 for v in values),losses=sum(v<0 for v in values),**paired_ci(complete))
    return dict(scope="prospective_manual_only_not_superiority",split=split,arms=info,paired_vs_tabi_new=paired)
