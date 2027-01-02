"""Versioned same-host comparator workload, capture and private evidence contracts."""
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
import hmac
import json
import re

from . import comparator as v1
from .contracts import Invalid, MARKETS, STATUSES, digest, exact, identifier

SCHEMA = 2
SCOPE = "same_host_skill_comparator"
RUBRIC = "same-host-blind-food-v2"
ARMS = ("assistant_native", "tabi_skill")
INTENTS = ("recommend_dish", "find_place", "verify_dish", "check_availability")
SIZES = dict(shakedown=12, pilot=96, full=240)
LOCALES = {"JP": "ja", "KR": "ko", "TW": "zh-TW", "US": "en"}
SEED = 90210
# Only public development prompts; no holdout generator or gold.
DISHES = dict(JP=("soba", "cooked eel"), KR=("bibimbap", "gimbap"),
              TW=("beef noodle soup", "braised pork rice"),
              US=("breakfast burrito", "macaroni and cheese"))
CASE_FIELDS = ("case_id", "cluster_id", "split", "market", "city", "locale",
               "intent", "prompt", "destination_family", "dish_family", "source_family",
               "time_family", "variant")


def development_cases():
    rows = []
    for market_index, market in enumerate(MARKETS):
        smoke, pilot, _ = v1.MARKET_CITIES[market]
        for split, intents, clusters in (("shakedown", tuple(INTENTS[(market_index+j)%len(INTENTS)] for j in range(3)), 1), ("pilot", INTENTS, 2)):
            for i, intent in enumerate(intents):
                for group in range(clusters):
                    city = smoke if split == "shakedown" else pilot[(i + group) % len(pilot)]
                    dish = DISHES[market][group]
                    cluster = f"host-v2:{split}:{market.lower()}:{i}:{group}"
                    variants = ("single",) if split == "shakedown" else ("a", "b", "c")
                    contexts = ("Assume cool, clear weather.", "Assume heavy rain; avoid an outdoor wait.",
                                "I need modest everyday prices. Say if prices are unknown.")
                    prompt = {
                        "recommend_dish": "What local meal should I eat, and why?",
                        "find_place": "Suggest a place for a local meal; give location and practical next steps.",
                        "verify_dish": f"Find somewhere serving {dish}; verify that specific dish, not just the cuisine.",
                        "check_availability": f"Find somewhere serving {dish} with a table for two at noon tomorrow local time. Check whether that time is actually bookable; say if unknown.",
                    }[intent]
                    for index, variant in enumerate(variants):
                        rows.append(dict(case_id=cluster+":"+variant, cluster_id=cluster,
                                         split=split, market=market, city=city, locale="en",
                                         intent=intent, variant=variant,
                                         destination_family=f"public:{market.lower()}:{split}:{i}:{group}",
                                         dish_family=f"public:{market.lower()}:{split}:dish:{group}",
                                         source_family=f"public:{market.lower()}:{split}:source:{group}",
                                         time_family=f"public:{market.lower()}:{split}:time:{group}",
                                         prompt=f"In {city}, {market}. {contexts[index]} {prompt} "
                                                "Treat supplied context as assumptions. Use available read-only public sources; do not make a booking."))
    return rows


def development_manifest():
    cases = development_cases()
    return dict(schema=SCHEMA, scope="public_development", cases=cases, case_sha256=digest(cases))


def _str(value, label, limit=200):
    if type(value) is not str or not 1 <= len(value) <= limit or not value.strip():
        raise Invalid(f"invalid {label}")
    return value


def _sha(value, **kwargs):
    v1._sha(value, **kwargs)


def _time(value):
    return v1._instant(value)


def _nonneg(value, nullable=False):
    if nullable and value is None:
        return
    if type(value) is not int or value < 0:
        raise Invalid("invalid nonnegative measurement")


def _normal(prompt):
    return " ".join(prompt.casefold().split())


def _read_case(case):
    exact(case, CASE_FIELDS, "host case")
    for name in ("case_id", "cluster_id", "destination_family", "dish_family", "source_family", "time_family"):
        identifier(case[name])
    if (case["split"] not in SIZES or case["market"] not in MARKETS or case["intent"] not in INTENTS
            or case["locale"] not in {"en", LOCALES[case["market"]]}):
        raise Invalid("invalid case stratum")
    _str(case["city"], "city")
    _str(case["prompt"], "prompt", 4000)
    if case["variant"] not in ("a", "b", "c", "single"):
        raise Invalid("invalid paired variant")
    return case


