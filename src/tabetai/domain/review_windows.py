"""Compare two finished adjacent 90-day windows of exact, dated native votes."""
from datetime import timedelta

from tabetai.domain.platforms import MAP_SOURCE, PLATFORMS, facts
from tabetai.domain.review_observation import exact_date, number, result, token
from tabetai.domain.review_distribution import wilson_lower

KIND, BASIS = "trend_90d", "share_at_or_above_80pct_scale"
Z = 2.241403  # Each Wilson interval is 97.5%; Bonferroni simultaneous nominal ~95%.
EFFECT = .15


def _read_window(w, first, last, anchor, market):
    if (not isinstance(w, dict) or w.get("verified_branch") is not True or w.get("branch") != anchor
            or w.get("market") != market or exact_date(w.get("start")) != first
            or exact_date(w.get("end")) != last or w.get("complete") is not True
            or w.get("date_basis") != "published" or w.get("method") != "all_published_ratings"):
        return None
    source, maximum = w.get("source"), w.get("maximum")
    if (not token(source) or source not in PLATFORMS or source == MAP_SOURCE
            or not facts(source).mine_reviews or not number(maximum)
            or maximum != facts(source).rating_max or not token(w.get("origin"))):
        return None
    votes, n = w.get("votes"), w.get("population_n")
    if not isinstance(votes, list) or type(n) is not int or n < 30 or n != len(votes):
        return None
    seen, high = set(), 0
    for v in votes:
        if not isinstance(v, dict):
            return None
        ident, stamp, rating = v.get("review_id"), exact_date(v.get("published_at")), v.get("rating")
        if (not token(ident) or ident in seen or not stamp or not first <= stamp <= last
                or v.get("published_at_relative") or not number(rating) or not 0 < rating <= maximum
                or v.get("source", source) != source or v.get("branch", anchor) != anchor):
            return None
        seen.add(ident)
        high += rating >= .8*maximum
    return (source, maximum, w["origin"]), seen, high


def trend_label(delta, lo, hi):
    if delta >= EFFECT and lo > 0:
        return "recent_higher"
    if delta <= -EFFECT and hi < 0:
        return "recent_lower"
    return None


def compare_windows(spec, anchor, market, as_of):
    def missing(reason):
        return result(KIND, BASIS, reason=reason)
    if not isinstance(spec, dict) or not anchor or not token(market) or not as_of:
        return missing("no_verified_windows")
    if spec.get("comparable") is not True or spec.get("known_seasonal_or_method_break") is not False:
        return missing("unknown_comparability")
    if as_of.toordinal() <= 180:
        return missing("invalid_period")
    prior_start, recent_start, last = (as_of - timedelta(days=n) for n in (180, 90, 1))
    earlier = _read_window(spec.get("prior"), prior_start, recent_start-timedelta(days=1), anchor, market)
    later = _read_window(spec.get("recent"), recent_start, last, anchor, market)
    if not earlier or not later or earlier[0] != later[0] or earlier[1] & later[1]:
        return missing("incomplete_or_mismatched_windows")
    a, b, na, nb = earlier[2], later[2], len(earlier[1]), len(later[1])
    delta = b/nb-a/na
    lo = wilson_lower(b, nb, Z) - (1-wilson_lower(na-a, na, Z))
    hi = (1-wilson_lower(nb-b, nb, Z)) - wilson_lower(a, na, Z)
    label = trend_label(delta, lo, hi)
    return result(KIND, BASIS, reason="change_in_observed_share" if label else "within_uncertainty",
                  status="observed" if label else "neutral", label=label,
                  sources=[earlier[0][0]], n=[na, nb], high=[a, b], maximum=earlier[0][1],
                  prior_start=str(prior_start), recent_start=str(recent_start), end=str(last),
                  effect=round(delta, 5), interval=[round(lo, 5), round(hi, 5)],
                  confidence="two_wilson_97_5_bonferroni", causal=False)
