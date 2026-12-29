#!/usr/bin/env python3
"""Measure real, read-only CLI runs with independent empty page/image caches."""
from argparse import ArgumentParser
import base64
import hashlib
import re
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from tabetai.providers.transport.cooldown import pause_dir


def verify_inline_cards(rows, compare_path):
    """Count unique raster payloads, independently of provider URL variants."""
    hashes = set()
    paths = [r["card_html"] for r in rows]
    # The comparison is generated on demand, so it may be absent.
    for path in paths + ([compare_path] if compare_path else []):
        document = Path(path).read_text(encoding="utf-8")
        payloads = re.findall(r"""(?:src="|url\(')data:image/[^;]+;base64,([^"']+)["']""", document)
        if len(payloads) != 5:
            return False
        digests = {hashlib.sha256(base64.b64decode(data, validate=True)).digest() for data in payloads}
        if path == compare_path:
            return len(hashes) == 25 and len(digests) == 5
        hashes.update(digests)
    return len(rows) == 5 and len(hashes) == 25


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new report directory")
    parser.add_argument("--runs", type=int, choices=range(1, 6), default=3)
    parser.add_argument("--area", default="Ginza")
    parser.add_argument("--genre", default="sushi")
    parser.add_argument("--locale", choices=["en", "tw"], default="en")
    parser.add_argument("--lang", choices=["en", "zh-TW", "zh-CN", "ja", "ko"], default="en")
    parser.add_argument("--provider", choices=["tabelog", "tablecheck", "ikyu", "hotpepper"], default="tabelog")
    parser.add_argument("--also", choices=["all"])
    parser.add_argument("--with-compare", action="store_true")
    parser.add_argument("--regional-alternatives", action="store_true")
    parser.add_argument("--date")
    parser.add_argument("--time")
    parser.add_argument("--people", type=int, default=2)
    args = parser.parse_args()
    if args.time and not args.date:
        parser.error("--time needs --date for a timed benchmark")
    root = args.out.resolve()
    try:
        root.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        parser.error("--out must be a new directory")
    wrapper = f'''import json, sys
sys.path.insert(0, {str(REPO / "src")!r})
from tabetai.cli import main
from tabetai.providers.transport.http import client
from tabetai.providers.transport.images import image_client
try:
    main()
finally:
    print("BENCH_STATS=" + json.dumps({{"pages": client.stats, "images": image_client.stats}}), file=sys.stderr)
'''
    report = {"started_utc": datetime.now(timezone.utc).isoformat(),
              "scope": "CLI with inline images; includes list slots when dated, excludes Muse, agent translation/review and booking verification",
              "query": {"provider": args.provider, "also": args.also, "area": args.area, "genre": args.genre, "locale": args.locale,
                        "lang": args.lang, "with_compare": args.with_compare, "regional_alternatives": args.regional_alternatives, "date": args.date, "time": args.time, "people": args.people},
              "transport": {"page_interval_s": 0.2, "page_concurrency": 6,
                            "image_interval_s": 0.025, "image_concurrency": 6}, "runs": []}
    for number in range(1, args.runs + 1):
        run_root = root / f"cold-{number}"
        run_root.mkdir()
        env = dict(os.environ, TABETAI_CACHE_DIR=str(run_root / "http-cache"),
                   TABETAI_PAUSE_DIR=pause_dir(),  # an empty cache must not hide a real request limit
                   TABETAI_HTTP_INTERVAL="0.2", TABETAI_HTTP_CONCURRENCY="6",
                   TABETAI_IMAGE_INTERVAL="0.025", TABETAI_IMAGE_CONCURRENCY="6")
        env.pop("TABETAI_NO_CACHE", None)
        command = [sys.executable, "-c", wrapper, "recommend", "--provider", args.provider, "--area", args.area,
                   "--genre", args.genre, "--lang", args.lang, "--locale", args.locale,
                   "--limit", "5", "--backup-limit", "0",
                   "--availability-days", "1", "--embed-images", "--out-dir", str(run_root / "cards")]
        command.extend(["--people", str(args.people)])
        if args.also:
            command.extend(["--also", args.also])
        if args.with_compare:
            command.append("--with-compare")
        if args.regional_alternatives:
            command.append("--regional-alternatives")
        if args.date:
            command.extend(["--date", args.date])
        if args.time:
            command.extend(["--time", args.time])
        print(f"Starting independent cold run {number}", flush=True)
        started = time.perf_counter()
        try:
            proc = subprocess.run(command, cwd=REPO, env=env, capture_output=True, text=True, timeout=90)
        except subprocess.TimeoutExpired:
            report["error"] = f"Run {number} exceeded 90 seconds; stopped without retry"
            break
        elapsed = time.perf_counter() - started
        (run_root / "stdout.json").write_text(proc.stdout, encoding="utf-8")
        (run_root / "stderr.txt").write_text(proc.stderr, encoding="utf-8")
        stats = {}
        for line in proc.stderr.splitlines():
            if line.startswith("BENCH_STATS="):
                stats = json.loads(line.partition("=")[2])
        run = {"name": f"cold-{number}", "elapsed_s": round(elapsed, 4), "exit_code": proc.returncode,
               "within_2s": elapsed <= 2, "within_3s": elapsed <= 3, "within_5s": elapsed <= 5, "transport_stats": stats}
        if proc.returncode:
            report["error"] = "CLI failed; stopped without retry"
            report["runs"].append(run)
            break
        result = json.loads(proc.stdout)
        rows, media = result.get("restaurants", []), result.get("media", {})
        run.update({"restaurants": len(rows), "slots": [r.get("requested_slot") for r in rows],
                    "watch_candidates": len(result.get("watch_candidates", [])), "discovery": result.get("discovery"),
                    "timings_s": result.get("timings_s"), "unique_images": media.get("unique_images"),
                    "sources": [r.get("data_sources") for r in rows],
                    "failed_images": media.get("failed_images"),
                    "embedded_per_card": [c["embedded"] for c in media.get("cards", [])],
                    "enrichment_failures": sum(bool(r.get("enrich_failed")) for r in rows),
                    "pending_translations": result.get("translation", {}).get("pending", 0)})
        run["quality_bands"] = [r.get("quality_band") for r in rows]
        run["providers"] = [r.get("provider") for r in rows]
        run["also_on_counts"] = [len(r.get("also_on") or []) for r in rows]
        run["regional"] = result.get("regional")
        expected_cards = len(rows) + (1 if result.get("compare_html") else 0)
        run["unique_payloads_verified"] = verify_inline_cards(rows, result.get("compare_html"))
        if args.provider == "tabelog":
            run["cards_complete"] = (len(rows) == 5 and run["unique_payloads_verified"] and run["enrichment_failures"] == 0
                                     and len(run["embedded_per_card"]) == expected_cards
                                     and all(n == 5 for n in run["embedded_per_card"])
                                     and media.get("failed_images") == 0
                                     and all(r.get("menu_status") == "loaded" for r in rows))
        else:
            run["cards_complete"] = (len(rows) >= 1 and run["enrichment_failures"] == 0
                                     and media.get("failed_images", 0) == 0)
        run["cold_pass"] = (run["cards_complete"] and run["within_5s"]
                            and all(stats[k]["mem_hits"] == stats[k]["disk_hits"] == 0
                                    for k in ("pages", "images")))
        run["translations_complete"] = run["pending_translations"] == 0
        report["runs"].append(run)
        (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(run, ensure_ascii=False), flush=True)
        if not run["cards_complete"]:
            report["error"] = "Incomplete cards; stopped further live runs"
            break
    report["finished_utc"] = datetime.now(timezone.utc).isoformat()
    (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Report: {root / 'report.json'}")
    if report.get("error"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
