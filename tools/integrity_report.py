"""Paired counterfactuals on anonymous pre-detail snapshots. No production mutations."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from integrity_trials import replay


def single(rows, mode, affected):
    """Unfiltered single-list controls only. Skip any unrepresented preference or branch rules."""
    def points(i):
        r = rows[i]
        if i not in affected:
            return r["points"]
        if mode == "fixed":
            return r["points"] - 2
        return r["shrunk"] if mode == "shrink" else r["points"]

    order = sorted(range(len(rows)), key=lambda i: (-points(i), rows[i].get("input_order", i)))
    seen, first, later = set(), [], []
    for i in order:
        chain = rows[i]["chain"]
        (later if chain and chain in seen else first).append(i)
        seen.add(chain)
    # Default search, no explicit floor: watch_seats puts local alternatives last.
    def alternative(i):
        return (rows[i]["rating"] or 0) < 3.4 or (rows[i]["reviews"] or 0) < 80
    return sorted(first + later, key=alternative)[:5]


def evaluate(data, totals, platforms):
    rows = data.get("candidates") or data.get("single") or []
    if not rows:
        return "empty"
    mixed = bool(data.get("candidates"))
    rank = replay if mixed else single
    if not mixed:
        positions = {r["local"]: i for i, r in enumerate(data["retrieved"])}
        for i, (r, key) in enumerate(zip(rows, data.get("single_order", []))):
            r["input_order"] = positions.get(key, i)
    ref = data["baseline"] if mixed else list(range(min(5, len(rows))))
    if rank(rows, "baseline", ()) != ref:
        return "baseline_mismatch"
    if mixed and "pool_order" in data and [rows[i]["local"] for i in ref] != data["pool_order"]:
        return "pool_changed"
    if not mixed and len({tuple(r["tier"]) for r in rows}) != 1:
        return "single_multiple_tiers"

    def groups(ids, key):
        return {rows[i][key] for i in ids if rows[i][key]}

    observed = {i for i, r in enumerate(rows) if len(set(r["signals"])) >= 2}
    rated = [i for i in ref if rows[i]["rating"]]
    scenarios = [("observed", observed)]
    # A score decrease outside the current top five cannot change any earlier greedy pick.
    scenarios.extend(("one", {i}) for i in rated)
    if len(rated) >= 2:
        scenarios.append(("two", set(rated[:2])))
    for trial, affected in scenarios:
        for mode in ("baseline", "fixed", "shrink"):
            new = rank(rows, mode, affected)
            before, after = set(ref), set(new)
            summary = totals[trial, mode]
            summary.update(cases=1, changed=int(ref != new), first=int(ref[0] != new[0]),
                           replacements=len(before - after), displaced=len((before - after) & affected),
                           collateral=len((before - after) - affected), flagged=len(before & affected),
                           tier_changes=sum(rows[a]["tier"] != rows[b]["tier"] for a, b in zip(ref, new)),
                           provider_delta=len(groups(new, "provider")) - len(groups(ref, "provider")),
                           cuisine_delta=len(groups(new, "cuisine")) - len(groups(ref, "cuisine")),
                           score_loss=sum(rows[i]["points"] for i in ref) - sum(rows[i]["points"] for i in new))
            if trial == "one":
                target = next(iter(affected))
                key = rows[target]["provider"], mode
                platforms[key].update(tests=1, dropped=int(target not in after),
                                      changed=int(new != ref), lost_first=int(ref[0] == target and new[0] != target),
                                      first_tests=int(ref[0] == target),
                                      deduction=rows[target]["points"] - rows[target]["shrunk"] if mode == "shrink"
                                      else 2 if mode == "fixed" else 0)
    return "mixed" if mixed else "single_control"


def write_table(path, rows):
    if rows:
        with path.open("w", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def report(folder):
    totals, platforms, markets = defaultdict(Counter), defaultdict(Counter), []
    for path in sorted(folder.glob("??.json")):
        data = json.loads(path.read_text())
        rows = data.get("candidates") or data.get("single") or []
        status = evaluate(data, totals, platforms)
        markets.append(dict(market=data["market"], status=status, candidates=len(rows),
                            primary=len(data["retrieved"]), secondary=len(data.get("secondary", [])),
                            observed=sum(r["observed"] for r in rows),
                            multiple=sum(len(set(r["signals"])) >= 2 for r in rows),
                            providers=" ".join(sorted({r["provider"] for r in rows}))))
    write_table(folder/"markets.csv", markets)
    write_table(folder/"results.csv", [dict(trial=t, mode=m, **v) for (t,m),v in totals.items()])
    write_table(folder/"platforms.csv", [dict(platform=p, mode=m, **v) for (p,m),v in sorted(platforms.items())])
    print(Counter(m["status"] for m in markets), sum(m["candidates"] for m in markets))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    report(parser.parse_args().folder)
