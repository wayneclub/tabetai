"""Reason and denominator metadata for review observations, never raw reviews."""
from collections import Counter, defaultdict

from tabetai.domain.platforms import MAP_SOURCE, PLATFORMS, facts
from tabetai.domain.review_aspects import visible_aspects
from tabetai.domain.review_capture import valid_captures
from tabetai.domain.review_observation import branch_key, token
from tabetai.domain.review_topics import MIN_SAMPLE, strong_topics

KINDS = ("platform_difference", "distribution", "aspects", "review_frequency", "trend_90d")
STATUSES = ("observed", "neutral", "insufficient")


def _detail(source, status, reason):
    return dict(source=source if token(source) and source in PLATFORMS else None,status=status,reason=reason)


def _fallback(row):
    source = row.get("rating_source") or row.get("provider")
    return source if token(source) and source in PLATFORMS else None


def _empty_reason(source):
    return ("source_derivation_not_allowed" if source and
            (source == MAP_SOURCE or not facts(source).mine_reviews) else "no_capture_producer")


def _aspect_details(row, info, captures):
    observed_native = {a["source"] for a in visible_aspects(row, info)}
    raw = info.get("review_topics")
    raw = raw if isinstance(raw,list) else []
    samples = [s for s in raw if isinstance(s,dict)
               and token(s.get("source")) and s["source"] in PLATFORMS
               and s.get("basis") == "deduplicated_text_sample" and type(s.get("sample_size")) is int
               and isinstance(s.get("topics"),dict)]
    source_set = set(captures) | observed_native | {s["source"] for s in samples}
    if own := _fallback(row):
        source_set.add(own)
    found = []
    for source in sorted(source_set):
        if source in observed_native:
            found.append(_detail(source,"observed","native_aspect_sample"))
        elif source == MAP_SOURCE or not facts(source).mine_reviews:
            found.append(_detail(source,"insufficient","source_derivation_not_allowed"))
        else:
            sample = [s for s in samples if s["source"] == source]
            if strong_topics(sample):
                found.append(_detail(source,"observed","source_local_text_opinions"))
            elif any(s["sample_size"] >= MIN_SAMPLE for s in sample):
                found.append(_detail(source,"neutral","no_strong_sample_opinion"))
            else:
                reason = ("too_few_sampled_texts" if sample else
                          "native_aspect_rights_not_attested" if facts(source).native_review_aspects else
                          captures.get(source,"no_capture_producer"))
                found.append(_detail(source,"insufficient",reason))
    return found


def _temporal_details(row, info, day, signal, captures):
    if signal["status"] != "insufficient":
        return [_detail(s,signal["status"],signal["reason"]) for s in signal["sources"]]
    kind = signal["kind"]
    spec = info.get("review_comparison")
    key = "frequency" if kind == "review_frequency" else "windows"
    reason = signal["reason"]
    own = _fallback(row)
    if not branch_key(row):
        return [_detail(own,"insufficient","missing_branch_identity")]
    if not day:
        return [_detail(own,"insufficient","destination_day_unverified")]
    if reason not in ("no_verified_frequency","no_verified_windows") or (isinstance(spec,dict) and spec.get(key)):
        return [_detail(s,"insufficient",reason) for s in signal["sources"] or [own]]
    return [_detail(s,"insufficient",r) for s,r in sorted(captures.items())] or [
        _detail(own,"insufficient",_empty_reason(own))]


def describe(row, info, day, signals, visible, histograms):
    """One row, five coverage decisions plus source-local typed reasons."""
    source = _fallback(row)
    captures = valid_captures(info)
    by_kind = {kind: [] for kind in KINDS}
    for signal in signals:
        kind = signal["kind"]
        status = signal["status"] if signal["status"] != "observed" or signal in visible else "insufficient"
        reason = signal["reason"] if status == signal["status"] else "unverified_summary"
        if kind == "distribution":
            s = signal["sources"][0]
            capture = histograms.get(s,{})
            if status == "insufficient":
                reason = capture.get("reason",reason)
                if reason == "no_native_histogram" and signal.get("basis") == "sample":
                    reason = "sample_only"
            by_kind[kind].append(_detail(s,status,reason))
        elif kind in ("trend_90d","review_frequency"):
            by_kind[kind].extend(_temporal_details(row,info,day,{**signal,"status":status,"reason":reason},captures))
        else:
            if reason == "no_verified_cohort":
                reason = ("missing_branch_identity" if not branch_key(row) else
                          "destination_day_unverified" if not day else "missing_reference_cohort")
            by_kind[kind].extend(_detail(s,status,reason) for s in signal["sources"] or [source])
    recorded = {item["source"] for item in by_kind["distribution"]}
    by_kind["distribution"].extend(_detail(s,"insufficient",v["reason"])
                                    for s,v in histograms.items() if s not in recorded and s in PLATFORMS)
    by_kind["aspects"] = _aspect_details(row,info,captures)
    diagnostics = {}
    for kind, rows in by_kind.items():
        if not rows:
            rows = [_detail(source,"insufficient","no_native_histogram" if kind=="distribution" else _empty_reason(source))]
        # The branch/venue is eligible if at least one genuine source is eligible.
        # Source counters remain independent; never sum their vote/sample denominators.
        primary = min(rows, key=lambda r: STATUSES.index(r["status"]))
        diagnostics[kind] = dict(status=primary["status"], reason=primary["reason"], sources=rows)
    return dict(coverage={k:v["status"] for k,v in diagnostics.items()},diagnostics=diagnostics)


def group_coverage(rows):
    """Counts for one delivery group, not percentages of the outside restaurant market."""
    rows = list(rows)
    coverage = {k: dict.fromkeys(STATUSES,0) for k in KINDS}
    reasons = defaultdict(Counter)
    sources = {k: defaultdict(Counter) for k in KINDS}
    source_reasons = {k: defaultdict(Counter) for k in KINDS}
    for row in rows:
        for kind in KINDS:
            diagnostic = (row.get("review_analysis_diagnostics") or {}).get(kind,{})
            status = (row.get("review_analysis_coverage") or {}).get(kind,"insufficient")
            status = status if status in STATUSES else "insufficient"
            coverage[kind][status] += 1
            reasons[kind][diagnostic.get("reason") or "no_capture_producer"] += 1
            for src in diagnostic.get("sources") or []:
                name, captured = src.get("source"),src.get("status")
                if token(name) and name in PLATFORMS and captured in STATUSES:
                    sources[kind][name][captured] += 1
                    source_reasons[kind][name][src.get("reason") or "no_capture_producer"] += 1
    rates = {}
    for kind,c in coverage.items():
        eligible = c["observed"]+c["neutral"]
        rates[kind] = dict(eligible=eligible, eligible_per_card=eligible/len(rows) if rows else None,
                           observed_per_eligible=c["observed"]/eligible if eligible else None)
    return dict(cards=len(rows), coverage=coverage, rates=rates,
                reason_counts={k: dict(reasons[k]) for k in KINDS},
                source_counts={k:{s:{status:c[status] for status in STATUSES} for s,c in sources[k].items()} for k in KINDS},
                source_reason_counts={k:{s:dict(c) for s,c in source_reasons[k].items()} for k in KINDS})
