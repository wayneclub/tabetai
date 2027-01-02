"""Offline pairwise proposals for independent, blinded review-policy evaluation.

No caller in live ranking. Outputs are absolute pair-local offsets, not
additive score components. A studied policy may only swap adjacent peers
within an existing, verified eligibility tier.
"""
from hashlib import sha256
import json
from string import hexdigits

from tabetai.domain.platforms import MAP_SOURCE, PLATFORMS, facts
from tabetai.domain.review_comparison import review_signals, shadow_tiebreak
from tabetai.domain.review_distribution import wilson_lower
from tabetai.domain.review_observation import branch_key, exact_date, number, token
from tabetai.domain.review_topics import strong_topics
from tabetai.domain.venue import identity_conflict

POLICY = "review_adjacent_tiebreak_v1"
# A supported opinion is relevant only to the explicitly requested preference.
# Freshness/cleanliness are not safety evidence; taste/value/reputation are
# already correlated with existing score components.
TOPICS = frozenset(("noise", "service", "speed", "waiting", "portions"))


def _digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in hexdigits for c in value)


def receipt_digest(receipt):
    """Stable content identity; the approved digest must come from a separate reviewer."""
    try:
        return sha256(json.dumps(receipt, sort_keys=True, separators=(",", ":"), allow_nan=False
                                 ).encode()).hexdigest()
    except (TypeError, ValueError, RecursionError):
        return None


def _gate(receipt, approved_digest, as_of, feature):
    if (not isinstance(receipt, dict) or not _digest(approved_digest)
            or receipt_digest(receipt) != approved_digest or receipt.get("policy") != POLICY
            or receipt.get("feature") != feature or receipt.get("independent_blind_holdout") is not True
            or receipt.get("outcome_type") != "adjudicated_pair_preferences"
            or receipt.get("metric") != "paired_preference_gain"
            or receipt.get("preregistered_policy") is not True or not token(receipt.get("study_id"))
            or not _digest(receipt.get("benchmark_sha256")) or not token(receipt.get("baseline_revision"))
            or not _digest(receipt.get("scope_sha256"))):
        return False
    reviewed_at, completed_at = map(exact_date, (receipt.get("reviewed_at"), receipt.get("completed_at")))
    if not reviewed_at or not completed_at or not completed_at <= reviewed_at <= as_of:
        return False
    wins, losses, ties = (receipt.get(k) for k in ("wins", "losses", "ties"))
    if any(type(n) is not int or not 0 <= n <= 10**9 for n in (wins, losses, ties)):
        return False
    n = wins + losses + ties
    # Count ties as non-wins. A selected/synthetic control or an inconclusive
    # interval is not a positive independent outcome result.
    gain = receipt.get("gain_lower_95")
    return (n >= 30 and number(gain) and 0 < gain <= wilson_lower(wins, n)-.5
            and token(receipt.get("market")) and token(receipt.get("source")))


def _snapshot(item, receipt, feature):
    if not isinstance(item, dict) or item.get("eligible") is not True or item.get("eligibility_verified") is not True:
        return False
    row, info = item.get("row"), item.get("info")
    if (not isinstance(row, dict) or not isinstance(info, dict) or not branch_key(row)
            or row.get("market") != receipt.get("market")
            or info.get("_enrich_failed") or identity_conflict(row, info)
            or info.get("provider") not in (None, row.get("provider"))
            or any(row.get(k) and info.get(k) and str(row[k]) != str(info[k]) for k in ("id", "provider_id"))):
        return False
    tier, features = item.get("tier"), item.get("baseline_features")
    if (not isinstance(tier, (list, tuple)) or not tier
            or any(type(x) not in (int, bool) for x in tier)
            or not isinstance(features, (list, tuple)) or not features or any(not token(x) for x in features)
            or not number(item.get("score")) or not _digest(item.get("request_sha256"))
            or item.get("baseline_revision") != receipt.get("baseline_revision")
            or item.get("scope_sha256") != receipt.get("scope_sha256")):
        return False
    # A feature must replace its correlated contribution in the studied
    # baseline, not add another reward to the same observation.
    existing = set(features)
    if feature == "trend_90d":
        return not existing.intersection(("recent_reviews", "review_basis", "review_trend_90d"))
    return not existing.intersection((feature, "review_aspects", "review_topics", feature.partition(":")[2]))


