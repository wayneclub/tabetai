"""Single-factor trials in an isolated market pilot child. No persistent venue data."""
import json
import math
import sys
from collections import Counter, defaultdict

from tabetai.domain.ranking import _query_meal, _usual_price, _score
from tabetai.domain.discovery_rank import diversify, reputation
from tabetai.application import recommendation
from tabetai.application.recommendation import candidates, enrichment
if __package__:
    from .ranking_trials import count, source, expand, adjusted_points
else:
    from ranking_trials import count, source, expand, adjusted_points


def raw_count(r):
    return r.get("reviews") if r.get("reviews") is not None else r.get("source_reviews")


def value_delta(r, p, prices, mode):
    if not p or not prices:
        return 0
    old = sum(x < p for x in prices) / len(prices)
    if mode == "mid":
        pct = old + prices.count(p) / (2 * len(prices))
    else:
        # Logistic pairwise comparison on a relative scale, with four neutral observations.
        pct = (2 + sum(1 / (1 + (x / p)**5) for x in prices)) / (4 + len(prices))
    def value(rank):
        v = 1 - rank
        return v if r["reputation"]["rating"] else min(v, .5 + (v - .5)/2)
    return 14 * (value(pct) - value(old))


def volume(r, mode):
    n = raw_count(r)
    if n is None:
        return .25 if mode == "unknown25" else .5
    if n == 0:
        return 0
    return r["reputation"]["volume"]


def audit_pool(rows, args):
    result = defaultdict(Counter)
    for r in rows:
        c = result[source(r)]
        n = raw_count(r)
        c["rows"] += 1
        c["missing" if n is None else "zero" if not n else "low" if n < 100 else "high"] += 1
        c["price"] += bool(_usual_price(r, _query_meal(args)))
        c["price_label"] += bool(r.get("price_range") or r.get("price_range_id"))
        c["unrated"] += not r["reputation"]["rating"]
    return result


def trials(run, slate, references=None):
    args, primary = run.args, slate.primary_name
    rows = slate.pool
    if len(rows) < 5 or not all(r.get("reputation") for r in rows):
        return dict(excluded="short_or_unscored"), {}
    prices = slate.ctx.get("prices") or []
    floor = slate.summary["reviews_threshold_used"]
    multi = any(source(r) != primary for r in rows)
    direct = candidates.listing_matcher(args.genre, args.market)
    out = dict(primary=primary, floor=floor, inventory=audit_pool(rows, args),
               prices=len(prices), distinct_prices=len(set(prices)), multi=multi, arms={})

    if prices:
        out["sensitivity"] = {}
        for mode in ("base", "mid", "smooth"):
            shifts = []
            for r in rows:
                p = _usual_price(r, _query_meal(args))
                if p:
                    def component(x):
                        pct = sum(a < x for a in prices) / len(prices)
                        v = 1 - pct
                        if not r["reputation"]["rating"]:
                            v = min(v, .5 + (v - .5)/2)
                        return 14 * v + (value_delta(r, x, prices, mode) if mode != "base" else 0)
                    shifts.append(round(component(p) - component(p+1), 4))
            out["sensitivity"][mode] = shifts

    def order(pool, mode):
        def score(r):
            s = (_score(r, args, ctx=slate.ctx) - candidates._raw_penalty(r, None, None, args)[0]
                 - candidates._avoid_penalty(r, None, None, args))
            if mode in ("mid", "smooth"):
                s += value_delta(r, _usual_price(r, _query_meal(args)), prices, mode)
            return round(s, 1)
        if multi:
            return diversify(pool, lambda r: r, score, slate.tier, 5)[:5]
        return sorted(pool, key=lambda r: (
            slate.summary["threshold_relaxed"] and slate.quality_band(r) == "local_alternative",
            bool(direct and not direct(r)), -score(r)))[:5]

    def ids(group):
        return [r["url"] for r in group]
    if ids(order(rows, "base")) != ids(rows[:5]):
        out["excluded"] = "baseline_mismatch"
        return out, {}
    if references is not None:
        references["base"] = [dict(r) for r in rows]
    groups = {"base": rows[:5]}
    for mode in ("zero", "unknown25", "mid", "smooth", "same", "known20", "all20", "all50"):
        pool = rows
        if mode in ("zero", "unknown25"):
            pool = [dict(r, reputation=dict(r["reputation"], volume=volume(r, mode))) for r in rows]
        elif mode in ("same", "known20", "all20", "all50"):
            threshold = floor if mode == "same" else min(floor, 50 if mode == "all50" else 20)
            added = []
            if mode in ("all20", "all50", "known20") and threshold < floor:
                seen = set(ids(rows))
                added = [dict(r) for r in slate.pool_all if r["url"] not in seen
                         and (r.get("rating") or 0) >= slate.summary["rating_threshold_used"]
                         and threshold <= count(r) < floor]
            # Freeze the price reference. Recompute reputation across admitted rows for both sides.
            pool = [dict(r) for r in rows if count(r) >= threshold or
                    (mode == "known20" and raw_count(r) is None)] + added
            if added or len(pool) != len(rows):
                reputation(pool, primary, run.others.scales)
        if references is not None:
            references[mode] = [dict(r) for r in pool]
        groups[mode] = order(pool, mode)
    for name, group in groups.items():
        out["arms"][name] = dict(n=len(group), replaced=len(set(ids(group))-set(ids(rows[:5]))),
                                 changed=ids(group) != ids(rows[:5]), inventory=audit_pool(group, args))
    return out, groups


