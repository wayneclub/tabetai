#!/usr/bin/env python3
"""Compare source trees on mixed searches (`recommend --also all`), one cold process per search.

  python3 tools/benchmark_mixed.py --out scratch/mixed --src before=/tmp/old/src --src after=src

Versions alternate which goes first. A refusal by any provider ends the batch. With `--mode record`
the network answers go to `--tape`, and `--mode replay` then repeats the same searches offline.
See `mixed_trace.py` for the events, and docs/operations/performance.md for how to read them.
"""
import csv
import json
import os
import statistics
import subprocess
import sys
import time
from argparse import ArgumentParser
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
CITIES = {"Tokyo": ("銀座", "新宿"), "Osaka": ("梅田", "難波"), "Kyoto": ("祇園四条", "京都駅"),
          "Nagoya": ("名古屋駅", "栄"), "Fukuoka": ("博多駅", "天神")}
STOPPED = {"refused", "paused", "limited"}


def run(src, area, out, mode, tape, extra=()):
    out.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("TABETAI_") and "COOKIE" not in k.upper()}
    env.update(TABETAI_NO_CACHE="1", PYTHONPATH=str(Path(src).resolve()), MIXED_TRACE=str(out / "trace.jsonl"),
               MIXED_MODE=mode, **({"MIXED_TAPE": str(tape)} if tape else {}))
    if mode == "replay":
        env["TABETAI_CACHE_DIR"] = str(out / "cache")  # a recorded refusal must not hold real searches
    command = [sys.executable, str(TOOLS / "mixed_trace.py"), "recommend", "--area", area, "--also", "all",
               "--limit", "5", "--backup-limit", "0", "--search-pages", "1", "--availability-days", "1",
               "--prefetch-limit", "0", "--out-dir", str(out / "cards"), *extra]
    started = time.monotonic()
    env["MIXED_START"] = repr(started)
    done = subprocess.run(command, env=env, capture_output=True, text=True, timeout=90)
    wall = round(time.monotonic() - started, 3)
    (out / "stderr.txt").write_text(done.stderr, encoding="utf-8")
    result = json.loads(done.stdout) if done.stdout.strip() else {"error": "no output"}
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    (out / "wall.json").write_text(json.dumps({"wall": wall, "exit": done.returncode}), encoding="utf-8")
    return load(out)


def load(out):
    lines = (out / "trace.jsonl").read_text(encoding="utf-8").splitlines() if (out / "trace.jsonl").exists() else []
    return {"result": json.loads((out / "result.json").read_text(encoding="utf-8")),
            "events": [json.loads(line) for line in lines], **json.loads((out / "wall.json").read_text())}


def named(events, kind, **match):
    return [e for e in events if e["event"] == kind and all(e.get(k) == v for k, v in match.items())]


def most_at_once(requests):
    """The most requests open at one moment."""
    edges = sorted([(e["begun"], 1) for e in requests] + [(e["t"], -1) for e in requests])
    top = now = 0
    for _, step in edges:
        now += step
        top = max(top, now)
    return top


def finalists(events):
    return {r["url"] for e in named(events, "details") for r in e["rows"]}


def timing(found):
    events, seconds = found["events"], found["result"].get("timings_s") or {}
    span = {e["name"]: e for e in named(events, "span")}

    def length(name):
        return round(span[name]["t"] - span[name]["begun"], 3) if name in span else None

    def at(kind):
        return next((e["t"] for e in named(events, kind)), None)
    waits = named(events, "waited")
    net = named(events, "net")
    # Earlier snapshots only decided which pages to read ahead.
    states = next((e["states"] for e in reversed(named(events, "snapshot"))), {})
    return {
        "wall": found["wall"], "imported": at("imported"), "lists_requested": at("lists_requested"),
        "discover": length("discover"), "primary_list": length("discover_with_region"),
        "waited_for_lists": round(sum(e["t"] - e["begun"] for e in waits), 3),
        "enrich": length("enrich"), "prepare": length("prepare"), "publish": length("publish"),
        "internal": seconds.get("total"), "main_done": at("main_done"), "exit": at("exit"),
        "read_ahead": len({u for e in named(events, "guess") for u in e["sure"]}),
        "read_ahead_unused": len({u for e in named(events, "guess") for u in e["sure"]} - finalists(events)),
        "requests": len(net), "requests_by_host": dict(Counter(e["host"] for e in net)),
        "at_once_by_host": {h: most_at_once([e for e in net if e["host"] == h]) for h in {e["host"] for e in net}},
        "late": [p for p, s in states.items() if s == "late"],
        "first_rows": {p: min((e["t"] for e in named(events, "published", provider=p) if e["count"]), default=None)
                       for p in {e["provider"] for e in named(events, "published")}},
        "replay_misses": len(named(events, "replay_miss")),
        "refused": sorted({e["host"] for e in net if e["status"] in (401, 403, 429)}
                          | {p for e in named(events, "final_states") for p, s in e["states"].items() if s in STOPPED}),
    }


