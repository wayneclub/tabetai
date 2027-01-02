"""Source-specific rating evidence. Distribution flags are descriptive and never score a venue."""
from math import isfinite, sqrt

from tabetai.domain.platforms import DEFAULT, MAP_SOURCE, facts

_WORDS = ("one", "two", "three", "four", "five")


def counts(raw, maximum):
    """Accept explicit complete buckets only. Missing categories are not zero votes."""
    if isinstance(raw, dict):
        keys = [tuple(str(i) for i in range(1, maximum + 1)), tuple(range(1, maximum + 1))]
        if maximum == 5:
            keys.extend((_WORDS, tuple(word + "RatingCount" for word in _WORDS)))
        for key in keys:
            if set(raw) == set(key):
                raw = [raw[k] for k in key]
                break
    if not isinstance(raw, list) or len(raw) != maximum:
        return None
    if any(type(n) is not int or not 0 <= n <= 10**10 for n in raw):
        return None
    return raw if sum(raw) else None


# Internal native observations keep the bins and independent vote total from
# one response together. Diagnostics expose counts, never the vector or IDs.
NATIVE_HISTOGRAM = "_native_histogram"
CAPTURE_STATES = frozenset(("complete", "not_started", "not_offered", "pending", "cancelled",
                            "failed", "unverified_branch", "reader_unavailable", "deferred", "parse_empty"))
CAPTURE_REASONS = frozenset(("no_native_histogram", "partial_or_invalid_histogram",
                             "native_vote_total_missing", "native_vote_total_mismatch",
                             "too_few_votes", "complete_source_histogram", "sample_only",
                             "conflicting_source_histograms", "unverified_branch"))


def native_histogram(raw, total, *, bands=False, state="complete"):
    """Atomic source aggregate from one identified branch read, or an explicit absence."""
    size = 9 if bands else 5
    bins = counts(raw, size)
    valid_total = type(total) is int and 0 < total <= 10**10
    reason = ("unverified_branch" if state == "unverified_branch" else
              "partial_or_invalid_histogram" if state == "parse_empty" else
              "no_native_histogram" if raw is None else
              "partial_or_invalid_histogram" if not bins else
              "native_vote_total_missing" if not valid_total else
              "native_vote_total_mismatch" if sum(bins) != total else
              "too_few_votes" if total < 30 else "complete_source_histogram")
    out = dict(basis="half_point_bands" if bands else "stars", reason=reason,
               state=state if state in CAPTURE_STATES else "failed")
    if state == "unverified_branch":
        return out
    if valid_total:
        out["native_vote_total"] = total
    if isinstance(raw, (dict, list)):
        out["bins_present"] = min(len(raw), size+1)
    if bins:
        out.update(bins=bins, histogram_total=sum(bins))
    return out


def histogram_metadata(observation):
    """Only the reviewed aggregate schema crosses the diagnostic boundary."""
    if not isinstance(observation, dict):
        return {}
    out = {}
    for key, allowed in (("reason", CAPTURE_REASONS), ("state", CAPTURE_STATES),
                         ("basis", ("stars", "half_point_bands"))):
        if isinstance(observation.get(key), str) and observation[key] in allowed:
            out[key] = observation[key]
    for key in ("native_vote_total", "histogram_total", "bins_present", "n"):
        n = observation.get(key)
        if type(n) is int and 0 <= n <= 9*10**10:
            out[key] = n
    return out


def histogram_eligible(observation):
    """Require matching totals in the same source observation; no other response supplies one."""
    if (not isinstance(observation, dict) or observation.get("state") != "complete"
            or observation.get("basis") not in ("stars", "half_point_bands")):
        return False
    size = 9 if observation.get("basis") == "half_point_bands" else 5
    bins = counts(observation.get("bins"), size)
    total = observation.get("native_vote_total")
    return bool(bins and type(total) is int and 0 < total <= 10**10 and sum(bins) == total)