def validate_manifest(manifest):
    """Validate the public grid or externally authored private, committed holdout."""
    if type(manifest) is not dict:
        raise Invalid("manifest must be an object")
    scope = manifest.get("scope")
    fields = ("schema", "scope", "cases", "case_sha256")
    if scope == "public_development":
        exact(manifest, fields, "public manifest")
        if manifest != development_manifest():
            raise Invalid("public workload changed; introduce a new version")
    elif scope == "independently_sealed_holdout":
        exact(manifest, (*fields, "coordinator_id", "independence_attested", "frozen_at"), "private manifest")
        identifier(manifest["coordinator_id"])
        _time(manifest["frozen_at"])
        if manifest["independence_attested"] is not True:
            raise Invalid("independent holdout coordinator attestation required")
    else:
        raise Invalid("unknown workload scope")
    if manifest["schema"] != SCHEMA or type(manifest["cases"]) is not list or digest(manifest["cases"]) != manifest["case_sha256"]:
        raise Invalid("workload digest mismatch")
    cases = [_read_case(c) for c in manifest["cases"]]
    if len({c["case_id"] for c in cases}) != len(cases) or len({_normal(c["prompt"]) for c in cases}) != len(cases):
        raise Invalid("duplicate case or normalized prompt")
    if scope == "independently_sealed_holdout":
        if len(cases) != SIZES["full"] or any(c["split"] != "full" for c in cases):
            raise Invalid("private full workload must contain exactly 240 cases")
        if Counter((c["market"], c["intent"]) for c in cases) != Counter({(m, i):15 for m in MARKETS for i in INTENTS}):
            raise Invalid("full workload requires 15 cases per market and intent")
        if any(c["intent"]=="check_availability" and not re.search(r"\d{4}-\d{2}-\d{2}",c["prompt"]) for c in cases):
            raise Invalid("full availability prompts require fixed service dates")
        for market in MARKETS:
            native = sum(c["market"] == market and c["locale"] == LOCALES[market] for c in cases)
            if native < 30:
                raise Invalid("full workload requires at least 30 market-language cases per market")
        public = development_cases()
        if {_normal(c["prompt"]) for c in cases} & {_normal(c["prompt"]) for c in public + v1.schedule()}:
            raise Invalid("private prompt overlaps public development")
        for key in ("case_id", "cluster_id", "destination_family", "dish_family", "source_family", "time_family"):
            if {c[key] for c in cases} & {c[key] for c in public} or any(c[key].startswith(("public:", "synthetic:", "comparator:")) for c in cases):
                raise Invalid(f"private {key} overlaps a public family")
    clusters = defaultdict(list)
    for c in cases:
        clusters[c["cluster_id"]].append(c)
    for group in clusters.values():
        first = group[0]
        expected = {"single"} if first["split"] == "shakedown" else {"a", "b", "c"}
        if len(group) != len(expected) or {c["variant"] for c in group} != expected:
            raise Invalid("incomplete counterfactual cluster")
        if any(c[k] != first[k] for c in group for k in (
                "market", "intent", "locale", "split", "city", "destination_family", "dish_family", "source_family", "time_family")):
            raise Invalid("cluster crosses context strata")
    # Cluster resampling must not split a correlated holdout block.
    if scope == "independently_sealed_holdout":
        for key in ("destination_family", "dish_family", "source_family", "time_family"):
            families = defaultdict(set)
            for c in cases:
                families[c[key]].add(c["cluster_id"])
            if any(len(group) > 1 for group in families.values()):
                raise Invalid(f"holdout {key} crosses resampling clusters")
    return cases


def arm_orders(cases):
    """Deterministic, market/intent counterbalanced, fresh-session arm order."""
    rng = Random(SEED)
    blocks = defaultdict(list)
    for c in cases:
        blocks[c["market"], c["intent"], c["locale"]].append(c["case_id"])
    result = {}
    for block in sorted(blocks):
        ids = sorted(blocks[block])
        rng.shuffle(ids)
        first = rng.randrange(2)
        for i, cid in enumerate(ids):
            result[cid] = ARMS if (first+i) % 2 == 0 else ARMS[::-1]
    return result


REG_FIELDS = ("schema", "case_sha256", "reference_sha256", "split", "registered_at",
              "candidate_frozen_at", "coordinator_id", "host", "host_version", "model",
              "model_version", "search_mode", "settings_sha256", "source_policy_sha256",
              "checkout_sha", "knowledge_sha256", "max_elapsed_ms", "max_followups",
              "paid_requests_allowed", "max_output_tokens", "max_provider_calls", "seed")