def funnel(found):
    """Per provider: how many restaurants reached each step, and why the others left."""
    events, rows = found["events"], []
    snapshot = next(reversed(named(events, "snapshot")), {"t": 0, "exits": {}, "states": {}})
    listing = next(iter(named(events, "ordered", stage="candidates")), {"rows": []})
    details = {r["url"]: r for e in named(events, "details") for r in e["rows"]}
    chosen = [r["url"] for r in found["result"].get("restaurants", [])]
    requested = next((e["providers"] for e in named(events, "lists_requested")), [])
    for provider in ["tabelog", *requested]:
        pages = named(events, "published", provider=provider)
        in_time = [e for e in pages if e["t"] <= snapshot["t"]]
        exits = snapshot["exits"].get(provider, {})
        ranked = [r for r in listing["rows"] if (r.get("reputation") or {}).get("source") == provider]
        read = [r for r in details.values() if r["provider"] == provider]
        reasons = Counter(v for v in exits.values() if v)
        counts = {
            "parsed": pages[-1]["count"] if pages else (len(ranked) if provider == "tabelog" else 0),
            "in_snapshot": len(exits) if provider != "tabelog" else len(ranked),
            "labeled": sum(v != "no_label" for v in exits.values()) if provider != "tabelog" else len(ranked),
            "unseen": sum(v not in ("no_label", "seen") for v in exits.values()) if provider != "tabelog" else len(ranked),
            "distinct": sum(v is None for v in exits.values()) if provider != "tabelog" else len(ranked),
            "eligible": len(ranked),
            "detail_attempted": len(read),
            "usable": sum(not r["failed"] for r in read),
            "final_distinct": sum(r["kept"] and not r["failed"] for r in read),
            "selected": sum(r.get("provider", "tabelog") == provider for r in found["result"].get("restaurants", [])),
        }
        steps = list(counts)
        last = next((s for s in reversed(steps) if counts[s]), None)
        lost = max(zip(steps, steps[1:]), key=lambda s: counts[s[0]] - counts[s[1]])
        best = next((r for r in ranked if r["url"] not in chosen), None)
        rows.append({
            "provider": provider, "state": snapshot["states"].get(provider, "main" if provider == "tabelog" else None),
            "pages": len(pages), "pages_in_time": len(in_time), **counts, "last_viable_stage": last,
            "largest_loss": f"{lost[0]}>{lost[1]}:{counts[lost[0]] - counts[lost[1]]}", "reasons": dict(reasons),
            "best_excluded": best and {k: best.get(k) for k in ("name", "place", "score", "tier", "parts", "area_genre")},
        })
    return rows


