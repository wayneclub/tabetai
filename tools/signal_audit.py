"""Offline source-specific diagnostic coverage and shortlist counterfactuals."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

if __package__:
    from .integrity_report import evaluate, replay, single, write_table
else:
    from integrity_report import evaluate, replay, single, write_table
from tabetai.domain.platforms import PLATFORMS
from tabetai.domain.review_distribution import _lower


def checks(s):
    return dict(concentrated=s.get("votes", 0) >= 100,
                limited_history=s.get("known_history", 0) >= 10,
                repeated_text=s.get("long_texts", 0) >= 3,
                burst="week" in s)


def removal(s, flag):
    """Test every possible single deletion for the two aggregate count rules."""
    if flag == "limited_history":
        n, k, minimum = s["known_history"], s["limited_history"], 10
        def test(x):
            return x >= .8 * (n - 1)
    elif flag == "concentrated":
        n, k, minimum = s["votes"], s["top_votes"], 100
        def test(x):
            return _lower(x, n - 1) >= .90
    else:
        return "not_tested"
    if n == minimum:
        return "unmeasurable"
    return "stable" if all(test(k-i) for i in (0, 1) if 0 <= k-i < n) else "fragile"


def measure(rows):
    c = Counter()
    for row in rows:
        s = row.get("stats") or {}
        c.update(candidates=1, records=int(bool(s)))
        for flag, ok in checks(s).items():
            c[flag + "_tested"] += int(ok)
            if ok and flag in s["signals"]:
                c[flag] += 1
                c[flag + "_" + removal(s, flag)] += 1
        c["multi_tested"] += sum(checks(s).values()) >= 2
        c["multi"] += len(set(s.get("signals", []))) >= 2
    fields = ["candidates", "records", "multi_tested", "multi"]
    for flag in checks({}):
        fields += [flag + "_tested", flag]
        if flag in ("concentrated", "limited_history"):
            fields.extend(flag + "_" + x for x in ("stable", "unmeasurable", "fragile"))
    return {k: c[k] for k in fields}


def effects(d):
    status = evaluate(d, defaultdict(Counter), defaultdict(Counter))
    if status not in ("mixed", "single_control"):
        return
    pool = d.get("candidates") or d["single"]
    ref = d.get("baseline") or list(range(min(5, len(pool))))
    rank = replay if status == "mixed" else single
    for flag in (*checks({}), "multi", "any"):
        hits = {i for i, r in enumerate(pool) if
                (len(set(r["signals"])) >= (2 if flag == "multi" else 1)
                 if flag in ("multi", "any") else flag in r["signals"])}
        for mode in ("fixed", "shrink"):
            alt = rank(pool, mode, hits)
            entrants = set(alt) - set(ref)
            yield dict(market=d["market"], status=status, flag=flag, mode=mode,
                       affected=len(hits), changed=int(ref != alt), first=int(ref[0] != alt[0]),
                       entrants=len(entrants), unknown=sum(not pool[i]["observed"] for i in entrants),
                       collateral=len(set(ref) - set(alt) - hits),
                       platform_delta=len({pool[i]["provider"] for i in alt}) -
                                      len({pool[i]["provider"] for i in ref}))


def report(root, out):
    out.mkdir(exist_ok=True, parents=True)
    sources = defaultdict(list)
    markets, impact, pairs = [], [], []
    for path in sorted((root / "metrics").glob("??.json")):
        rows = json.loads(path.read_text())["rows"]
        markets.append(dict(market=path.stem, **measure(rows)))
        for p in sorted({r["p"] for r in rows}):
            part = [r for r in rows if r["p"] == p]
            sources[p].extend(part)
            pairs.append(dict(market=path.stem, provider=p, **measure(part)))
        impact.extend(effects(json.loads((root / "repeat" / path.name).read_text())))
    write_table(out / "markets.csv", markets)
    write_table(out / "pairs.csv", pairs)
    write_table(out / "sources.csv", [dict(provider=p, **measure(sources[p])) for p in sorted(PLATFORMS)])
    write_table(out / "effects.csv", impact)
    print(measure([r for group in sources.values() for r in group]))
    for p, group in sources.items():
        c = measure(group)
        if c["limited_history_tested"] or c["concentrated_tested"]:
            print(p, [c[k] for k in ("limited_history_tested", "limited_history", "concentrated_tested", "concentrated")])
    for flag in ("concentrated", "limited_history", "any", "multi"):
        for mode in ("fixed", "shrink"):
            group = [r for r in impact if r["flag"] == flag and r["mode"] == mode]
            print(flag, mode, len(group), [sum(r[k] for r in group) for k in
                  ("affected", "changed", "first", "entrants", "unknown", "collateral", "platform_delta")])


if __name__ == "__main__":
    report(*map(Path, sys.argv[1:]))
