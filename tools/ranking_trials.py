"""Read-only experiments run inside a market_pilot subprocess. Never persist venue identifiers."""
import json
import sys
from collections import Counter

from tabetai.application import recommendation
from tabetai.application.recommendation import candidates, enrichment
from tabetai.domain.discovery_rank import diversify, reputation
from tabetai.domain.ranking import _genre_tokens, _score, _score_ctx

FLOORS = (100, 50, 20, 0)
STEPS = (6, 3, 1, 0)


def count(row):
    return (row.get("reviews") if row.get("reviews") is not None else row.get("source_reviews")) or 0


def listing_food_tier(args):
    """Use the same single-catalog food tiers as discovery."""
    keyword = getattr(args, "keyword", None)
    direct = candidates.ranking_matcher(keyword, args.genre, args.market)

    def tier(r):
        if not direct or direct(r):
            return 0
        return 1 if candidates.likely_shop(keyword, args.market, r) else 2

    return tier


def source(row):
    return row["reputation"]["source"]


def metrics(order, baseline, row, score):
    top = order[:5]
    ids = [row(x)["url"] for x in top]
    ref = [row(x)["url"] for x in baseline[:5]]
    labels = [(_genre_tokens(row(x)) or [""])[0] for x in top]
    return dict(size=len(order), n=len(top), overlap=len(set(ids) & set(ref)),
                moved=sum(a != b for a, b in zip(ids, ref)), same_first=ids[:1] == ref[:1],
                points=round(sum(score(x) for x in top) / len(top), 4) if top else None,
                sources=dict(Counter(source(row(x)) for x in top)),
                cuisines=len(set(labels) - {""}), unknown=labels.count(""),
                under20=sum(count(row(x)) < 20 for x in top),
                under100=sum(count(row(x)) < 100 for x in top))


def platform_trials(items, row, score, priority, limit, baseline):
    results = {}
    for step in STEPS:
        order = diversify(items, row, score, priority, limit, platform_step=step)
        results[step] = metrics(order, baseline, row, score)
    return results


def listing_trials(run, slate, shortlists=None):
    """Vary only the primary count floor at the shipped rating cutoff, after upstream retrieval."""
    args, primary = run.args, slate.primary_name
    actual = list(slate.pool)
    rating = slate.summary["rating_threshold_used"]
    floor = slate.summary["reviews_threshold_used"]
    if not actual or not all(r.get("reputation") for r in actual):
        return {"excluded": "no_reputation"}
    extra = [r for r in actual if source(r) != primary]
    admitted = {r["url"] for r in actual}
    raw = list(slate.pool_all)
    def points(r, ctx=slate.ctx):
        return (_score(r, args, ctx=ctx) - candidates._raw_penalty(r, None, None, args)[0]
                - candidates._avoid_penalty(r, None, None, args))
    def identity(r):
        return r
    food_tier = listing_food_tier(args)

    def order(pool, score):
        if extra:
            return diversify(pool, identity, score, slate.tier, 5)
        return sorted(pool, key=lambda r: (
            slate.summary["threshold_relaxed"] and slate.quality_band(r) == "local_alternative",
            food_tier(r), -score(r)))
    checks = {}
    for name in {primary, *(source(r) for r in extra)}:
        rows = raw if name == primary else [r for r in extra if source(r) == name]
        checks[name] = {n: sum(count(r) >= n for r in rows) for n in FLOORS}
    result = dict(counts=checks, primary=primary, rating=rating, floor=floor)
    if [x["url"] for x in order(actual, points)[:5]] != [x["url"] for x in actual[:5]]:
        return dict(result, excluded="baseline_mismatch")
    result["platform"] = platform_trials(actual, identity, points, slate.tier, 5, actual) if extra else {}
    if shortlists is not None:
        shortlists["baseline"] = actual[:5]
        if extra:
            shortlists["step3"] = diversify(actual, identity, points, slate.tier, 5, platform_step=3)[:5]
    result["reviews"] = {}
    result["secondary"] = {}
    for cap in FLOORS:
        if extra:
            # Stress test a new count gate on additional catalogs. Leave primary eligibility unchanged.
            filtered = [r for r in actual if source(r) == primary or count(r) >= cap]
            result["secondary"][cap] = metrics(order(filtered, points), actual, identity, points)
        added = [r for r in raw if r["url"] not in admitted and (r.get("rating") or 0) >= rating
                 and min(floor, cap) <= count(r) < floor]
        pool = [dict(r) for r in actual + added]
        ctx = dict(slate.ctx)
        if extra and added:
            reputation(pool, primary, run.others.scales)
            prices = _score_ctx(pool, slate.plan.meal)
            ctx.update(prices=prices["prices"], price_median=prices["price_median"])
        def score(r):
            return points(r, ctx)
        ranked = order(pool, score)
        if shortlists is not None and cap == 50 and args.market == "TH":
            shortlists["floor50"] = ranked[:5]
        result["reviews"][cap] = dict(metrics(ranked, actual, identity, score), added=len(added),
                                     new_top=sum(r["url"] not in admitted for r in ranked[:5]))
    return result


