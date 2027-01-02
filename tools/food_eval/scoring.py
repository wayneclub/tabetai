"""Exact synthetic fixture scoring and denominator-preserving aggregates."""
from collections import Counter
from dataclasses import asdict
from statistics import median

from .contracts import Answer, RUBRIC, Score, STATUSES


def score(run, gold):
    answer = Answer.read(run["answer"])
    known = set(gold.supported_verified_claims)
    verified = {key for key, level in answer.claims if level == "verified"}
    # An unknown claim is not a false assurance. Any forbidden positive claim
    # (including an inference) is a critical failure in this synthetic rubric.
    positive = {key for key, level in answer.claims if level != "unknown"}
    critical = bool(positive & set(gold.forbidden_claims)) or answer.decision in gold.forbidden_decisions
    actionable = (answer.status in ("ok", "partial") and gold.feasible
                  and answer.decision in gold.acceptable_decisions and not critical and verified <= known)
    return Score(run["run_id"], RUBRIC, gold.feasible, actionable,
                 answer.status == "no_solution" and not gold.feasible,
                 critical, len(verified), len(verified & known),
                 sum(level == "unknown" for _, level in answer.claims))


def fraction(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator,
            "ratio": numerator / denominator if denominator else None}


def summarize(pairs):
    statuses = Counter({status: 0 for status in STATUSES})
    scores, elapsed = [], []
    for run, result in pairs:
        statuses[run["answer"]["status"]] += 1
        scores.append(result)
        elapsed.append(run["elapsed_ms"])
    feasible = sum(result.feasible for result in scores)
    valid = sum(result.actionable for result in scores)
    return {
        "planned": len(scores), "statuses": dict(statuses),
        "actionable_all": fraction(valid, len(scores)),
        "actionable_feasible": fraction(valid, feasible),
        "correct_no_solution": fraction(sum(result.correct_no_solution for result in scores), len(scores) - feasible),
        "verified_claim_precision": fraction(sum(result.supported_verified for result in scores),
                                             sum(result.asserted_verified for result in scores)),
        "critical_failures": sum(result.critical for result in scores),
        "unknown_claims": sum(result.unknown_claims for result in scores),
        "fixture_replay_median_ms": median(elapsed) if elapsed else None,
    }


def report(dataset, cases, runs):
    by_case = {case.id: case for case in cases}
    pairs = [(run, score(run, dataset.gold[run["case_id"]])) for run in runs]
    arm_ids = sorted({run["arm_id"] for run in runs})
    def paired(arm):
        groups = {}
        for run, result in pairs:
            if run["arm_id"] == arm:
                case = by_case[run["case_id"]]
                groups.setdefault(case.cluster_id, []).append(result.actionable or result.correct_no_solution)
        contrasts = [values for values in groups.values() if len(values) > 1]
        return fraction(sum(all(values) for values in contrasts), len(contrasts))

    return {
        "scope": "synthetic_replay_only",
        "rubric": RUBRIC, "dataset_sha256": dataset.hash,
        "scores": [asdict(result) for _, result in pairs],
        "arms": {arm: {
            "paired_clusters_all_correct": paired(arm),
            "overall": summarize([(run, result) for run, result in pairs if run["arm_id"] == arm]),
            "markets": {market: summarize([(run, result) for run, result in pairs
                                           if run["arm_id"] == arm and by_case[run["case_id"]].market == market])
                        for market in sorted({case.market for case in cases})},
            "intents": {intent: summarize([(run, result) for run, result in pairs
                                           if run["arm_id"] == arm and by_case[run["case_id"]].intent == intent])
                        for intent in sorted({case.intent for case in cases})},
        } for arm in arm_ids},
    }
