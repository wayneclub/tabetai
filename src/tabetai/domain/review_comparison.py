"""Descriptive review evidence for a single verified branch. No I/O, persistence or scoring."""
from datetime import timedelta
from zoneinfo import ZoneInfoNotFoundError

from tabetai.domain.local_calendar import destination_for
from tabetai.domain.local_day import today_in
from tabetai.domain.platforms import MAP_SOURCE, PLATFORMS, facts
from tabetai.domain.review_calibration import compare_sources, MIN_PEERS, P_LIMIT, GAP_FLOOR
from tabetai.domain.review_distribution import evidence, shape_signal
from tabetai.domain.review_aspects import visible_aspects
from tabetai.domain.review_frequency import compare_frequency, frequency_label, MIN_POSTS, MIN_PRIOR, KIND as FREQUENCY
from tabetai.domain.review_topics import MIN_SAMPLE, strong_topics
from tabetai.domain.review_observation import branch_key, exact_date, number, result, token
from tabetai.domain.review_windows import compare_windows, trend_label
from tabetai.domain.venue import identity_conflict


def _shapes(row, info):
    # Use the adapter's native scale/complete buckets, not an inferred population.
    labels = {"split": "distribution_split", "concentrated": "distribution_concentrated"}
    if not token(row.get("provider")) or row["provider"] not in PLATFORMS:
        return
    for obs in evidence(row, info, strict_totals=True):
        source, basis = obs["source"], obs["basis"]
        meta = dict(sources=[source], n=[obs["n"]], maximum=obs["maximum"])
        if source not in PLATFORMS or basis == "sample" or obs.get("different_total") or obs.get("missing_total"):
            yield result("distribution", basis, reason="not_full_population", **meta)
            continue
        if obs["n"] < 30:
            yield result("distribution", basis, reason="too_few_votes", **meta)
            continue
        label = labels.get(obs.get("signal"))
        yield result("distribution", basis, status="observed" if label else "neutral", label=label,
                     reason="complete_source_histogram", confidence="wilson_95_tail_bounds",
                     low_share=obs["low"]/obs["n"], high_share=obs["high"]/obs["n"],
                     top_share=obs["counts"][-1]/obs["n"], same_bucket=obs["same_bucket"], **meta)


def _matched_info(row, info):
    if not isinstance(info, dict):
        return {}
    if (info.get("_enrich_failed") or info.get("provider") not in (None, row.get("provider"))
            or identity_conflict(row, info) or any(row.get(k) and info.get(k)
                and str(row[k]) != str(info[k]) for k in ("provider_id", "id"))):
        return {}
    return info


def review_signals(row, info, *, as_of=None):
    """Current histogram and eligible comparisons, never inventing missing evidence."""
    row = row if isinstance(row, dict) else {}
    info = _matched_info(row, info)
    spec = info.get("review_comparison")
    spec = spec if isinstance(spec, dict) else {}
    anchor, market, day = branch_key(row), row.get("market"), exact_date(as_of)
    trend = compare_windows(spec.get("windows"), anchor, market, day)
    return [*_shapes(row, info), compare_sources(spec.get("platforms"), anchor, market, day),
            trend, compare_frequency(spec, trend, anchor, market, day)]


def shadow_tiebreak(requested_points, *, enabled=False, validation=None):
    """Offline replay only. Never called from a ranking path; evidence alone earns no points."""
    if enabled is not True or not number(requested_points) or not isinstance(validation, dict):
        return 0.0
    # A pre-registered, independent held-out preference comparison, not detector labels.
    if (validation.get("independent_blind_holdout") is not True
            or not token(validation.get("study_id"))
            or validation.get("metric") != "paired_preference_gain"
            or not number(validation.get("gain_lower_95"))
            or not 0 < validation["gain_lower_95"] <= 1):
        return 0.0
    return max(-2.0, min(2.0, requested_points))


_LABELS = {
    "platform_difference": "platform_difference",
    "distribution_split": "distribution",
    "distribution_concentrated": "distribution",
    "recent_higher": "trend_90d",
    "recent_lower": "trend_90d",
    "frequency_higher": FREQUENCY,
    "frequency_lower": FREQUENCY,
}


def today_at_destination(args):
    destination = destination_for(args)
    zone = destination.get("timezone") if isinstance(destination, dict) else None
    if zone:
        try:
            return today_in(zone)
        except (ZoneInfoNotFoundError, ValueError, TypeError):
            pass
    return None


def _adjacent_periods(item, prior_days, recent_days):
    p, r, end = map(exact_date, (item.get("prior_start"), item.get("recent_start"), item.get("end")))
    return p and r and end and (r-p).days == prior_days and (end-r).days == recent_days-1


def _interval(raw):
    return (isinstance(raw, list) and len(raw) == 2
            and all(number(x) for x in raw) and raw[0] <= raw[1])


