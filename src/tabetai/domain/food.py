"""Pure evidence-readiness rules; no retrieval, medical advice or prose."""
from datetime import datetime, timezone


def parse_instant(value):
    """Accept timezone-aware RFC3339 timestamps only."""
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("Expected RFC3339 timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp requires an offset")
    return parsed.astimezone(timezone.utc)


def claim_readiness(claim, sources, *, as_of):
    """Return evidence gates, not culinary truth or a safety certification.

    Call after schema validation. Expired evidence is never silently current.
    Runtime ranking and venue eligibility are intentionally outside F0–F1.
    """
    now = parse_instant(as_of)
    reasons = []
    if claim["review_status"] != "reviewed":
        reasons.append("not_reviewed")
    if not claim["verified_at"]:
        reasons.append("verification_missing")
    elif parse_instant(claim["verified_at"]) > now:
        reasons.append("verification_in_future")
    if claim["confidence"] == "unknown":
        reasons.append("confidence_unknown")
    if claim["assertion"] == "disputed":
        reasons.append("source_conflict")
    dates = [claim["freshness"][k] for k in ("expires_at", "next_review_at")]
    if not any(dates):
        reasons.append("freshness_missing")
    elif any(parse_instant(date) <= now for date in dates if date):
        reasons.append("evidence_expired")
    for source_id in claim["source_ids"]:
        source = sources.get(source_id)
        if not source:
            reasons.append("source_missing")
        elif source["kind"] in {"legacy", "inference"}:
            reasons.append("source_unverified")
    # Inference can inform an explicitly tentative explanation, never safety.
    if claim["predicate"] == "has_dietary_status" and claim["basis"] in {
        "recipe_inference", "legacy_import"
    }:
        reasons.append("safety_inference_forbidden")
    return {"status": "unverified" if reasons else "evidence_current",
            "reason_codes": sorted(set(reasons))}