def p90(values):
    return sorted(values)[max(0, -(-9 * len(values) // 10) - 1)]


def write_csv(path, rows):
    if rows:
        with open(path, "w", newline="", encoding="utf-8-sig") as out:
            writer = csv.DictWriter(out, list(rows[0]))
            writer.writeheader()
            writer.writerows({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                              for k, v in r.items()} for r in rows)


def cuisine(row):
    """The first label, with Japanese, Chinese and English spellings of one cuisine folded together."""
    sys.path.insert(0, str(TOOLS.parent / "src"))
    from tabetai.domain.cuisines import CUISINES, cuisine_id
    from tabetai.domain.ranking import _genre_tokens, _token_category
    tokens = _genre_tokens(row)
    if not tokens:
        return None
    known = cuisine_id(tokens[0])
    return known if known in CUISINES else _token_category(tokens[0]) or tokens[0].casefold()


def report(root, runs):
    timings, shops, steps, totals = [], [], [], defaultdict(list)
    for (label, city, area), found in runs.items():
        timings.append({"version": label, "city": city, "area": area, **timing(found)})
        scored = {r["url"]: r for e in named(found["events"], "ordered", stage="enrichment") for r in e["rows"]}
        for row in found["result"].get("restaurants", []):
            seen = scored.get(row["url"], {})
            shops.append({"version": label, "city": city, "area": area, "rank": row["rank"], "name": row["name"],
                          "provider": row.get("provider") or "tabelog", "cuisine": cuisine(seen),
                          "label": seen.get("area_genre"), "rating": row.get("rating") or row.get("source_rating"),
                          "reviews": row.get("reviews") or row.get("source_reviews"), "price_jpy": row.get("price_jpy"),
                          "score": seen.get("score"), "parts": seen.get("parts"), "enrich_failed": row.get("enrich_failed"),
                          "also_on": row.get("also_on"), "url": row["url"]})
        steps += [{"version": label, "city": city, "area": area, **r} for r in funnel(found)]
        totals[label].append((city, area))
    write_csv(root / "timings.csv", timings)
    write_csv(root / "restaurants.csv", shops)
    write_csv(root / "funnel.csv", steps)
    write_csv(root / "hotpepper-funnel.csv", [s for s in steps if s["provider"] == "hotpepper"])
    summary = {}
    for label, areas in totals.items():
        walls = [t["wall"] for t in timings if t["version"] == label]
        mine = [s for s in shops if s["version"] == label]
        slates = [[s for s in mine if s["area"] == area] for _, area in areas]
        shares = Counter(s["provider"] for s in mine)
        summary[label] = {
            "mean": round(statistics.mean(walls), 3), "median": round(statistics.median(walls), 3), "p90": p90(walls),
            "waited_mean": round(statistics.mean(t["waited_for_lists"] for t in timings if t["version"] == label), 3),
            "slots": len(mine), "shares": dict(shares), "first_places": dict(Counter(s["provider"] for s in mine if s["rank"] == 1)),
            "sources_per_five": round(statistics.mean(len({s["provider"] for s in x}) for x in slates), 2),
            "mixed_areas": sum(len({s["provider"] for s in x}) > 1 for x in slates),
            "cuisines_per_five": round(statistics.mean(len({s["cuisine"] for s in x if s["cuisine"]}) for x in slates), 2),
            "unknown_cuisine": sum(not s["cuisine"] for s in mine),
            "concentration": round(sum((n / len(mine)) ** 2 for n in shares.values()), 3) if mine else None,
            "distinct_urls": len({s["url"] for s in mine}), "failed_details": sum(bool(s["enrich_failed"]) for s in mine),
            "requests": sum(t["requests"] for t in timings if t["version"] == label),
            "late": dict(Counter(p for t in timings if t["version"] == label for p in t["late"])),
            "replay_misses": sum(t["replay_misses"] for t in timings if t["version"] == label),
        }
    (root / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary


def main():
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--src", action="append", required=True, metavar="LABEL=DIR")
    parser.add_argument("--mode", choices=["live", "record", "fill", "replay"], default="live")
    parser.add_argument("--tape", type=Path)
    parser.add_argument("--area", action="append", help="only these of the ten areas")
    parser.add_argument("--gap", type=float, default=3.0, help="seconds between searches that use the network")
    parser.add_argument("--jobs", type=int, default=1, help="searches at once. For replay only, and not for timing")
    args = parser.parse_args()
    if args.jobs > 1 and args.mode != "replay":
        parser.error("--jobs is for replay")
    if args.mode != "live" and not args.tape:
        parser.error("--tape is needed to record or replay")
    versions = [item.split("=", 1) for item in args.src]
    areas = [(c, a) for c, found in CITIES.items() for a in found if not args.area or a in args.area]
    jobs = [(label, src, city, area) for n, (city, area) in enumerate(areas)
            for label, src in (versions if n % 2 == 0 else versions[::-1])]
    args.out.mkdir(parents=True, exist_ok=True)
    started, runs = datetime.now(timezone.utc).isoformat(timespec="seconds"), {}

    def one(job):
        label, src, city, area = job
        return job, run(src, area, args.out / label / f"{city}-{area}", args.mode, args.tape and args.tape / area)

    stopped = None
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for n, (job, found) in enumerate(pool.map(one, jobs) if args.jobs > 1 else map(one, jobs)):
            label, _, city, area = job
            runs[label, city, area] = found
            seen = timing(found)
            print(label, area, seen["wall"], [r.get("provider") or "tabelog" for r in found["result"].get("restaurants", [])],
                  found["result"].get("error") or "", flush=True)
            if args.mode != "replay":
                if seen["refused"]:
                    stopped = f"{area}: {seen['refused']}"
                    print("Stopped, a provider refused:", stopped, flush=True)
                    break
                time.sleep(args.gap if n < len(jobs) - 1 else 0)
    manifest = {"started_utc": started, "finished_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "mode": args.mode, "versions": dict(versions), "areas": areas, "python": sys.version.split()[0],
                "order": [[j[0], j[3]] for j in jobs], "stopped": stopped}
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report(args.out, runs), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
