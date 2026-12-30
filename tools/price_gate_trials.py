"""Replay whole-slate price gates from market_pilot --bounds JSONL output."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path


def load(paths):
    """Keep the last valid observation per market, area and cuisine."""
    cases = {}
    for path in paths:
        with open(path) as stream:
            for line in stream:
                row = json.loads(line)
                trial = row.get("listing_trials", {})
                if not {"control", "off", "direction"} <= trial.get("arms", {}).keys():
                    continue
                cases[row["market"], row["city"], row.get("genre") or "broad"] = row
    return cases


def replay(row, distinct, minimum, policy):
    """All decisions use the original pool. No query-level refitting."""
    trial = row["listing_trials"]
    active = trial["distinct"] >= distinct and trial["known"] >= minimum
    if policy == "bounds":
        mode = "direction" if active else "control"
    elif policy == "numeric":
        mode = "control" if active else "off"
    elif policy == "both":
        mode = "direction" if active else "off"
    else:
        raise ValueError(policy)
    arm = trial["arms"][mode]
    details = row.get("detail_trials", {})
    base, chosen = details.get("control"), details.get(mode)
    result = dict(active=int(active), sets=int(bool(arm["replaced"])), slots=arm["replaced"],
                  moved=int(arm["moved"]), missing=arm["types"].get("missing", 0),
                  paired=0, leaders=0, better=0, worse=0, menu_pairs=0, menu_gain=0, menu_loss=0)
    if base and chosen:
        result.update(paired=1, leaders=int(chosen["leader"]),
                      better=int(chosen["tiers"] < base["tiers"]),
                      worse=int(chosen["tiers"] > base["tiers"]))
        if chosen["menu"] is not None and base["menu"] is not None:
            diff = chosen["menu"] - base["menu"]
            result.update(menu_pairs=1, menu_gain=max(diff, 0), menu_loss=max(-diff, 0))
    return result


def grid(cases):
    for policy in ("numeric", "bounds", "both"):
        for distinct in (1, 2, 3, 5):
            for minimum in (1, 3, 5, 10, 15, 20, 30):
                totals = Counter()
                for row in cases.values():
                    totals.update(replay(row, distinct, minimum, policy))
                yield dict(policy=policy, distinct=distinct, minimum=minimum,
                           searches=len(cases), **totals)


def write(path, rows):
    rows = list(rows)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()
    cases = load(args.files)
    if not cases:
        parser.error("No valid bounds trials")
    args.output.mkdir(parents=True, exist_ok=True)
    write(args.output / "grid.csv", grid(cases))
    inventory = []
    results = []
    for (market, city, query), row in cases.items():
        t = row["listing_trials"]
        context = dict(market=market, city=city, query=query, known=t["known"], distinct=t["distinct"])
        for source in row["planned"]:
            counts = t["inventory"].get(source, {})
            inventory.append(dict(**context, source=source, rows=sum(counts.values()),
                                  numeric=counts.get("amount", 0)+counts.get("range", 0),
                                  status=row.get("slots", {}).get(source, "")))
        for mode, policy, minimum in (("off", "numeric", t["known"]+1), ("direction", "bounds", 0)):
            results.append(dict(**context, mode=mode, **replay(row, 0, minimum, policy)))
    write(args.output / "sources.csv", inventory)
    write(args.output / "cases.csv", results)