def _displayable(item):
    """A persisted summary may be incomplete or from an older schema."""
    if not isinstance(item, dict) or item.get("status") != "observed":
        return False
    label, kind = item.get("label"), item.get("kind")
    if not token(label) or _LABELS.get(label) != kind or kind not in _LABELS.values():
        return False
    sources, ns = item.get("sources"), item.get("n")
    if (not isinstance(sources, list) or not sources
            or not all(token(src) and src in PLATFORMS for src in sources)
            or not isinstance(ns, list) or not ns
            or not all(type(n) is int and (0 if kind == FREQUENCY else 30) <= n <= 10**10 for n in ns)):
        return False
    if kind == "distribution":
        if not (len(sources) == len(ns) == 1
                and item.get("reason") == "complete_source_histogram"
                and item.get("basis") in ("stars", "half_point_bands")
                and all(number(item.get(k)) and 0 <= item[k] <= 1
                        for k in ("low_share", "high_share", "top_share"))):
            return False
        low, high, top = (item[k] for k in ("low_share", "high_share", "top_share"))
        n = ns[0]
        if low+high > 1+1e-9 or top > high:
            return False
        counts = [round(x*n) for x in (low,high,top)]
        if any(abs(x*n-k) > 1e-5 for x,k in zip((low,high,top),counts)):
            return False
        return label == "distribution_"+str(shape_signal(*counts,n))
    if kind == "platform_difference":
        return (len(sources) == len(ns) == 2 and len(set(sources)) == 2
                and item.get("reason") == "outlying_standing"
                and item.get("basis") == "matched_source_percentiles"
                and type(item.get("matched_n")) is int and item["matched_n"] >= MIN_PEERS
                and type(item.get("calibration_n")) is int and item["calibration_n"] >= MIN_PEERS//2
                and number(item.get("conservative_gap")) and item["conservative_gap"] >= GAP_FLOOR
                and number(item.get("tail_p_upper")) and 0 < item["tail_p_upper"] <= P_LIMIT
                and bool(exact_date(item.get("as_of"))))
    if kind == FREQUENCY:
        interval, ratio = item.get("recent_share_interval"), item.get("rate_ratio")
        if not (len(sources) == 1 and len(ns) == 2 and sum(ns) >= MIN_POSTS and ns[0] >= MIN_PRIOR
                and facts(sources[0]).mine_reviews and sources[0] != MAP_SOURCE
                and item.get("reason") == "change_in_observed_posting_rate"
                and item.get("basis") == "complete_publication_day_counts"
                and _adjacent_periods(item, 28, 7)
                and _interval(interval) and 0 <= interval[0] <= interval[1] <= 1
                and number(ratio) and abs(ratio-4*ns[1]/ns[0]) <= .00001
                and item.get("causal") is False):
            return False
        return label == frequency_label(*ns,*interval)
    high, interval, effect = item.get("high"), item.get("interval"), item.get("effect")
    if not (len(sources) == 1 and len(ns) == 2 and sources[0] != MAP_SOURCE
            and facts(sources[0]).mine_reviews
            and item.get("reason") == "change_in_observed_share"
            and item.get("basis") == "share_at_or_above_80pct_scale"
            and isinstance(high, list) and len(high) == 2
            and all(type(h) is int and 0 <= h <= n for h, n in zip(high, ns))
            and _adjacent_periods(item, 90, 90)
            and _interval(interval) and -1 <= interval[0] <= interval[1] <= 1
            and number(effect) and abs(effect-(high[1]/ns[1]-high[0]/ns[0])) <= .00001
            and item.get("causal") is False):
        return False
    return label == trend_label(effect,*interval)


def observed_signals(args, row, info):
    """Compute once during publication; legacy/direct renders use the same gate."""
    supplied = info.get("review_signals")
    items = supplied if isinstance(supplied, list) else review_signals(
        row, info, as_of=today_at_destination(args))
    return [item for item in items if _displayable(item)]


def _aspect_coverage(row, info):
    samples = info.get("review_topics")
    if visible_aspects(row, info) or (isinstance(samples, list) and strong_topics(samples)):
        return "observed"
    if isinstance(samples, list) and any(
            isinstance(s, dict) and s.get("basis") == "deduplicated_text_sample"
            and type(s.get("sample_size")) is int and s["sample_size"] >= MIN_SAMPLE
            and token(s.get("source")) and s["source"] in PLATFORMS and s["source"] != MAP_SOURCE
            and facts(s["source"]).mine_reviews and isinstance(s.get("topics"), dict)
            for s in samples):
        return "neutral"
    return "insufficient"


def review_analysis(args, row, info):
    """Five default evidence gates. Publish only verified observations and coverage counts."""
    coverage = {kind: "insufficient" for kind in
                ("platform_difference", "distribution", "aspects", FREQUENCY, "trend_90d")}
    row = row if isinstance(row, dict) else {}
    info = _matched_info(row, info)
    signals = review_signals(row, info, as_of=today_at_destination(args))
    visible = []
    for item in signals:
        kind, status = item["kind"], item["status"]
        if _displayable(item):
            visible.append(item)
            coverage[kind] = "observed"
        elif coverage[kind] != "observed" and status == "neutral":
            coverage[kind] = "neutral"
    coverage["aspects"] = _aspect_coverage(row, info)
    return {"signals": visible, "coverage": coverage}