def _trend(item, source, day, expected):
    for obs in review_signals(item["row"], item["info"], as_of=day):
        if (obs["kind"] == "trend_90d" and obs["status"] == "observed"
                and obs["label"] == expected and obs["sources"] == [source]):
            return True
    return False


def _aspect(item, topic, source, sign):
    row, info = item["row"], item["info"]
    if (item.get("native_opinion_evidence_verified") is not True or source != row.get("provider")
            or source == MAP_SOURCE or source not in PLATFORMS or not facts(source).mine_reviews
            or any(entry.get("rating_source", source) not in (None, source) for entry in (row, info))):
        return False
    samples = info.get("review_topics")
    if not isinstance(samples, list):
        return False
    native = [s for s in samples if isinstance(s, dict) and s.get("source") == source]
    if len(native) != 1 or type(native[0].get("sample_size")) is not int or native[0]["sample_size"] < 30:
        return False
    scoped = native[0].get("topics")
    if not isinstance(scoped, dict) or topic not in scoped:
        return False
    observed = strong_topics([dict(native[0], topics={topic: scoped[topic]})])
    # Existing same-source opinion thresholds, but no contradictory polarity.
    return len(observed) == 1 and observed[0]["polarity"] == sign


def propose_shadow_order(ordered, *, as_of, feature, requested_topic=None, enabled=False,
                         receipt=None, approved_receipt_sha256=None):
    """Evaluate only adjacent pairs in an immutable supplied baseline ordering.

    Offsets are *absolute* and comparison-local; never add them to persisted
    or displayed ranking scores. Returned index order is an offline shadow.
    Each index participates in at most one successful swap.
    """
    order = list(range(len(ordered)))
    result = dict(policy=POLICY, mode="shadow_only", live=False, reason="disabled",
                  order=order, offsets=[0.0]*len(order), swaps=[])
    if enabled is not True:
        return result
    day = exact_date(as_of)
    topic = feature.partition(":")[2] if isinstance(feature, str) and feature.startswith("aspect:") else None
    valid_feature = feature == "trend_90d" or topic in TOPICS and topic == requested_topic
    if not day or not valid_feature or not _gate(receipt, approved_receipt_sha256, day, feature):
        return dict(result, reason="unverified_holdout_or_feature")
    result.update(reason="no_qualifying_pairs", receipt_sha256=approved_receipt_sha256,
                  study_id=receipt["study_id"], feature=feature)
    # An invalid baseline cannot establish a safe adjacent tie. Do not reorder
    # around a missing row or guess whether a dietary/booking tier is complete.
    if not all(_snapshot(item, receipt, feature) for item in ordered):
        return dict(result, reason="unverified_baseline")
    branches = [branch_key(item["row"]) for item in ordered]
    tiers = [tuple(item["tier"]) for item in ordered]
    if (len(set(branches)) != len(branches) or len(set(map(len, tiers))) > 1
            or len({item["request_sha256"] for item in ordered}) > 1
            or len({frozenset(item["baseline_features"]) for item in ordered}) > 1
            or any((tier, -item["score"]) > (next_tier, -right["score"])
                   for tier, next_tier, item, right in zip(tiers, tiers[1:], ordered, ordered[1:]))):
        return dict(result, reason="unverified_baseline")
    source = receipt["source"]
    i = 0
    while i+1 < len(order):
        leader, follower = ordered[i:i+2]
        gap = leader["score"]-follower["score"]
        if topic:
            proof = _aspect(leader, topic, source, "negative") and _aspect(follower, topic, source, "positive")
        else:
            proof = _trend(leader, source, day, "recent_lower") and _trend(follower, source, day, "recent_higher")
        if tiers[i] == tiers[i+1] and 0 <= gap < 2 and proof:
            offset = shadow_tiebreak(2, enabled=True, validation=receipt)
            if offset > gap:
                order[i:i+2] = i+1, i
                result["offsets"][i+1] = offset
                result["swaps"].append(dict(earlier=i, later=i+1, source=source, baseline_gap=gap))
                i += 2
                continue
        i += 1
    if result["swaps"]:
        result["reason"] = "validated_shadow_pairs"
    return result
