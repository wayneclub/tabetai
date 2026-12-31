"""Counterfactual catalog penalties for pre-detail snapshots only."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import sys

if __package__:
    from .integrity_report import evaluate, write_table
    from .platform_audit import keyed
else:
    from integrity_report import evaluate, write_table
    from platform_audit import keyed
from tabetai.domain.discovery_rank import BRANCH_STEP, order_features
from tabetai.domain.platforms import PLATFORMS

MODES = (0, 2, 3, 4, 6, "adaptive")


def rank(rows, step):
    remaining = list(range(len(rows)))
    if step != "adaptive":
        keys = [(r["tier"], r["points"], r["provider"], r["cuisine"], r["chain"], r["tie"]) for r in rows]
        return order_features(remaining, keys, 5, platform_step=step)[:5]
    sources, cuisines, chains = Counter(), Counter(), Counter()
    result = []
    while remaining and len(result) < 5:
        tier = min(rows[i]["tier"] for i in remaining)
        group = [i for i in remaining if rows[i]["tier"] == tier]
        def merit(i):
            r = rows[i]
            return round(r["points"] - min(8, 4*cuisines[r["cuisine"]])
                         - BRANCH_STEP * bool(chains[r["chain"]]), 6)
        def usage(i):
            return min(3, sources[rows[i]["provider"]])
        leader = min(group, key=lambda i: (-merit(i), rows[i]["tie"]))
        gaps = [merit(leader)-merit(i) for i in group if usage(i) < usage(leader)]
        cost = max(0, 6-min(gaps)) if gaps else 0
        choice = min(group, key=lambda i: (round(cost*usage(i)-merit(i), 6), rows[i]["tie"]))
        result.append(choice)
        remaining.remove(choice)
        r = rows[choice]
        sources[r["provider"]] += 1
        for count, field in ((cuisines,"cuisine"), (chains,"chain")):
            if r[field]:
                count[r[field]] += 1
    return result


def outcomes(rows, baseline, chosen):
    top = [rows[i] for i in chosen]
    def count(field):
        return sum(r.get(field) is True for r in top)
    return dict(slots=len(chosen), changed=int(baseline != chosen), first=int(baseline[:1]!=chosen[:1]),
                entrants=len(set(chosen)-set(baseline)), sources=len({r["provider"] for r in top}),
                cuisines=len({r["cuisine"] for r in top if r["cuisine"]}),
                repeats=len([r for r in top if r["chain"]])-len({r["chain"] for r in top if r["chain"]}),
                points=round(sum(r["points"] for r in top), 3), ok=count("ok"), listed=count("listed"),
                content=count("content"), food=count("food"), booking=count("booking"), seat=count("slot"))


def stability(rows, other, a, b):
    left, right = keyed(rows), keyed(other)
    pairs = [(left[k],right[k]) for k in left.keys() & right.keys()
             if rows[left[k]]["rating"] and all(rows[left[k]][f] == other[right[k]][f]
                                               for f in ("rating","reviews","feed","provider"))]
    return dict(matched=len(pairs), flips=sum((i in a)!=(j in b) for i,j in pairs),
                moves=sum(i in a and j in b and a.index(i)!=b.index(j) for i,j in pairs))


def status(data):
    return evaluate(data, defaultdict(Counter), defaultdict(Counter))


def matched(rows, selected):
    """Within-tier cross-provider contests. Repeated candidates are dependent."""
    counts = defaultdict(Counter)
    for i, a in enumerate(rows):
        if not (a["rating"] and a["reviews"]):
            continue
        for j, b in enumerate(rows[:i]):
            if a["provider"] == b["provider"] or a["tier"] != b["tier"]:
                continue
            if not (b["rating"] and b["reviews"] and .5*a["reviews"] <= b["reviews"] <= 2*a["reviews"]):
                continue
            if abs(a["quality"]-b["quality"]) > .05 or abs(a["points"]-b["points"]) > 1:
                continue
            for left, right in ((i,j),(j,i)):
                counts[rows[left]["provider"]].update(
                    pairs=1, wins=int(left in selected and right not in selected),
                    losses=int(left not in selected and right in selected))
    return counts


def report(root):
    cases, inventory, comparisons = [], [], []
    exposures = defaultdict(Counter)
    columns = ("matched","flips","moves")
    for batch, folder in (("generic", root.parent/"fair"/"1"), ("repeat", root.parent/"reuse"/"repeat"),
                          ("prior", root.parent/"reuse"/"final"), ("pizza",root/"pizza"), ("dated",root/"dated"), ("dinner",root/"dinner")):
        for path in sorted(folder.glob("??.json")):
            data = json.loads(path.read_text())
            state = "detail" if batch in {"dated","dinner"} else status(data)
            rows = data.get("candidates") or data.get("single") or []
            inventory.append(dict(batch=batch, market=path.stem, status=state, candidates=len(rows),
                                  catalogs=len({r["provider"] for r in rows})))
            if state not in {"mixed", "detail"} or not rows:
                continue
            base = data["baseline"]
            if rank(rows,6) != base:
                raise ValueError(path)
            other = None
            if batch == "generic":
                d = json.loads((folder.parent/"2"/path.name).read_text())
                if status(d) == "mixed":
                    other = d["candidates"]
            for mode in MODES:
                selected = rank(rows, mode)
                if batch == "pizza" and any("ok" not in rows[i] for i in selected):
                    raise ValueError(path)
                metrics = outcomes(rows,base,selected)
                if batch in {"generic", "repeat", "prior"}:
                    for provider, counts in matched(rows, selected).items():
                        comparisons.append(dict(batch=batch, market=path.stem, mode=mode,
                                                provider=provider, **counts))
                stats = stability(rows,other,selected,rank(other,mode)) if other else dict.fromkeys(columns,0)
                cases.append(dict(batch=batch,market=path.stem,mode=mode,**metrics,**stats))
                for i,r in enumerate(rows):
                    exposures[batch,mode,r["provider"]].update(candidates=1, selected=int(i in selected))
    write_table(root/"comparisons.csv",comparisons)
    write_table(root/"cases.csv",cases)
    write_table(root/"inventory.csv",inventory)
    totals, platforms = [], []
    for batch in sorted({r["batch"] for r in cases}):
        for mode in MODES:
            group = [r for r in cases if r["batch"]==batch and r["mode"]==mode]
            totals.append(dict(batch=batch,mode=mode,cases=len(group),
                               **{k:round(sum(r[k] for r in group),3) for k in list(group[0])[3:]}))
            for provider in sorted(PLATFORMS):
                counts = exposures[batch,mode,provider]
                platforms.append(dict(batch=batch,mode=mode,provider=provider,
                                      candidates=counts["candidates"],selected=counts["selected"]))
    write_table(root/"totals.csv",totals)
    write_table(root/"platforms.csv",platforms)


if __name__ == "__main__":
    report(Path(sys.argv[1]))
