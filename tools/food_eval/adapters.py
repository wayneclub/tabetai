"""Offline adapter boundary and the existing legacy smoke baseline."""
from .contracts import Arm
from .dataset import ARMS


def fixture_adapter(arm_id, answers):
    # Only replay authored answer records; this does not invoke an assistant.
    return Arm(arm_id, "fixture", "authored_fixture_replay"), lambda case: answers[(case.id, arm_id)].json()


def fixture_arms(answers):
    return [fixture_adapter(arm, answers) for arm in ARMS]


def legacy_smoke():
    """Exercise the unchanged legacy measure() on an entirely fictional panel."""
    from food_market_audit import CASES, EXPANSION, measure

    results = []
    for market, primary in CASES.items():
        panel = [primary] + [(area, keyword, primary[2], pattern)
                             for area, keyword, pattern in EXPANSION.get(market, ())]
        for case in panel:
            area, keyword, _, _ = case
            for action in ("search", "recommend"):
                rows = [
                    {"name": keyword, "address": area, "url": "https://example.invalid/one",
                     "food_match": {"basis": "item", "item": keyword}},
                    {"name": "", "address": "", "url": "https://example.invalid/two"},
                ]
                result = measure(market, {"restaurants": rows}, case)
                results.append({"id": f"{market}/{keyword}/{action}", "metrics": result})
    return {"scope": "synthetic_legacy_smoke_only", "planned": len(results), "rows": results}
