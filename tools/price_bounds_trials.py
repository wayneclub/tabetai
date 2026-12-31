"""Isolated one-sided and missing-spend experiments on normal discovery slates."""
from collections import Counter, defaultdict
from dataclasses import replace
import json
import sys

from tabetai.application import recommendation
from tabetai.application.recommendation import candidates, enrichment
from tabetai.domain.discovery_rank import diversify
from tabetai.domain.ranking import _assessment_price, _score, _usual_price
if __package__:
    from .market_price import normalize_price
    from .price_trials import component, listing_food_tier
    from .ranking_trials import expand, source
else:
    from market_price import normalize_price
    from price_trials import component, listing_food_tier
    from ranking_trials import expand, source


MODES = ("control", "off", "upper", "lower", "endpoint", "direction", "half",
         "missing1", "missing2", "coverage")
BOUND = ("upper", "lower")


def effect(r, spend, refs, mode, fraction):
    """Deviation in points from the neutral seven. Keep reference prices fixed."""
    if mode == "off" or not refs:
        return 0
    if spend.estimate:
        points = component(r, spend.estimate, refs, "log5") - 7
        return points * fraction if mode == "coverage" else points
    if spend.kind == "missing" and mode in ("missing1", "missing2"):
        return -int(mode[-1])
    if spend.kind not in BOUND or mode not in (*BOUND, "endpoint", "direction", "half"):
        return 0
    if mode in BOUND and mode != spend.kind:
        return 0
    value = component(r, spend.high or spend.low, refs, "log5") - 7
    if mode == "endpoint":
        return value
    certain = max(0, value) if spend.kind == "upper" else min(0, value)
    return certain * (.5 if mode == "half" else 1)


def censor_range(row, price, refs):
    """Hide one endpoint. The complete midpoint is a proxy, not a receipt."""
    original = effect(row, price, refs, "control", 1)
    result = {}
    for kind, observed in (("upper", replace(price, kind="upper", low=None)),
                           ("lower", replace(price, kind="lower", high=None))):
        result[kind] = {mode: round(effect(row, observed, refs, mode, 1) - original, 4)
                        for mode in ("control", "endpoint", "direction", "half")}
    return result


def summary(keys, prices, lookup):
    return dict(types=Counter(prices[k].kind for k in keys),
                providers=Counter(source(lookup[k]) for k in keys))


def trial(run, slate, state, stability=False):
    rows, args = slate.pool, run.args
    if len(rows) < 5 or not all(r.get("reputation") for r in rows):
        return dict(excluded="short_or_unscored")
    meal = slate.plan.meal
    old = slate.ctx.get("prices") or []
    lookup = {r["url"]: r for r in rows}
    if len(lookup) != len(rows):
        return dict(excluded="duplicate_url")
    prices = {k: normalize_price(r, args.market, meal, source(r)) for k, r in lookup.items()}
    refs = [p.estimate for p in prices.values() if p.estimate]
    fraction = len(refs)/len(rows)
    inventory = defaultdict(Counter)
    points, fixed = {}, {}
    for k, r in lookup.items():
        inventory[source(r)][prices[k].kind] += 1
        points[k] = (_score(r, args, ctx=slate.ctx) - candidates._raw_penalty(r, None, None, args)[0]
                     - candidates._avoid_penalty(r, None, None, args))
        fixed[k] = points[k] + 7 - component(r, _usual_price(r, meal), old, "strict")
    food_tier = listing_food_tier(args)
    mixed = any(source(r) != slate.primary_name for r in rows)

    def order(scores):
        if mixed:
            top = diversify(rows, lambda r: r, lambda r: scores[r["url"]], slate.tier, 5)
        else:
            top = sorted(rows, key=lambda r: (
                slate.summary["threshold_relaxed"] and slate.quality_band(r) == "local_alternative",
                food_tier(r), -scores[r["url"]]))
        return [r["url"] for r in top[:5]]

    shipped = order(points)
    report = dict(inventory=inventory, known=len(refs), distinct=len(set(refs)))
    if shipped != list(lookup)[:5]:
        return dict(report, excluded="baseline_mismatch")
    groups, changes, arms = {}, {}, {}
    for mode in (*MODES, "shipped"):
        effects = {k: effect(r, prices[k], refs, mode, fraction) for k, r in lookup.items()}
        scores = points if mode == "shipped" else {k: round(fixed[k]+effects[k], 1) for k in lookup}
        keys = order(scores)
        if mode == "control":
            base, base_scores = keys, scores
        groups[mode] = [lookup[u] for u in keys]
        changes[mode] = effects
        incoming, outgoing = set(keys)-set(base), set(base)-set(keys)
        arms[mode] = dict(**summary(keys, prices, lookup), replaced=len(incoming),
                          entered=summary(incoming, prices, lookup)["types"],
                          left=summary(outgoing, prices, lookup)["types"],
                          leader=keys[0] != base[0], moved=keys != base,
                          scores_changed=sum(scores[k] != base_scores[k] for k in lookup))
    replacements = {}
    if stability == "hybrid":
        if __package__:
            from .price_hybrid import sample
        else:
            from price_hybrid import sample
        state.update(old=old, meal=meal, prices=prices)
        sample(slate, state)
        return report
    if stability == "detail":
        state.update(old=old, meal=meal, prices=prices)
        slate.plan = replace(slate.plan, candidate_count=max(slate.plan.candidate_count, min(10, len(rows))))
        return report
    if stability:
        if stability == "references":
            if __package__:
                from .price_reference import compare as sensitivity
            else:
                from price_reference import compare as sensitivity
        elif stability == "confidence":
            if __package__:
                from .price_confidence import compare as sensitivity
            else:
                from price_confidence import compare as sensitivity
        elif __package__:
            from .price_stability import sensitivity
        else:
            from price_stability import sensitivity
        extra, tops, records = sensitivity(lookup, prices, fixed, refs, order, effect, replacements)
        report[stability if isinstance(stability, str) else "deletions"] = records
        changes.update(extra)
        for mode, keys in tops.items():
            groups[mode] = [lookup[k] for k in keys]
            arms[mode] = dict(**summary(keys, prices, lookup), replaced=len(set(keys)-set(base)),
                              moved=keys != base, leader=keys[0] != base[0])
        for mode, (keys, deltas) in replacements.items():
            groups[mode] = [lookup[k] for k in keys]
            changes[mode] = deltas
    # Mask one observed amount at a time. Exclude it from BOTH reference lists.
    masks = []
    if not stability and len(refs) >= 2:
        for key, p in prices.items():
            if not p.estimate:
                continue
            other = refs.copy()
            other.remove(p.estimate)
            scores = {k: round(fixed[k]+effect(r, prices[k], other, "control", fraction), 1)
                      for k, r in lookup.items()}
            original = order(scores)
            record = dict(provider=source(lookup[key]), before=key in original,
                          benefit=round(fixed[key]-scores[key], 1), results={})
            for penalty in (0, 1, 2):
                after = order({**scores, key: round(fixed[key]-penalty, 1)})
                record["results"][penalty] = [int(key in after)-int(key in original),
                                              int(after[0]==key)-int(original[0]==key)]
            if p.kind == "range":
                record["censored"] = censor_range(lookup[key], p, other)
            masks.append(record)
    report.update(arms=arms, masks=masks)
    state.update(groups=groups, changes=changes, old=old, meal=meal, prices=prices,
                 reveal=(refs, order, base_scores, base, lookup))
    selected = {}
    seen = set()
    for mode in ("shipped", "control", *(extra if stability else ()), *replacements, "off", "half", "direction", "upper", "lower",
                 "missing1", "missing2", "coverage", "endpoint"):
        urls = seen | {r["url"] for r in groups[mode]}
        if len(urls) <= 10:
            selected[mode] = groups[mode]
            seen = urls
    expand(slate, selected)
    return report


