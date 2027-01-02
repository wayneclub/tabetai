"""Derived metadata from an already read review sample; never a population guarantee."""
from tabetai.domain.platforms import MAP_SOURCE, PLATFORMS, facts
from tabetai.domain.review_observation import exact_date, token

ALLOWED_REASONS = frozenset(("source_derivation_not_allowed", "unverified_branch", "no_sample",
                            "nonpublication_date_basis", "nonpopulation_date_coverage",
                            "no_capture_producer"))
ALLOWED_BASIS = frozenset(("bounded_review_list", "language_prioritized", "native_review_sample"))


def sample_capture(source, records, *, basis, branch_verified):
    """Only capture counts within the existing source-local permission lane."""
    if not token(source) or source not in PLATFORMS or basis not in ALLOWED_BASIS:
        return None
    out = dict(source=source, basis=basis, complete=False, reason="no_capture_producer")
    if source == MAP_SOURCE or not facts(source).mine_reviews:
        return dict(out, reason="source_derivation_not_allowed")
    if branch_verified is not True:
        return dict(out, reason="unverified_branch")
    if not isinstance(records, list) or not records:
        return dict(out, reason="no_sample")
    dates = [r.get("published_at") or r.get("submitted_at") for r in records
             if isinstance(r, dict) and not r.get("published_at_relative")]
    days = [day for d in dates if (day := exact_date(d))]
    dated = len(days)
    # Timestamps without an established local calendar day, visit months,
    # selected excerpts or a language-prioritized sample establish no windows.
    return dict(out, received=len(records), exact_publication_days=dated, distinct_publication_days=len(set(days)),
                reason="nonpopulation_date_coverage" if any(dates) else "nonpublication_date_basis")


def valid_captures(info):
    """Allowlist aggregate metadata; a capture is evidence of insufficiency, not complete coverage."""
    raw = info.get("_review_capture")
    if not isinstance(raw, list):
        return {}
    result = {}
    for c in raw:
        if not (isinstance(c, dict) and token(c.get("source")) and c["source"] in PLATFORMS
                and token(c.get("reason")) and c["reason"] in ALLOWED_REASONS and c.get("complete") is False):
            continue
        source = c["source"]
        permitted = source != MAP_SOURCE and facts(source).mine_reviews
        reason = c["reason"] if permitted else "source_derivation_not_allowed"
        out = {"reason": reason}
        if permitted and reason in ("nonpublication_date_basis", "nonpopulation_date_coverage"):
            if isinstance(c.get("basis"), str) and c["basis"] in ALLOWED_BASIS:
                out["basis"] = c["basis"]
            received, dated = c.get("received"), c.get("exact_publication_days")
            if type(received) is int and 0 <= received <= 10**10:
                out["received"] = received
                if type(dated) is int and 0 <= dated <= received:
                    out["exact_publication_days"] = dated
                    distinct = c.get("distinct_publication_days")
                    if type(distinct) is int and 0 <= distinct <= dated:
                        out["distinct_publication_days"] = distinct
        result[source] = out
    return result
