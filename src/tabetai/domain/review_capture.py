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
    dated = sum(bool(exact_date(d)) for d in dates)
    # Timestamps without an established local calendar day, visit months,
    # selected excerpts or a language-prioritized sample establish no windows.
    return dict(out, received=len(records), exact_publication_days=dated,
                reason="nonpopulation_date_coverage" if any(dates) else "nonpublication_date_basis")


def valid_captures(info):
    """Allowlist aggregate metadata; a capture is evidence of insufficiency, not complete coverage."""
    raw = info.get("_review_capture")
    if not isinstance(raw, list):
        return {}
    return {c["source"]: c["reason"] for c in raw if isinstance(c, dict)
            and token(c.get("source")) and c["source"] in PLATFORMS
            and token(c.get("reason")) and c["reason"] in ALLOWED_REASONS and c.get("complete") is False}
