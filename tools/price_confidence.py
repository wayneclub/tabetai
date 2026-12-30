"""Price-only experiments on the same discovery pool. No venue identifiers exported."""
from collections import Counter
from dataclasses import replace
from itertools import combinations

if __package__:
    from .price_stability import weights
    from .price_trials import advantage
else:
    from price_stability import weights
    from price_trials import advantage

RATIOS = (1.2, 1.5, 2.0)


def factors(refs):
    n = len(refs)
    diversity = 1 - sum(c*c for c in Counter(refs).values())/(n*n) if n else 0
    # Replace n/(4+n) with n*diversity/(4+n*diversity) in the centered score.
    return dict(raw=1, smooth=weights(refs)["smooth"],
                integrated=diversity*(4+n)/(4+n*diversity))


def observed(refs):
    """Exact ratio pairs, standardized to rated venues to isolate price response."""
    gaps = Counter()
    sums = Counter()
    values = {x: advantage(x, refs, "log5") for x in set(refs)}
    for a, b in combinations(sorted(refs), 2):
        ratio = round(b/a, 8)
        if ratio in RATIOS:
            gaps[ratio] += 1
            sums[ratio] += 14*(values[a]-values[b])
    return {str(r): [gaps[r], sums[r]] for r in RATIOS}


def compare(rows, prices, fixed, refs, order, effect, replacements):
    def components(pool, changed=None, price=None):
        return {k: effect(rows[k], price if k == changed else p, pool, "direction", 1)
                for k, p in prices.items()}

    def scores(deltas):
        return {k: round(fixed[k]+v, 1) for k, v in deltas.items()}

    original = components(refs)
    changes = {m: {k: x*w for k, x in original.items()} for m, w in factors(refs).items()}
    initial = {m: scores(d) for m, d in changes.items()}
    tops = {m: order(s) for m, s in initial.items()}
    events = []
    groups = {}
    for k, p in prices.items():
        if not p.estimate:
            continue
        other = refs.copy()
        other.remove(p.estimate)
        for ratio in (0, *RATIOS, *(1/r for r in RATIOS)):
            amount = p.estimate*ratio
            pool = other+[amount] if ratio else other
            changed = replace(p, low=amount, high=amount) if ratio else p
            values = components(pool, k, changed)
            event = dict(ratio=ratio, source=rows[k]["reputation"]["source"])
            for mode, w in factors(pool).items():
                delta = {j: x*w for j, x in values.items()}
                if not ratio:
                    delta[k] = changes[mode][k]
                after = scores(delta)
                before = initial[mode]
                diffs = [abs(after[j]-before[j]) for j in rows if j != k]
                new, old = order(after), tops[mode]
                quality = None
                if set(new) != set(old):
                    key = (mode, frozenset(new))
                    if key not in groups:
                        groups[key] = f"{mode}_set_{len(groups)}"
                        replacements[groups[key]] = (new, delta)
                    quality = groups[key]
                event[mode] = dict(own=round(after[k]-before[k], 1),
                                   spill=round(sum(diffs), 1), peak=round(max(diffs, default=0), 1),
                                   moved=new != old, first=new[0] != old[0], quality=quality,
                                   slot=int(k in new)-int(k in old))
            events.append(event)
    report = dict(events=events, observed=observed(refs), factors=factors(refs),
                  share=max(Counter(refs).values(), default=0)/max(1, len(refs)))
    return changes, tops, report
