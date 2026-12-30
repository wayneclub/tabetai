"""Compare reference policies within a single search snapshot."""
from dataclasses import replace

if __package__:
    from .price_confidence import factors, RATIOS
else:
    from price_confidence import factors, RATIOS


def compare(rows, prices, fixed, refs, order, effect, replacements):
    def components(pool, exclude=False):
        raw, integrated = {}, {}
        values = [p.estimate for p in pool.values() if p.estimate]
        for k, p in pool.items():
            peers = values.copy()
            if exclude and p.estimate:
                peers.remove(p.estimate)
            raw[k] = effect(rows[k], p, peers, "direction", 1)
            integrated[k] = raw[k]*factors(peers)["integrated"]
        return raw, integrated

    def ranked(delta):
        scores = {k: round(fixed[k]+v, 1) for k, v in delta.items()}
        return scores, order(scores)

    original = {}
    for name in ("dynamic", "exclude", "fixed"):
        original[name], original[name+"_int"] = components(prices, name == "exclude")
    initial = {m: ranked(v) for m, v in original.items()}
    events, sets = [], {}
    for key, p in prices.items():
        if not p.estimate:
            continue
        for ratio in (*RATIOS, *(1/r for r in RATIOS)):
            amount = p.estimate*ratio
            changed = replace(p, low=amount, high=amount)
            pool = {**prices, key: changed}
            updates = {}
            for m in ("dynamic", "exclude"):
                updates[m], updates[m+"_int"] = components(pool, m == "exclude")
            value = effect(rows[key], changed, refs, "direction", 1)
            updates["fixed"] = {**original["fixed"], key: value}
            updates["fixed_int"] = {**original["fixed_int"], key: value*factors(refs)["integrated"]}
            event = dict(source=rows[key]["reputation"]["source"], ratio=ratio)
            for m, delta in updates.items():
                scores, new = ranked(delta)
                before, old = initial[m]
                peer = {j: abs(scores[j]-before[j]) for j in rows if j != key}
                q = None
                if set(new) != set(old):
                    group = (m, frozenset(new))
                    if group not in sets:
                        sets[group] = f"{m}_set_{len(sets)}"
                        replacements[sets[group]] = (new, delta)
                    q = sets[group]
                event[m] = dict(own=round(scores[key]-before[key], 1),
                                spill=round(sum(peer.values()), 1), peak=round(max(peer.values(), default=0), 1),
                                bounds=sum(v > 0 and prices[j].kind in ("upper", "lower") for j, v in peer.items()),
                                moved=new != old, first=new[0] != old[0], quality=q,
                                slot=int(key in new)-int(key in old))
            events.append(event)
    return original, {m: t for m, (_, t) in initial.items()}, events