def preferred_histogram(*captures):
    """A later partial answer cannot erase a previously received complete observation."""
    known = [c for c in captures if isinstance(c, dict)]
    return next((c for c in known if histogram_eligible(c)),
                next((c for c in known if c.get("reason") != "no_native_histogram"), known[0] if known else None))


def wilson_lower(n, total, z=1.96):
    """Wilson score lower endpoint (95% two-sided by default)."""
    p = n / total
    return (p + z*z/(2*total) - z*sqrt((p*(1-p)+z*z/(4*total))/total))/(1+z*z/total)


_lower = wilson_lower  # Existing opinion and offline audit readers use the 95% default.


def shape_signal(low, high, top, total):
    """One source's full histogram, after validation of its vote total."""
    if total < 30:
        return None
    if wilson_lower(low, total) >= .15 and wilson_lower(high, total) >= .15 and low+high >= .8*total:
        return "split"
    if total >= 100 and wilson_lower(top, total) >= .90:
        return "concentrated"
    return None


def distribution(source, raw, reviews=None, *, bands=False, strict_totals=False):
    maximum = facts(source).rating_max
    bins = counts(raw, 9 if bands else maximum)
    if not bins:
        return None
    total = sum(bins)
    # Tabelog groups [1,1.5), ... [4.5,5), and exactly 5.
    low = sum(bins[:4 if bands else 2*maximum//5])
    high = sum(bins[6 if bands else 4*maximum//5-1:])
    # The probability that two independently drawn votes land in the same bucket.
    agreement = sum(n*(n-1) for n in bins)/(total*(total-1)) if total > 1 else None
    result = dict(source=source, same_bucket=round(agreement, 4) if agreement is not None else None, basis="half_point_bands" if bands else "stars",
                  counts=bins, n=total, low=low, high=high, maximum=maximum)
    if strict_totals and (type(reviews) is not int or reviews <= 0):
        result["missing_total"] = True
        return result
    if type(reviews) is int and reviews > 0 and abs(total-reviews) > (0 if strict_totals else max(2, reviews*.05)):
        result["different_total"] = True
    if result.get("different_total"):
        return result
    if signal := shape_signal(low, high, bins[-1], total):
        result["signal"] = signal
    return result


def evidence(row, info, *, strict_totals=False, capture=None):
    """Never infer a population from selected excerpts or aggregate syndicated feeds twice."""
    source = row.get("rating_source") or row.get("provider") or DEFAULT
    result, native = {}, {}
    google = info.get("google") or {}
    for entry in (row, info, *(row.get("also_on") or []), *(info.get("_review_histogram_sources") or []), google):
        if not isinstance(entry, dict) or not entry:
            continue
        provider = MAP_SOURCE if entry is google else (
            entry.get("rating_source") or (source if entry is info else entry.get("provider") or source))
        if not isinstance(provider, str):
            continue
        if NATIVE_HISTOGRAM in entry:
            # A producer marks its own snapshot, including failure or absence.
            # Never fill the native denominator from a list row or other response.
            obs = entry[NATIVE_HISTOGRAM]
            if isinstance(obs, dict):
                native.setdefault(provider, []).append(obs)
            continue
        raw = entry.get("review_counts_by_rating")
        if provider == MAP_SOURCE:
            raw = entry.get("histogram") or raw
        bands = provider == DEFAULT and bool(entry.get("rating_half_bands"))
        if bands:
            raw = entry["rating_half_bands"]
        reviews = entry.get("rating_vote_count") or entry.get("reviews") or entry.get("source_reviews")
        if not reviews and provider == source:
            reviews = row.get("source_reviews") or row.get("reviews")
        if strict_totals and facts(provider).histogram_requires_native_total:
            # A text-review or visit count is not an independently published native vote total.
            reviews = entry.get("rating_vote_count")
            if reviews is None and provider == source:
                reviews = row.get("rating_vote_count")
        summary = distribution(provider, raw, reviews, bands=bands, strict_totals=strict_totals)
        if summary:
            result[provider] = summary
        if capture is not None:
            # Only aggregate reason codes, never raw rating vectors or venue IDs.
            if summary:
                reason = ("native_vote_total_missing" if summary.get("missing_total") else
                          "native_vote_total_mismatch" if summary.get("different_total") else
                          "too_few_votes" if summary["n"] < 30 else "complete_source_histogram")
                capture[provider] = {**histogram_metadata(native_histogram(raw, reviews, bands=bands)),
                                     "reason": reason, "n": summary["n"]}
            elif provider not in result:
                reason = "no_native_histogram" if raw is None else "partial_or_invalid_histogram"
                if reason != "no_native_histogram" or provider not in capture:
                    capture[provider] = {**histogram_metadata(native_histogram(raw, reviews, bands=bands)),
                                         "reason": reason}
    # Native producer observations supersede legacy mixed fields from the
    # same source. If two complete snapshots disagree on eligibility/signals,
    # do not manufacture a shape by stitching them together.
    for provider, observations in native.items():
        chosen = preferred_histogram(*reversed(observations))
        valid = [item for item in observations if histogram_eligible(item)]
        summaries = [distribution(provider, item["bins"], item["native_vote_total"],
                                  bands=item.get("basis") == "half_point_bands", strict_totals=True)
                     for item in valid]
        summaries = [item for item in summaries if item]
        result.pop(provider, None)
        if capture is not None:
            capture[provider] = histogram_metadata(chosen)
        if len({s.get("signal") for s in summaries}) > 1:
            if capture is not None:
                capture[provider]["reason"] = "conflicting_source_histograms"
            continue
        if summaries:
            result[provider] = summaries[-1]
            if capture is not None:
                capture[provider]["n"] = summaries[-1]["n"]
        elif chosen and chosen.get("bins"):
            summary = distribution(provider, chosen["bins"], chosen.get("native_vote_total"),
                                   bands=chosen.get("basis") == "half_point_bands", strict_totals=True)
            # A branch without an eligible observation must not yield a chip,
            # even if its two count fields happen to match.
            if summary:
                summary["missing_total"] = True
                result[provider] = summary
    if source not in result:
        values = [r.get("rating") for r in info.get("reviews_recent") or () if isinstance(r, dict)]
        values = [x for x in values if type(x) in (int, float) and 0 < x <= facts(source).rating_max and isfinite(x)]
        if values:
            result[source] = dict(source=source, basis="sample", n=len(values),
                                  maximum=facts(source).rating_max, low=sum(x <= .4*facts(source).rating_max for x in values),
                                  high=sum(x >= .8*facts(source).rating_max for x in values))
    return list(result.values())


def rating_gap(row, info):
    """Largest observed same-scale gap for audit only. Never compare a feed with itself."""
    observed = {}

    def add(source, score, total):
        if (isinstance(source, str) and source and type(score) in (int, float)
                and type(total) is int and total >= 30 and 0 < score <= facts(source).rating_max):
            observed.setdefault(source, (score, total))

    source = row.get("rating_source") or row.get("provider") or DEFAULT
    add(source, row.get("source_rating"), row.get("source_reviews"))
    add(source, row.get("rating"), row.get("reviews"))
    for other in row.get("also_on") or ():
        if isinstance(other, dict):
            add(other.get("rating_source") or other.get("provider"), other.get("rating"), other.get("reviews"))
    google = info.get("google") or {}
    add(MAP_SOURCE, google.get("rating"), google.get("reviews"))
    gaps = []
    for high, (a, n) in observed.items():
        for low, (b, m) in observed.items():
            maximum = facts(high).rating_max
            if maximum == facts(low).rating_max and a-b >= maximum/5 - 1e-9:
                gaps.append(dict(higher=high, lower=low, difference=round(a-b, 3), maximum=maximum,
                                 higher_n=n, lower_n=m))
    return max(gaps, key=lambda pair: pair["difference"]/pair["maximum"], default=None)