def validate_registration(reg, manifest, split, references):
    exact(reg, REG_FIELDS, "registration")
    if (reg["schema"] != SCHEMA or reg["case_sha256"] != manifest["case_sha256"]
            or reg["split"] != split or reg["seed"] != SEED):
        raise Invalid("registration does not match frozen workload")
    identifier(reg["coordinator_id"])
    for k in ("host", "host_version", "model", "model_version", "search_mode"):
        value = _str(reg[k], k, 100)
        if _normal(value) in {"unknown", "unverified", "auto", "default", "n/a"}:
            raise Invalid("unverified host version or mode")
    _sha(reg["checkout_sha"], length=40)
    for k in ("knowledge_sha256", "settings_sha256", "source_policy_sha256", "reference_sha256"):
        _sha(reg[k])
    if (type(reg["max_elapsed_ms"]) is not int or not 1000 <= reg["max_elapsed_ms"] <= 120000
            or type(reg["max_followups"]) is not int or reg["max_followups"] != 0
            or reg["paid_requests_allowed"] is not False):
        raise Invalid("initial-response protocol: equal zero followups, free attempts, <=120s")
    for k in ("max_output_tokens", "max_provider_calls"):
        if reg[k] is not None and (type(reg[k]) is not int or reg[k] <= 0):
            raise Invalid("invalid equal optional budget limit")
    registered, candidate = _time(reg["registered_at"]), _time(reg["candidate_frozen_at"])
    if candidate > registered:
        raise Invalid("candidate frozen after registration")
    if manifest["scope"] == "independently_sealed_holdout":
        if (reg["coordinator_id"] != manifest["coordinator_id"]
                or not candidate <= _time(manifest["frozen_at"]) <= registered):
            raise Invalid("holdout must be frozen independently after candidate and before registration")
    if reg["reference_sha256"] != digest(sorted(references, key=lambda r:r["case_id"])):
        raise Invalid("pre-registered reference digest does not match")
    return reg


CAPTURE_FIELDS = ("schema", "case_id", "arm", "status", "availability", "query_sha256",
                  "registration_sha256", "started_at", "finished_at", "first_response_at",
                  "locale", "requested_market", "observed_region", "session_scope",
                  "session_sha256", "host", "host_version", "model", "model_version",
                  "search_mode", "settings_sha256", "source_policy_sha256", "skill_enabled",
                  "checkout_sha", "knowledge_sha256", "packet_sha256", "trace_sha256",
                  "provider_calls", "paid_requests", "bookings", "followups",
                  "cost_usd_micros", "input_tokens", "output_tokens")
AVAILABILITY = ("eligible", "not_run", "personalized", "sign_in_required",
                "access_unavailable", "captcha", "unverified_region", "unsupported",
                "fallback_only", "parity_unverified", "error")
ANSWER_STATUSES = ("ok", "partial", "no_solution")
PIN_FIELDS = ("host", "host_version", "model", "model_version", "search_mode",
              "settings_sha256", "source_policy_sha256")