def instrument():
    from tabetai.cli import main
    discover = recommendation.discover
    shipped = enrichment.order_candidates
    state = {}

    def trace(run):
        slate = discover(run)
        references = {}
        report, groups = trials(run, slate, references)
        report["refresh"] = True
        state.update(references=references, scales=run.others.scales)
        state.update(slate=slate, groups=groups)
        print(json.dumps({"listing_trials": report}), file=sys.stderr)
        if groups:
            # Bound the live work, but preserve every arm's listing metrics.
            picked = {"base": groups["base"]}
            seen = {r["url"] for r in groups["base"]}
            for name, group in groups.items():
                urls = {r["url"] for r in group}
                if len(group) == 5 and len(seen | urls) <= 10:
                    picked[name] = group
                    seen |= urls
            expand(slate, picked)
        return slate

    def final(args, items, row, score, priority, limit, **kwargs):
        items = list(items)
        original = shipped(args, items, row, score, priority, limit, **kwargs)
        slate = state["slate"]
        by_url = {row(x)["url"]: x for x in items if not x[1].get("_enrich_failed")}
        result = {}
        for name, group in state["groups"].items():
            if len(group) != 5 or any(r["url"] not in by_url for r in group):
                continue
            # An unrated row may gain reviews on its page. Refresh every arm, including
            # the control, so copies never silently discard newly acquired evidence.
            pool = state["references"][name]
            learned = False
            for r in pool:
                if r["url"] in by_url and r.get("unrated") and not r.get("source_rating"):
                    info = by_url[r["url"]][1]
                    if info.get("rating") and info.get("reviews"):
                        r.update(source_rating=info["rating"], source_reviews=info["reviews"])
                        learned = True
            if learned:
                reputation(pool, slate.primary_name, state["scales"])
                if name in ("zero", "unknown25"):
                    for r in pool:
                        r["reputation"]["volume"] = volume(r, name)
            points = adjusted_points(slate, pool, args)

            def revised(x):
                s = points(x)
                if name in ("mid", "smooth"):
                    p = x[3]
                    if x[2] and x[2].get("source") == "menu_fallback":
                        p = enrichment._meal_budget_low(row(x), slate.plan.meal) or p
                    p = p if p is not None else _usual_price(row(x), _query_meal(args))
                    s += value_delta(row(x), p, slate.ctx.get("prices") or [], name)
                return round(s, 1)

            ranked = diversify([by_url[r["url"]] for r in group], row, revised, priority, 5)
            ids = [row(x)["url"] for x in ranked]
            if name == "base":
                baseline = ids
            elif "base" not in result:
                continue
            ranks = [priority(x)[-1] for x in ranked]
            result[name] = dict(leader=ids[0] != baseline[0], changed=ids != baseline,
                                menu=ranks.count(0) if all(type(v) is int for v in ranks) else None,
                                priced=sum(bool(x[3]) for x in ranked),
                                sources=len({source(row(x)) for x in ranked}),
                                tiers=sorted(map(priority, ranked)))
        print(json.dumps({"detail_trials": result}), file=sys.stderr)
        return original

    recommendation.discover = trace
    enrichment.order_candidates = final
    main()
