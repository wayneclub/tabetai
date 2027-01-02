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
    result = {}
    google = info.get("google") or {}
    for entry in (row, info, *(row.get("also_on") or []), google):
        if not isinstance(entry, dict) or not entry:
            continue
        provider = MAP_SOURCE if entry is google else (
            entry.get("rating_source") or (source if entry is info else entry.get("provider") or source))
        if not isinstance(provider, str):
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
                capture[provider] = dict(reason=reason, n=summary["n"])
            elif provider not in result:
                reason = "no_native_histogram" if raw is None else "partial_or_invalid_histogram"
                if reason != "no_native_histogram" or provider not in capture:
                    capture[provider] = dict(reason=reason)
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