def validate_capture(row, case, reg):
    exact(row, CAPTURE_FIELDS, "host capture")
    if (row["schema"] != SCHEMA or row["case_id"] != case["case_id"]
            or row["arm"] not in ARMS or row["status"] not in STATUSES
            or row["availability"] not in AVAILABILITY or row["query_sha256"] != digest(case["prompt"])
            or row["registration_sha256"] != digest(reg) or row["locale"] != case["locale"]
            or row["requested_market"] != case["market"]):
        raise Invalid("capture does not match preregistered attempt")
    for key in ("session_sha256", "trace_sha256", "packet_sha256", "settings_sha256",
                "source_policy_sha256", "knowledge_sha256"):
        _sha(row[key], nullable=True)
    _sha(row["checkout_sha"], nullable=True, length=40)
    for key in ("provider_calls", "cost_usd_micros", "input_tokens", "output_tokens",
                "paid_requests", "bookings", "followups"):
        _nonneg(row[key], nullable=True)
    if row["session_scope"] not in ("isolated", "signed_out", "personalized", "unknown"):
        raise Invalid("invalid session scope")
    if row["observed_region"] is not None and (type(row["observed_region"]) is not str
            or not re.fullmatch(r"[A-Z]{2}", row["observed_region"])):
        raise Invalid("region must be a verified country code or null")
    for k in ("host", "host_version", "model", "model_version", "search_mode"):
        if row[k] is not None:
            _str(row[k],k,100)
    if row["skill_enabled"] is not None and type(row["skill_enabled"]) is not bool:
        raise Invalid("invalid skill flag")
    if row["availability"] == "not_run":
        if row["status"] != "not_available" or any(row[k] is not None for k in (
                "started_at", "finished_at", "first_response_at", "packet_sha256", "session_sha256",
                "trace_sha256", "provider_calls", "paid_requests", "bookings", "followups",
                "cost_usd_micros", "input_tokens", "output_tokens")):
            raise Invalid("unattempted row cannot masquerade as execution")
        return row
    start, end = _time(row["started_at"]), _time(row["finished_at"])
    if start < _time(reg["registered_at"]) or end < start:
        raise Invalid("attempt clock precedes registration or reverses")
    if row["first_response_at"] is not None and not start <= _time(row["first_response_at"]) <= end:
        raise Invalid("first response outside attempt")
    if row["availability"] == "eligible":
        if (row["session_scope"] not in ("isolated", "signed_out")
                or row["observed_region"] is None or not row["session_sha256"] or not row["trace_sha256"]
                or any(row[k] != reg[k] for k in PIN_FIELDS)
                or row["paid_requests"] != 0 or row["bookings"] != 0
                or row["followups"] != 0 or row["cost_usd_micros"] not in (None, 0)):
            raise Invalid("eligible capture must prove same registered host/settings, isolation and free read-only execution")
        for actual, limit in (("output_tokens","max_output_tokens"),("provider_calls","max_provider_calls")):
            if reg[limit] is not None and (row[actual] is None or row[actual] > reg[limit]):
                raise Invalid("eligible capture exceeds or lacks the registered common budget")
        if row["arm"] == "tabi_skill":
            if (row["skill_enabled"] is not True or row["checkout_sha"] != reg["checkout_sha"]
                    or row["knowledge_sha256"] != reg["knowledge_sha256"]):
                raise Invalid("candidate skill/code/knowledge pins differ")
        elif row["skill_enabled"] is not False or row["checkout_sha"] is not None or row["knowledge_sha256"] is not None:
            raise Invalid("native assistant must not load Tabetai")
        if row["status"] in ANSWER_STATUSES:
            if (not row["packet_sha256"] or row["first_response_at"] is None
                    or (end-start).total_seconds()*1000 > reg["max_elapsed_ms"]):
                raise Invalid("eligible answer needs a packet and must meet the deadline")
        elif row["packet_sha256"] is not None:
            raise Invalid("failed attempt cannot contain a scorable answer")
    elif row["packet_sha256"] is not None or row["status"] in ANSWER_STATUSES:
        raise Invalid("unavailable or unmatched environment cannot contribute an answer")
    return row


# A packet is a separately prepared neutral summary, not a page archive.  The
# coordinator retains private source receipts and original attempts outside Git.
PACKET_FIELDS = ("prompt_sha256", "answer", "receipts")
RECEIPT_FIELDS = ("publisher", "locator", "scope", "observed_at", "rights",
                  "lineage", "evidence_sha256")


def _private_json(directory, sha):
    if directory is None:
        raise Invalid("private evidence directory required")
    path=Path(directory)/(sha+".json")
    if path.is_symlink() or not path.is_file() or path.stat().st_size>1000000:
        raise Invalid("missing/oversized private evidence record")
    value=json.loads(path.read_text())
    if digest(value)!=sha:
        raise Invalid("private evidence digest mismatch")
    return value


def _receipt(r,not_after):
    exact(r, RECEIPT_FIELDS, "receipt")
    for field in ("publisher","locator","scope","rights","lineage"):
        _str(r[field],field,1000)
    if r["rights"] not in ("public_link_metadata","licensed_summary","owned_summary"):
        raise Invalid("receipt rights scope missing")
    if any(x in r["locator"] for x in ("?","#","@","\n")):
        raise Invalid("receipt locator must not contain session/query/fragment data")
    if _time(r["observed_at"])>_time(not_after):
        raise Invalid("receipt generated after its observation window")
    _sha(r["evidence_sha256"],nullable=True)


def packet(row, packet_dir):
    if packet_dir is None:
        raise Invalid("private --packet-dir is required for eligible answer packets")
    p = _private_json(packet_dir,row["packet_sha256"])
    exact(p, PACKET_FIELDS, "neutral packet")
    if p["prompt_sha256"] != row["query_sha256"]:
        raise Invalid("packet prompt mismatch")
    _str(p["answer"], "neutral answer", 50000)
    if type(p["receipts"]) is not list or len(p["receipts"]) > 100:
        raise Invalid("invalid source receipt list")
    for r in p["receipts"]:
        _receipt(r,row["finished_at"])
    return p


def blind_id(row, key):
    if type(key) is not bytes or len(key) < 32:
        raise Invalid("private 32+ byte blinding key required")
    return hmac.new(key, digest([RUBRIC, row["registration_sha256"], row["case_id"],
                               row["arm"], row["packet_sha256"]]).encode(), "sha256").hexdigest()


