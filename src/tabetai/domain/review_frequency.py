"""Source-local frequency of dated published ratings, never reviewer intent."""
from datetime import timedelta

from tabetai.domain.platforms import MAP_SOURCE, PLATFORMS, facts
from tabetai.domain.review_distribution import wilson_lower
from tabetai.domain.review_integrity import trailing_counts
from tabetai.domain.review_observation import exact_date, result, token

KIND, BASIS = "review_frequency", "complete_publication_day_counts"
MIN_POSTS = 30
MIN_PRIOR = 8
NULL_SHARE = 7/35


def _source_ok(source):
    return token(source) and source in PLATFORMS and source != MAP_SOURCE and facts(source).mine_reviews


def _window(spec, anchor, market, day):
    """A verified denominator and exact branch/local days, not a newest-page guess."""
    first, last = day-timedelta(days=35), day-timedelta(days=1)
    if (not isinstance(spec, dict) or spec.get("verified_branch") is not True
            or spec.get("complete") is not True or spec.get("comparable") is not True
            or spec.get("known_seasonal_or_method_break") is not False
            or spec.get("branch") != anchor or spec.get("market") != market
            or spec.get("date_basis") != "published" or spec.get("method") != "all_published_ratings"
            or exact_date(spec.get("start")) != first
            or exact_date(spec.get("end")) != last):
        return None
    source, votes, population = spec.get("source"), spec.get("votes"), spec.get("population_n")
    if (not _source_ok(source) or not token(spec.get("origin")) or not isinstance(votes, list)
            or type(population) is not int or population != len(votes)):
        return None
    dates, seen = [], set()
    for vote in votes:
        if not isinstance(vote, dict):
            return None
        ident, stamp = vote.get("review_id"), exact_date(vote.get("published_at"))
        if (not token(ident) or ident in seen or not stamp or not first <= stamp <= last
                or vote.get("published_at_relative") or vote.get("source", source) != source
                or vote.get("branch", anchor) != anchor):
            return None
        seen.add(ident)
        dates.append(stamp)
    return source, dates


def frequency_label(prior, recent, lo, hi):
    if prior+recent < MIN_POSTS or prior < MIN_PRIOR:
        return None
    # Require a two-fold directional rate change AND approximate 95% score
    # interval support under a constant-rate conditional binomial model.
    if recent >= 8 and 4*recent >= 2*prior and lo > NULL_SHARE:
        return "frequency_higher"
    if 8*recent <= prior and hi < NULL_SHARE:
        return "frequency_lower"
    return None


def _signal(source, dates, day):
    recent, prior = trailing_counts(dates, day-timedelta(days=1))
    total = recent+prior
    if total < MIN_POSTS or prior < MIN_PRIOR:
        return result(KIND, BASIS, reason="too_few_dated_records", sources=[source], n=[prior,recent])
    lo = wilson_lower(recent, total)
    hi = 1-wilson_lower(prior, total)
    label = frequency_label(prior, recent, lo, hi)
    return result(KIND, BASIS, status="observed" if label else "neutral", label=label,
                  reason="change_in_observed_posting_rate" if label else "within_uncertainty",
                  sources=[source], n=[prior,recent], as_of=day.isoformat(),
                  prior_start=str(day-timedelta(days=35)), recent_start=str(day-timedelta(days=7)),
                  end=str(day-timedelta(days=1)), rate_ratio=round(4*recent/prior,5),
                  recent_share_interval=[round(lo,5),round(hi,5)],
                  confidence="wilson_95_conditional_constant_rate", causal=False)


def compare_frequency(spec, trend, anchor, market, day):
    """Use an attested 35-day population, or reuse the validated 90-day trend input."""
    if not anchor or not token(market) or not day or day.toordinal() <= 35:
        return result(KIND, BASIS, reason="no_verified_frequency")
    spec = spec if isinstance(spec, dict) else {}
    if read := _window(spec.get("frequency"), anchor, market, day):
        return _signal(*read, day)
    # A valid recent 90-day population also covers the two shorter windows.
    # A missing or incomplete trend input never implies that the 35 days are complete.
    if trend.get("status") in ("observed", "neutral"):
        window = spec["windows"]["recent"]
        source = window["source"]
        if _source_ok(source):
            first = day-timedelta(days=35)
            dates = [exact_date(v["published_at"]) for v in window["votes"]]
            return _signal(source, [d for d in dates if first <= d < day], day)
    return result(KIND, BASIS, reason="no_verified_frequency")
