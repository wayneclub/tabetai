"""Split-conformal comparison of *published standings*, not of venue quality."""
from bisect import bisect_left, bisect_right
from hashlib import sha256
from statistics import median

from tabetai.domain.platforms import PLATFORMS, facts
from tabetai.domain.review_observation import exact_date, number, result, token

KIND, BASIS = "platform_difference", "matched_source_percentiles"
STRATUM = ("market", "city", "category", "chain", "period")
MIN_PEERS, MIN_VOTES = 200, 30
P_LIMIT, GAP_FLOOR = .05, .20


def _record(raw, cohort, as_of, *, schema=None, date_cache=None):
    if (not isinstance(raw, dict) or raw.get("verified_branch") is not True
            or raw.get("cohort") != cohort or not token(raw.get("branch"))):
        return None
    ratings = raw.get("ratings")
    if not isinstance(ratings, list) or len(ratings) != 2:
        return None
    out = []
    for r in ratings:
        if not isinstance(r, dict):
            return None
        source, origin, method = r.get("source"), r.get("origin"), r.get("method")
        score, step, n, maximum = r.get("rating"), r.get("step"), r.get("n"), r.get("maximum")
        signature = (source, origin, method, maximum)
        # Peer source/method/scale must equal the already validated candidate
        # schema. Avoid a repeated platform lookup and token validation per peer.
        if schema is not None:
            if signature not in schema:
                return None
        elif (not token(source) or source not in PLATFORMS or not token(origin) or not token(method)
                or not number(maximum) or maximum != facts(source).rating_max):
            return None
        if (not number(score) or not number(step) or not 0 < score <= maximum
                or not 0 <= step <= maximum or type(n) is not int or not MIN_VOTES <= n <= 10**10):
            return None
        raw_date = r.get("as_of")
        if date_cache is not None and isinstance(raw_date, str):
            if raw_date not in date_cache:
                date_cache[raw_date] = exact_date(raw_date)
            stamp = date_cache[raw_date]
        else:
            stamp = exact_date(raw_date)
        if not stamp or stamp > as_of or stamp.year != as_of.year or stamp.month != as_of.month:
            return None
        out.append((signature, (score-step/2, score+step/2, n)))
    out.sort()
    if out[0][0][0] == out[1][0][0] or out[0][0][1] == out[1][0][1]:
        return None
    return tuple(i[0] for i in out), tuple(i[1] for i in out)


def _reference(train):
    from tabetai.domain.discovery_rank import FEW, MANY
    return [(sorted(x[j][0] for x in train), sorted(x[j][1] for x in train),
             min(MANY, max(FEW, median(x[j][2] for x in train)))) for j in range(2)]


def _midrank(values, value):
    return (bisect_left(values, value)+bisect_right(values, value))/(2*len(values))


def _delta(pair, refs):
    """Interval arithmetic includes displayed precision on both the candidate and peers."""
    bounds = []
    for (lo, hi, n), (lows, highs, usual) in zip(pair, refs):
        weight = n/(n+usual)
        bounds.append((.5+weight*(_midrank(highs, lo)-.5), .5+weight*(_midrank(lows, hi)-.5)))
    return (bounds[0][0]-bounds[1][1], bounds[0][1]-bounds[1][0])


def _fit(peers, schema, cohort, anchor, as_of):
    if not isinstance(peers, list) or len(peers) < MIN_PEERS:
        return None
    unique, date_cache = {}, {}
    for peer in peers:
        item = _record(peer, cohort, as_of, schema=schema, date_cache=date_cache)
        if not item or item[0] != schema:
            # Reject the supplied stratum rather than silently change its denominator.
            return None
        key = peer["branch"]
        if key == anchor or key in unique:
            return None
        unique[key] = item[1]
    keys = sorted(unique, key=lambda key: sha256(("review-split-v1:"+key).encode()).digest())
    split = len(keys)//2
    train, holdout = [unique[k] for k in keys[:split]], [unique[k] for k in keys[split:]]
    refs = _reference(train)
    train_deltas = [_delta(x, refs) for x in train]
    center = (median(x[0] for x in train_deltas), median(x[1] for x in train_deltas))
    return refs, center, holdout


def _magnitudes(delta, center):
    lo, hi = delta[0]-center[1], delta[1]-center[0]
    return max(0., lo, -hi), max(abs(lo), abs(hi))


def compare_sources(spec, anchor, market, as_of):
    def missing(reason):
        return result(KIND, BASIS, reason=reason)
    if not isinstance(spec, dict) or not anchor or not as_of or not token(market):
        return missing("no_verified_cohort")
    cohort = spec.get("cohort")
    if (not isinstance(cohort, dict) or any(not token(cohort.get(k)) for k in STRATUM)
            or cohort["period"] != as_of.isoformat()[:7] or cohort["market"] != market):
        return missing("unmatched_stratum")
    if (spec.get("independent_origins_verified") is not True
            or spec.get("representative_matched_sample") is not True):
        return missing("unverified_reference")
    target = spec.get("candidate")
    item = _record(target, cohort, as_of)
    if not item or target["branch"] != anchor:
        return missing("ineligible_target")
    schema, pair = item
    fit = _fit(spec.get("peers"), schema, cohort, anchor, as_of)
    if not fit:
        return missing("ineligible_peer_cohort")
    refs, center, holdout = fit
    delta = _delta(pair, refs)
    distance, _ = _magnitudes(delta, center)
    null = [_magnitudes(_delta(x, refs), center)[1] for x in holdout]
    # Finite sample p-value with conservative handling of ties and imprecise scores.
    p = (1 + sum(d >= distance - 1e-12 for d in null))/(1+len(null))
    observed = p <= P_LIMIT and distance >= GAP_FLOOR
    return result(KIND, BASIS, reason="outlying_standing" if observed else "within_uncertainty",
                  status="observed" if observed else "neutral", label=KIND if observed else None,
                  sources=[s[0] for s in schema], n=[r[2] for r in pair], as_of=as_of.isoformat(),
                  cohort={k: cohort[k] for k in STRATUM}, matched_n=len(spec["peers"]),
                  calibration_n=len(null), conservative_gap=round(distance, 5),
                  tail_p_upper=round(p, 6), confidence="split_conformal_95_if_exchangeable")