def expand(slate, shortlists):
    """Read each replacement once without losing the original backup list."""
    from dataclasses import replace
    union = {}
    for group in [*shortlists.values(), slate.pool]:
        for item in group:
            union.setdefault(item["url"], item)
    n = len({r["url"] for group in shortlists.values() for r in group})
    slate.pool = list(union.values())
    slate.plan = replace(slate.plan, candidate_count=max(n, slate.plan.candidate_count))


def assess(shortlists, items, row, score, priority, *, floor_score=None):
    """Same detail evidence on both sides. Never impute missing or rejected pages."""
    by_url = {row(x)["url"]: x for x in items}
    groups = {k: [r["url"] for r in group] for k, group in shortlists.items()}
    result = {}
    for name in ["baseline", *(k for k in groups if k != "baseline")]:
        urls = groups[name]
        present = [by_url[u] for u in urls if u in by_url]
        good = [x for x in present if not x[1].get("_enrich_failed")]
        points = floor_score if name == "floor50" and floor_score else score
        ordered = diversify(good, row, points, priority, 5, platform_step=3 if name == "step3" else 6)
        if name == "baseline":
            baseline = ordered
        m = metrics(ordered, baseline, row, points)
        entered = set(urls) - set(groups["baseline"])
        out = set(groups["baseline"]) - set(urls)

        def evidence(keys):
            return [by_url[u] for u in keys if u in by_url and not by_url[u][1].get("_enrich_failed")]

        new, lost = evidence(entered), evidence(out)
        incoming = sorted(map(priority, new))
        outgoing = sorted(map(priority, lost))
        m.update(tiers_in=incoming, tiers_out=outgoing, first_is_new=bool(ordered and row(ordered[0])["url"] in entered),
                 missing=len(urls)-len(present), failed=len(present)-len(good), entrants=len(entered),
                 readable=len(new), readable_out=len(lost), price_known=sum(bool(x[3]) for x in good),
                 tiers_equal=incoming == outgoing,
                 entrant_delta=round(sum(map(points, new))-sum(map(score, lost)), 3)
                 if len(new) == len(lost) == len(entered) else None)
        result[name] = m
    return result


def adjusted_points(slate, alternate, args):
    """Apply the wider pool's reputation on shared cards, holding detail evidence and prices fixed."""
    refs = {r["url"]: r.get("reputation") for r in alternate}

    def points(item):
        row, info, course, price, original = item[:5]
        ref = refs.get(row["url"])
        if not ref or ref == row.get("reputation"):
            return original
        if course and course.get("source") == "menu_fallback":
            price = enrichment._meal_budget_low(row, slate.plan.meal) or price
        revised = dict(row, reputation=ref)
        delta = (_score(revised, args, price, slate.ctx, info)
                 - _score(row, args, price, slate.ctx, info))
        return round(original + delta, 1)
    return points


def instrument(details=False):
    from tabetai.cli import main
    shortlists = {} if details else None
    discover = recommendation.discover
    shipped = enrichment.order_candidates

    floor_score = None

    def trace(run):
        nonlocal floor_score
        if shortlists is not None:
            shortlists.clear()
            floor_score = None
        slate = discover(run)
        listing = listing_trials(run, slate, shortlists)
        if shortlists:
            if "floor50" in shortlists:
                floor_score = adjusted_points(slate, shortlists["floor50"], run.args)
            expand(slate, shortlists)
        print(json.dumps({"listing_trials": listing}), file=sys.stderr)
        return slate

    def final(args, items, row, score, priority, limit, **kwargs):
        items = list(items)
        selected = shipped(args, items, row, score, priority, limit, **kwargs)
        if shortlists:
            result = assess(shortlists, items, row, score, priority, floor_score=floor_score)
            print(json.dumps({"detail_trials": result}), file=sys.stderr)
        trial = platform_trials(items, row, score, priority, limit, selected)
        print(json.dumps({"final_trials": trial}), file=sys.stderr)
        return selected

    recommendation.discover = trace
    enrichment.order_candidates = final
    main()
