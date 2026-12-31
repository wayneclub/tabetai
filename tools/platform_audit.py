"""Paired search-depth sensitivity on anonymized initial candidates."""
from collections import Counter, defaultdict
from pathlib import Path
import json
from statistics import median, quantiles
import sys

if __package__:
    from .integrity_report import evaluate, write_table
else:
    from integrity_report import evaluate, write_table
from tabetai.domain.discovery_rank import order_features, reputation
from tabetai.domain.platforms import PLATFORMS
from tabetai.providers.registry import rating_scales


def keyed(rows):
    counts = Counter(r["match"] for r in rows)
    return {r["match"]: i for i, r in enumerate(rows) if r["match"] and counts[r["match"]] == 1}


def alternate(r):
    """Halve the weight of the relative percentile for calibrated feeds only."""
    if r["standing"] is None or not r["reviews"]:
        return r["quality"]
    # Obtain the original confidence from the actual comparison group.
    absolute = .5 + (max(0, min(1, r["standing"])) - .5) * r["confidence"]
    return (r["quality"] + absolute) / 2


def score(r, mode):
    q = alternate(r) if mode == "scale75" else r["quality"]
    v = r["volume"]
    if mode == "fixed100" and r["reviews"]:
        v = r["reviews"] / (r["reviews"] + 100)
    if mode == "missing25" and r["rating"] and r["reviews"] is None:
        v = .25
    return 41*q + 10*v


def rank(rows, mode):
    step = {"step0": 0, "step3": 3}.get(mode, 6)
    features = [(r["tier"], round(r["points"] + score(r, mode) - score(r, "base"), 1),
                 r["provider"], r["cuisine"], r["chain"], r["tie"]) for r in rows]
    return order_features(list(range(len(rows))), features, 5, platform_step=step)[:5]


def summary(nums):
    if not nums:
        return dict(n=0)
    return dict(n=len(nums), median=round(median(nums), 3),
                p95=round(quantiles(nums, n=20, method="inclusive")[-1] if len(nums)>1 else nums[0], 3),
                over2=sum(x>2 for x in nums), over5=sum(x>5 for x in nums))