def instrument(stability=False):
    from tabetai.cli import main
    discover = recommendation.discover
    shipped = enrichment.order_candidates
    state = {}

    def trace(run):
        slate = discover(run)
        print(json.dumps({"listing_trials": trial(run, slate, state, stability)}), file=sys.stderr)
        return slate

    def final(args, items, row, score, priority, limit, **kwargs):
        items = list(items)
        actual = shipped(args, items, row, score, priority, limit, **kwargs)
        available = {row(x)["url"]: x for x in items if not x[1].get("_enrich_failed")}
        if stability == "hybrid" and "prices" in state:
            if __package__:
                from .price_hybrid import replay
            else:
                from price_hybrid import replay
            result = replay(state, available, args, row, score, priority, shipped)
            print(json.dumps({"detail_trials": result}), file=sys.stderr)
            return actual
        if stability == "detail" and "prices" in state:
            if __package__:
                from .price_detail import replay
            else:
                from price_detail import replay
            result = replay(state, available, args, row, score, priority, shipped, effect)
            print(json.dumps({"detail_trials": result}), file=sys.stderr)
            return actual
        result = {}
        for mode, group in state.get("groups", {}).items():
            if any(r["url"] not in available for r in group):
                continue

            def revised(x):
                if mode == "shipped":
                    return score(x)
                r = row(x)
                p = _assessment_price(r, state["meal"], x[2], x[3])
                if p is None:
                    p = _usual_price(r, state["meal"])
                return round(score(x) + 7 - component(r, p, state["old"], "strict")
                             + state["changes"][mode][r["url"]], 1)

            ranked = diversify([available[r["url"]] for r in group], row, revised, priority, 5)
            ids = [row(x)["url"] for x in ranked]
            if mode == "control":
                base = ids
            elif "control" not in result:
                continue
            ranks = [priority(x)[-1] for x in ranked]
            result[mode] = dict(leader=ids[0]!=base[0], changed=ids!=base, tiers=sorted(map(priority, ranked)),
                                menu=ranks.count(0) if all(type(v) is int for v in ranks) else None,
                                later=Counter(normalize_price({**row(x), **x[1]}, args.market, state["meal"],
                                                              source(row(x))).kind for x in ranked
                                              if state["prices"][row(x)["url"]].kind == "missing"))
        if "control" in result:
            refs, order, scores, base, lookup = state["reveal"]
            observed = Counter()
            if refs and order(scores) == base:
                for key in base:
                    if state["prices"][key].kind != "missing":
                        continue
                    r = lookup[key]
                    new = normalize_price({**r, **available[key][1]}, args.market, state["meal"], source(r))
                    if new.estimate:
                        delta = effect(r, new, refs, "control", 1)
                        moved = order({**scores, key: round(scores[key] + delta, 1)})
                        observed["resolved"] += 1
                        observed["expensive"] += delta < -.05
                        observed["cheap"] += delta > .05
                        observed["lost"] += key not in moved
                        observed["leader_lost"] += base[0] == key and moved[0] != key
            result["control"]["reveal"] = observed
        print(json.dumps({"detail_trials": result}), file=sys.stderr)
        return actual

    recommendation.discover = trace
    enrichment.order_candidates = final
    main()
