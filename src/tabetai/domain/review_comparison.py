"""Descriptive review evidence for a single verified branch. No I/O, persistence or scoring."""
from zoneinfo import ZoneInfoNotFoundError

from tabetai.domain.local_calendar import destination_for
from tabetai.domain.local_day import today_in
from tabetai.domain.platforms import PLATFORMS
from tabetai.domain.review_calibration import compare_sources
from tabetai.domain.review_distribution import evidence
from tabetai.domain.review_observation import branch_key, exact_date, number, result, token
from tabetai.domain.review_windows import compare_windows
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


def review_signals(row, info, *, as_of=None):
    """Current histogram plus explicitly supplied evidence, without inventing missing comparators."""
    row = row if isinstance(row, dict) else {}
    info = info if isinstance(info, dict) else {}
    if (info.get("_enrich_failed") or info.get("provider") not in (None, row.get("provider"))
            or identity_conflict(row, info) or any(row.get(k) and info.get(k)
                and str(row[k]) != str(info[k]) for k in ("provider_id", "id"))):
        info = {}
    spec = info.get("review_comparison")
    spec = spec if isinstance(spec, dict) else {}
    anchor, market, day = branch_key(row), row.get("market"), exact_date(as_of)
    return [*_shapes(row, info), compare_sources(spec.get("platforms"), anchor, market, day),
            compare_windows(spec.get("windows"), anchor, market, day)]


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
            or not all(type(n) is int and n >= 30 for n in ns)):
        return False
    if kind == "distribution":
        return (len(sources) == len(ns) == 1
                and item.get("reason") == "complete_source_histogram"
                and item.get("basis") in ("stars", "half_point_bands")
                and all(number(item.get(k)) and 0 <= item[k] <= 1
                        for k in ("low_share", "high_share", "top_share")))
    if kind == "platform_difference":
        return (len(sources) == len(ns) == 2 and len(set(sources)) == 2
                and item.get("reason") == "outlying_standing"
                and item.get("basis") == "matched_source_percentiles"
                and all(type(item.get(k)) is int and item[k] > 0
                        for k in ("matched_n", "calibration_n"))
                and bool(exact_date(item.get("as_of"))))
    high = item.get("high")
    return (len(sources) == 1 and len(ns) == 2
            and item.get("reason") == "change_in_observed_share"
            and item.get("basis") == "share_at_or_above_80pct_scale"
            and isinstance(high, list) and len(high) == 2
            and all(type(h) is int and 0 <= h <= n for h, n in zip(high, ns))
            and all(exact_date(item.get(k)) for k in ("prior_start", "recent_start", "end")))


def observed_signals(args, row, info):
    """Compute once during publication; legacy/direct renders use the same gate."""
    supplied = info.get("review_signals")
    items = supplied if isinstance(supplied, list) else review_signals(
        row, info, as_of=today_at_destination(args))
    return [item for item in items if _displayable(item)]
