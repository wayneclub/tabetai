"""Price-only slate and assessment replay. No venue identifiers in output."""
from collections import Counter, defaultdict
import json
import sys

from tabetai.application import recommendation
from tabetai.application.recommendation import candidates, enrichment
from tabetai.domain.discovery_rank import diversify
from tabetai.domain.ranking import _score, _usual_price

if __package__:
    from .market_price import normalize_price
    from .ranking_trials import expand, source
else:
    from market_price import normalize_price
    from ranking_trials import expand, source


MODES = ("strict", "mid", "log2", "log5", "log10")
SHIFTS = (.5, .8, 1.2, 1.5)


def advantage(price, refs, mode):
    if not price or not refs:
        return .5
    if mode == "strict":
        return sum(x >= price for x in refs) / len(refs)
    if mode == "mid":
        return sum((x > price) + .5 * (x == price) for x in refs) / len(refs)
    exponent = int(mode[3:])
    return (2 + sum(1 / (1 + (price/x)**exponent) for x in refs)) / (4 + len(refs))


def component(r, price, refs, mode):
    value = advantage(price, refs, mode)
    if not r["reputation"]["rating"]:
        value = min(value, .5 + (value - .5) / 2)
    return 14 * value


def experiment(run, slate, state):
    args, rows, meal = run.args, slate.pool, slate.plan.meal
    if len(rows) < 5 or not all(r.get("reputation") for r in rows):
        return dict(excluded="short_or_unscored")
    inventory = defaultdict(Counter)
    amounts = {}
    points = {}
    old = slate.ctx.get("prices") or []
    for r in rows:
        key = r["url"]
        spend = normalize_price(r, args.market, meal, source(r))
        inventory[source(r)][spend.kind] += 1
        amounts[key] = spend.estimate
        points[key] = (_score(r, args, ctx=slate.ctx) - candidates._raw_penalty(r, None, None, args)[0]
                       - candidates._avoid_penalty(r, None, None, args))
    refs = [x for x in amounts.values() if x]
    out = dict(inventory=inventory, amounts=len(refs), unique=len(set(refs)), old=len(old))
    direct = candidates.listing_matcher(args.genre, args.market)
    multi = any(source(r) != slate.primary_name for r in rows)
    def order(scores):
        if multi:
            return diversify(rows, lambda r: r, lambda r: scores[r["url"]], slate.tier, 5)
        return sorted(rows, key=lambda r: (
            slate.summary["threshold_relaxed"] and slate.quality_band(r) == "local_alternative",
            bool(direct and not direct(r)), -scores[r["url"]]))

    def keys(group):
        return [r["url"] for r in group[:5]]
    if keys(order(points)) != keys(rows):
        return dict(out, excluded="baseline_mismatch")
    groups = {"base": rows[:5]}
    state.update(groups=groups, amounts=amounts, refs=refs, old=old, meal=meal)
    fixed = {r["url"]: points[r["url"]] - component(r, _usual_price(r, meal), old, "strict") for r in rows}
    arms = {}
    state["changes"] = defaultdict(list)
    for mode in MODES:
        def score(r, factor=1):
            key = r["url"]
            p = amounts[key]
            return round(fixed[key] + component(r, p * factor if p else None, refs, mode), 1)
        scores = {r["url"]: score(r) for r in rows}
        group = order(scores)
        groups[mode] = group[:5]
        base = keys(group)
        shifts = {}
        for factor in SHIFTS:
            cases = []
            for r in rows:
                key = r["url"]
                if not amounts[key] or len(refs) < 2:
                    continue
                revised = score(r, factor)
                moved = keys(order({**scores, key: revised})) if revised != scores[key] else base
                if set(base) != set(moved):
                    state["changes"][mode].append((factor, moved))
                cases.append([round(revised - scores[key], 2), int(base != moved),
                              int(set(base) != set(moved)), int(base[0] != moved[0])])
            shifts[factor] = cases
        arms[mode] = dict(replaced=len(set(base) - set(keys(rows))), shifts=shifts)
    out["arms"] = arms
    selected = {"base": groups["base"]}
    seen = set(keys(rows))
    for mode in ("log5", "mid", "strict", "log2", "log10"):
        combined = seen | set(keys(groups[mode]))
        if len(combined) <= 10:
            selected[mode] = groups[mode]
            seen = combined
    # Spend spare slots on displaced alternatives, keeping the same ten-read ceiling.
    common = Counter(u for cases in state["changes"].values() for _, ids in cases for u in ids if u not in seen)
    lookup = {r["url"]: r for r in rows}
    selected["spares"] = [lookup[u] for u, _ in common.most_common(10 - len(seen))]
    expand(slate, selected)
    return out


def instrument():
    from tabetai.cli import main
    discover = recommendation.discover
    shipped = enrichment.order_candidates
    state = {}

    def trace(run):
        slate = discover(run)
        report = experiment(run, slate, state)
        print(json.dumps({"listing_trials": report}), file=sys.stderr)
        return slate

    def final(args, items, row, score, priority, limit, **kwargs):
        items = list(items)
        actual = shipped(args, items, row, score, priority, limit, **kwargs)
        available = {row(x)["url"]: x for x in items if not x[1].get("_enrich_failed")}
        output = {}
        for mode, group in state.get("groups", {}).items():
            if any(r["url"] not in available for r in group):
                continue

            def revised(x):
                if mode == "base":
                    return score(x)
                r = row(x)
                p = x[3]
                if x[2] and x[2].get("source") == "menu_fallback":
                    p = enrichment._meal_budget_low(r, state["meal"]) or p
                if p is None:
                    p = _usual_price(r, state["meal"])
                return round(score(x) - component(r, p, state["old"], "strict")
                             + component(r, state["amounts"][r["url"]], state["refs"], mode), 1)

            ordered = diversify([available[r["url"]] for r in group], row, revised, priority, 5)
            ids = [row(x)["url"] for x in ordered]
            if mode == "base":
                original = ids
            elif "base" not in output:
                continue
            tiers = list(map(priority, ordered))
            food = [t[-1] for t in tiers]
            output[mode] = dict(leader=ids[0] != original[0], changed=ids != original, tiers=sorted(tiers),
                                menu=food.count(0) if all(type(v) is int for v in food) else None,
                                coverage=sum(bool(state["amounts"][u]) for u in ids),
                                sources=len({source(row(x)) for x in ordered}))
            if mode != "base":
                shifts = {f: Counter() for f in SHIFTS}
                for f, changed in state["changes"][mode]:
                    counts = shifts[f]
                    counts["sets"] += 1
                    if not all(u in available for u in changed):
                        continue
                    counts["assessed"] += 1
                    new_tiers = sorted(priority(available[u]) for u in changed)
                    counts["better"] += new_tiers < sorted(tiers)
                    counts["worse"] += new_tiers > sorted(tiers)
                    if output[mode]["menu"] is not None:
                        counts["active"] += 1
                        counts["menu"] += sum(t[-1] == 0 for t in new_tiers) - output[mode]["menu"]
                output[mode]["shifts"] = shifts
        print(json.dumps({"detail_trials": output}), file=sys.stderr)
        return actual

    recommendation.discover = trace
    enrichment.order_candidates = final
    main()