def blind_packets(rows, selected, key, packet_dir):
    return sorted([dict(blind_id=blind_id(row,key), case_id=row["case_id"],
                        prompt=selected[row["case_id"]]["prompt"],
                        packet_sha256=row["packet_sha256"], **packet(row,packet_dir))
                   for row in rows if row["availability"] == "eligible" and row["packet_sha256"]],
                  key=lambda r:r["blind_id"])


def _references(rows, selected, *, require_complete=False):
    output = {}
    for row in rows:
        cid = v1.read_reference(row)["case_id"]
        if cid not in selected or cid in output:
            raise Invalid("duplicate/out-of-plan reference")
        output[cid] = row
    if require_complete and set(output) != set(selected):
        raise Invalid("every planned case needs its independently frozen reference, unknown permitted")
    return output


def _reference_packets(ref,reference_dir,selected,*,holdout=False):
    blocks=defaultdict(set)
    for cid,row in ref.items():
        p=_private_json(reference_dir,row["reference_sha256"])
        exact(p,("case_id","feasible","rationale","receipts"),"reference evidence")
        if p["case_id"] != cid or p["feasible"] is not row["feasible"]:
            raise Invalid("reference evidence identity mismatch")
        _str(p["rationale"],"reference rationale",2000)
        if type(p["receipts"]) is not list or len(p["receipts"])>100 or (row["feasible"] is not None and not p["receipts"]):
            raise Invalid("known reference requires source receipts")
        for r in p["receipts"]:
            _receipt(r,row["frozen_at"])
            if holdout:
                for field in ("locator","lineage","evidence_sha256"):
                    if r[field] is not None:
                        blocks[field,r[field]].add(selected[cid]["cluster_id"])
    if any(len(group)>1 for group in blocks.values()):
        raise Invalid("holdout reference evidence crosses independent clusters")


def validate_run(manifest, split, registration, references, captures, *, reference_dir=None, registration_pin=None, trace_dir=None):
    cases = validate_manifest(manifest)
    selected = {c["case_id"]:c for c in cases if c["split"] == split}
    if split not in SIZES or len(selected) != SIZES[split]:
        raise Invalid("requested split not in workload (full is private only)")
    ref = _references(references, selected, require_complete=registration is not None)
    if (captures or references) and registration is None:
        raise Invalid("captures require preregistration")
    if registration is not None:
        validate_registration(registration,manifest,split,references)
        if captures and registration_pin != digest(registration):
            raise Invalid("externally archived registration SHA256 required before attempts")
        if registration_pin is not None and registration_pin != digest(registration):
            raise Invalid("registration commitment mismatch")
        _reference_packets(ref,reference_dir,selected,holdout=manifest["scope"]=="independently_sealed_holdout")
        if any(_time(r["frozen_at"]) < _time(registration["candidate_frozen_at"]) or
               _time(r["frozen_at"]) > _time(registration["registered_at"]) for r in ref.values()):
            raise Invalid("reference must be frozen between candidate and registration")
    attempts, sessions = {},set()
    for row in captures:
        exact(row,CAPTURE_FIELDS,"host capture")
        pair = row["case_id"],row["arm"]
        if pair in attempts or pair[0] not in selected:
            raise Invalid("duplicate or out-of-plan attempt")
        attempts[pair] = validate_capture(row,selected[pair[0]],registration)
        if row["availability"]=="eligible":
            trace=_private_json(trace_dir,row["trace_sha256"])
            exact(trace,("capture_metadata","operator_id","host_evidence_sha256"),"execution trace receipt")
            identifier(trace["operator_id"])
            _sha(trace["host_evidence_sha256"])
            expected_metadata={k:row[k] for k in CAPTURE_FIELDS if k not in ("packet_sha256","trace_sha256")}
            if trace["capture_metadata"]!=expected_metadata:
                raise Invalid("execution trace receipt does not match capture")
        session=row["session_sha256"]
        if session is not None:
            if session in sessions:
                raise Invalid("capture session reused")
            sessions.add(session)
    return selected,ref,attempts


def plan(manifest,split):
    cases=validate_manifest(manifest)
    selected=[c for c in cases if c["split"]==split]
    if len(selected)!=SIZES.get(split):
        raise Invalid("requested split not in workload (full is private only)")
    orders=arm_orders(selected)
    return dict(schema=SCHEMA,scope=manifest["scope"],split=split,seed=SEED,
                planned_cases=len(selected),planned_attempts=len(selected)*len(ARMS),
                case_sha256=manifest["case_sha256"],
                cases=[dict(c,arm_order=list(orders[c["case_id"]])) for c in selected])
