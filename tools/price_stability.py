"""Reference-only deletion sensitivity. Keep the donor in place with a frozen score."""
from collections import Counter

MODES = ("hard", "smooth", "concentration", "simpson", "raw", "off")


def weights(refs):
    n = len(refs)
    counts = Counter(refs)
    effective = n*n / sum(x*x for x in counts.values()) if n else 1
    concentration = min(1, effective - 1)
    return dict(hard=int(n >= 5 and len(counts) >= 2),
                smooth=concentration * min(1, n/10),
                concentration=concentration, simpson=min(1, 2*(1-1/effective)),
                raw=1, off=0)


def sensitivity(rows, prices, fixed, refs, order, effect, replacements=None):
    def deviations(values):
        return {k: effect(rows[k], p, values, "direction", 1) for k, p in prices.items()}

    def scores(deltas, factor):
        return {k: round(fixed[k]+factor*v, 1) for k, v in deltas.items()}

    original = deviations(refs)
    scales = weights(refs)
    changes = {m: {k: v*scales[m] for k, v in original.items()} for m in MODES}
    initial = {m: scores(original, scales[m]) for m in MODES}
    tops = {m: order(s) for m, s in initial.items()}
    records = []
    for key, price in prices.items():
        if not price.estimate:
            continue
        remaining = refs.copy()
        remaining.remove(price.estimate)
        updated = deviations(remaining)
        record = {"source": rows[key]["reputation"]["source"]}
        for mode, scale in weights(remaining).items():
            before = initial[mode]
            after = scores(updated, scale)
            after[key] = before[key]
            diffs = [round(abs(after[k]-before[k]), 1) for k in rows if k != key]
            old = tops[mode]
            new = order(after)
            if replacements is not None and set(new) != set(old) and mode in ("hard", "smooth"):
                # Retain keys in memory only for paired detail checks.
                replacements[f"{mode}_drop_{len(records)}"] = (new, {
                    k: changes[mode][k] if k == key else scale*v for k, v in updated.items()
                })
            record[mode] = dict(total=round(sum(diffs), 1), peak=max(diffs, default=0),
                                large=sum(d >= 1 for d in diffs), moved=new != old,
                                slots=len(set(new)-set(old)), leader=new[0] != old[0],
                                peers=[k for k in old if k != key] != [k for k in new if k != key])
        records.append(record)
    return changes, tops, records