def load(path):
    data = json.loads(path.read_text())
    status = evaluate(data, defaultdict(Counter), defaultdict(Counter))
    rows = data.get("candidates") or data.get("single") or []
    for feed in {r["feed"] for r in rows}:
        group = [r for r in rows if r["feed"] == feed]
        counts = sorted(r["reviews"] for r in group if r["reviews"])
        m = min(100, max(20, counts[len(counts)//2])) if counts else 100
        for r in group:
            n = r["reviews"] or 0
            r["confidence"] = n / (n + m)
    return status, rows, data.get("baseline") or list(range(min(5, len(rows))))


def compare(rows, ref, providers):
    for i, r in enumerate(rows):
        p = providers[r["provider"]]
        p.update(pool=1, picked=int(i in ref))
        n = r["reviews"]
        if not n or not r["rating"]:
            continue
        controls = [j for j, x in enumerate(rows) if x["provider"] != r["provider"]
                    and x["tier"] == r["tier"] and x["rating"] and x["reviews"]
                    and .5*n <= x["reviews"] <= 2*n and abs(x["quality"] - r["quality"]) <= .05]
        tight = [j for j in controls if abs(rows[j]["points"] - r["points"]) <= 1]
        if tight:
            p.update(close=len(tight), wins=sum(i in ref and j not in ref for j in tight),
                     losses=sum(i not in ref and j in ref for j in tight))
        if controls:
            p.update(matched=1, actual=int(i in ref), expected=sum(j in ref for j in controls)/len(controls))


def marginal(rows, effects):
    scales = rating_scales()
    for feed in {r["feed"] for r in rows}:
        group = [r for r in rows if r["feed"] == feed]
        if any(r.get("sample", r.get("rated_sample")) != sum(bool(x["rating"]) for x in group) for r in group):
            continue
        items = [dict(provider=feed, rating=r["rating"], reviews=r["reviews"]) for r in group]
        reputation(items, feed, scales)
        originals = [item["reputation"] for item in items]
        for i, row in enumerate(group):
            if not row["rating"]:
                continue
            if any(abs(originals[i][k] - row[k]) > 1e-7 for k in ("quality", "volume")):
                continue
            base = items[i]["reviews"]
            last = None
            for n in (None, 1, 20, 100, 500, 1000, 5000):
                items[i]["reviews"] = n
                reputation(items, feed, scales)
                rep = items[i]["reputation"]
                value = 41*rep["quality"] + 10*rep["volume"]
                if last is not None:
                    for key in ("ALL", row["provider"]):
                        effects[key, n].append(value-last)
                last = value
            items[i]["reviews"] = base


def run(root):
    effects = defaultdict(list)
    providers = defaultdict(Counter)
    markets, trials, pairs = [], [], []
    modes = ("base", "step0", "step3", "scale75", "fixed100", "missing25")
    totals = defaultdict(Counter)
    for path in sorted((root/"1").glob("??.json")):
        other = root/"2"/path.name
        if not other.exists():
            continue
        a, x, ref = load(path)
        b, y, nxt = load(other)
        m = path.stem
        markets.append(dict(market=m, first=a, second=b, n=len(x), expanded=len(y)))
        for i, r in enumerate(x):
            missing = bool(r["rating"]) and r["reviews"] is None
            totals[r["provider"]].update(all_rows=1, rated=int(bool(r["rating"])),
                                         missing=int(missing), missing_top=int(missing and i in ref))
        if a == "mixed":
            compare(x, ref, providers)
            for mode in modes:
                alt = rank(x, mode)
                if mode == "base":
                    assert alt == ref
                for i in alt:
                    providers[x[i]["provider"]][mode] += 1
                trials.append(dict(market=m, mode=mode, changed=int(alt!=ref), first=int(alt[0]!=ref[0]),
                                   entrants=len(set(alt)-set(ref)), sources=len({x[i]["provider"] for i in alt}),
                                   cuisines=len({x[i]["cuisine"] for i in alt if x[i]["cuisine"]}),
                                   loss=round(sum(x[i]["points"] for i in ref)-sum(x[i]["points"] for i in alt),2)))
        if a == "mixed":
            marginal(x, effects)
        if a not in ("mixed", "single_control") or b not in ("mixed", "single_control"):
            continue
        flips = {mode: (set(rank(x, mode)), set(rank(y, mode))) for mode in modes} if a == b == "mixed" else {}
        left, right = keyed(x), keyed(y)
        for key in sorted(left.keys() & right.keys()):
            i, j = left[key], right[key]
            r, s = x[i], y[j]
            if not r["rating"] or r["feed"] != s["feed"] or r["provider"] != s["provider"]:
                continue
            stable = r["rating"] == s["rating"] and r["reviews"] == s["reviews"]
            pairs.append(dict(market=m, provider=r["provider"], unchanged=int(stable),
                              mixed=int(bool(flips)), different_size=int(len(x)!=len(y)), top_flip=int((i in ref)!=(j in nxt)),
                              points=abs(r["points"]-s["points"]),
                              **{"flip_"+mode: int((i in flips[mode][0]) != (j in flips[mode][1]))
                                 if flips else None for mode in modes},
                              **{mode: (abs(score(r,mode)-score(s,mode)) if flips or mode=="base" else None) for mode in ("base","scale75","fixed100")}))
    write_table(root/"markets.csv", markets)
    write_table(root/"trials.csv", trials)
    write_table(root/"platforms.csv", [dict(provider=p, **{k: totals[p][k] for k in ("all_rows","rated","missing","missing_top")}, **{k: round(providers[p][k],3) for k in
                ("pool","picked","matched","actual","expected","close","wins","losses","step0","step3","scale75","fixed100","missing25")}) for p in sorted(PLATFORMS)])
    write_table(root/"marginal.csv", [dict(provider=p, to=n, samples=len(v), median=round(median(v),3),
                negative=sum(t< -1e-8 for t in v), mean=round(sum(v)/len(v),3)) for (p,n),v in sorted(effects.items())])
    write_table(root/"pairs.csv", pairs)
    stability = []
    for p in ["ALL", *sorted(PLATFORMS)]:
        part = [r for r in pairs if r["unchanged"] and (p == "ALL" or r["provider"] == p)]
        mixed = [r for r in part if r["mixed"]]
        stability.append(dict(provider=p, matched=len(part), flips=sum(r["top_flip"] for r in part),
                              mixed_n=len(mixed), **{mode: sum(r["flip_"+mode] for r in mixed) for mode in modes},
                              **{k: summary([r["points"] for r in part]).get(k) for k in ("median","p95","over2","over5")}))
    write_table(root/"stability.csv", stability)
    print(len(markets), Counter(r["first"] for r in markets), len(pairs))
    for mode in ("base","scale75","fixed100","points"):
        for subset in (False,True):
            v = [r for r in pairs if r["unchanged"] and (not subset or r["different_size"]) and (mode=="points" or r["mixed"])]
            print(mode,subset,summary([r[mode] for r in v]),sum(r["top_flip"] for r in v))
    for mode in modes:
        print(mode,[round(sum(r[k] for r in trials if r["mode"]==mode),2)
                    for k in ("changed","first","entrants","sources","cuisines","loss")])


if __name__ == "__main__":
    run(Path(sys.argv[1]))
