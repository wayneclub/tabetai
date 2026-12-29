"""Replay decision deadlines on complete, uncapped conditional pilot observations."""
import argparse
import csv
import json
from statistics import mean
import sys


def replay(data, cap):
    p = data["probes"]
    if p["cap"] is not None:
        raise ValueError("A capped read cannot estimate longer deadlines")
    requested = cap != 0 and "provider" in p
    ready = requested and (cap is None or p["ms"] <= cap) and p["status"] == "read"
    wait = p["ms"] if cap is None else min(cap, p["ms"])
    gain = p["after"] - p["before"] if ready else 0
    return dict(market=data["market"], city=data["city"], genre=data["genre"],
                cap="full" if cap is None else cap, status=p["status"], before=p["before"],
                launched=int(requested), requests=p["requests"] if requested else 0,
                ready=int(ready), entered=int(ready and p["entered"]), first=int(ready and p["first"]),
                gain=gain, wait_ms=wait, full_wall=data["wall"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    args = parser.parse_args()
    with open(args.file) as source:
        cases = [json.loads(line) for line in source]
    if any("probes" not in case for case in cases):
        parser.error("Missing ranking data. Separate failed searches first.")
    writer = None
    for cap in (0, 500, 1000, 1250, 1500, 2000, 3000, None):
        rows = [replay(case, cap) for case in cases]
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=rows[0])
            writer.writeheader()
        writer.writerows(rows)
        for group in ("TH", "HK", "all"):
            selected = [r for r in rows if group in (r["market"], "all")]
            if selected:
                totals = {k: sum(r[k] for r in selected)
                          for k in ("launched", "requests", "ready", "entered", "first", "gain")}
                print(cap, group, len(selected), totals,
                      round(mean(r["wait_ms"] for r in selected)), file=sys.stderr)


if __name__ == "__main__":
    main()
