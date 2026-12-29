#!/usr/bin/env python3
"""Run one cold read-only CLI experiment with a scripted host and isolated caches."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from benchmark_recommendation import REPO, pause_dir, verify_inline_cards


def host_flow(command, env, args, root):
    """Two blocking commands, as a host runs them. The reply is scripted, so no inference is timed."""
    start = time.monotonic()
    shown = subprocess.run(command + ["--detach"], cwd=REPO, env=env, capture_output=True, text=True, timeout=60)
    ready = time.monotonic() - start
    decision = json.loads(shown.stdout)
    if shown.returncode:
        raise SystemExit(decision["error"])
    time.sleep(args.delay)
    ids = args.ids or [c["id"] for c in decision["candidates"][:decision["count"]]]
    chosen = {c["id"]: c for c in decision["candidates"]}
    reply = {"selection": ids, "summaries": {str(i): "測試" for i in ids[:decision["show"]] if chosen[i].get("reviews_sample")}}
    cli = command[:3] + ["finish", "--dir", str(root / "exchange")]
    sent = time.monotonic()
    while True:
        done = subprocess.run(cli, input=json.dumps(reply), cwd=REPO, env=env, capture_output=True, text=True, timeout=60)
        result = json.loads(done.stdout)
        if done.returncode:
            raise SystemExit(result["error"])
        if result["stage"] != "text":
            break
        # Places that needed more text ask once more. Labels keep their source text.
        reply = {"summaries": {key: "測試" for key in result["summaries"]}, "translations": {}}
    end = time.monotonic()
    summary = json.loads(Path(result["summary"]).read_text())
    report = {"stage": result["stage"], "decision_s": round(ready, 3), "finish_s": round(end - sent, 3),
              "program_s": round(end - start - args.delay, 3), "delay": args.delay, "scripted_host": True,
              "decision_chars": len(shown.stdout), "texts_for_host": len(decision["translations"]),
              "source_labels": summary["translation"].get("source_labels"), "images": result["images"],
              "sources": result.get("sources"),
              "also_on_counts": [len(r.get("also_on") or []) for r in summary.get("restaurants", [])],
              "requests": result["transport"]["pages"].get("network"),
              "blocked": [v["blocked_status"] for v in result["transport"].values()],
              "verified": verify_inline_cards(summary["restaurants"], result.get("comparison"))}
    (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False))
    if not report["verified"] or result["stage"] != "ready" or any(report["blocked"]):
        raise SystemExit(1)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--area", required=True)
    parser.add_argument("--genre", help="omit for an unrestricted area search")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--lang", default="zh-TW", choices=("zh-TW", "zh-CN", "ja", "ko", "en"))
    parser.add_argument("--locale", default="tw", choices=("tw", "en"))
    parser.add_argument("--provider", choices=["tabelog", "tablecheck", "ikyu", "hotpepper"], default="tabelog")
    parser.add_argument("--also", choices=["all"], help="mix every seller; --provider is then not used")
    parser.add_argument("--mode", choices=("host", "split", "once", "all"), default="host",
                        help="host runs the shipped two-call flow")
    parser.add_argument("--interval", type=float, choices=(0.075, 0.1, 0.2), default=0.1)
    parser.add_argument("--prefetch", type=int, choices=range(5), default=4)
    parser.add_argument("--delay", type=float, default=0, help="scripted choice delay in seconds")
    parser.add_argument("--ids", type=int, nargs=5)
    args = parser.parse_args()
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    exchange = root / "exchange"
    env = dict(os.environ, TABETAI_CACHE_DIR=str(root / "cache"),
               TABETAI_PAUSE_DIR=pause_dir(),  # an empty cache must not hide a real request limit
               TABETAI_TRANSLATION_CACHE=str(root / "translations.json"),
               TABETAI_HTTP_INTERVAL=str(args.interval), TABETAI_HTTP_CONCURRENCY="12",
               TABETAI_IMAGE_INTERVAL="0.025", TABETAI_IMAGE_CONCURRENCY="6")
    env.pop("TABETAI_NO_CACHE", None)
    cli = "import sys;sys.path.insert(0, 'src');from tabetai.cli import main;main()"
    command = [sys.executable, "-c", cli, "recommend", *([] if args.also else ["--provider", args.provider]), "--area", args.area, *(["--genre", args.genre] if args.genre else []),
               "--regional-alternatives", "--people", "2", "--lang", args.lang, "--locale", args.locale,
               "--muse-assist", str(exchange), "--out-dir", str(root / "cards"),
               "--prefetch-limit", str(args.prefetch)]
    if args.also:
        command.extend(["--also", args.also])
    if args.mode == "host":
        return host_flow(command, env, args, root)
    if args.mode != "split":
        command.append("--muse-once")
    if args.mode == "all":
        command.append("--all-candidates")

    def receive(name):
        path = exchange / (name + ".json")
        while not path.exists():
            if process.poll() is not None or time.monotonic() - start > 90:
                raise RuntimeError(f"No {name} received. See {root / 'stdout.json'}")
            time.sleep(0.01)
        return json.loads(path.read_text())

    def answer(name, data):
        temp = exchange / "answer.tmp"
        temp.write_text(json.dumps(data))
        temp.replace(exchange / (name + ".json"))

    start = time.monotonic()
    with (root / "stdout.json").open("w") as output:
        process = subprocess.Popen(command, cwd=REPO, env=env, stdout=output)
        try:
            split = args.mode == "split"
            batch = receive("candidates" if split else "decision")
            ready = time.monotonic() - start
            ids = args.ids or list(range(batch["count"]))
            time.sleep(args.delay)
            if split:
                answer("selection", ids)
                data = receive("text")
                summary_keys = data["summaries"]
                translation_keys = data["translations"]
            else:
                data = batch
                chosen = [batch["candidates"][i] for i in ids]
                summary_keys = [str(r["id"]) for r in chosen if r["reviews_sample"]]
                translation_keys = {key for r in chosen for key in r["translate"]}
            reply = {"summaries": {i: "測試" for i in summary_keys},
                     "translations": {i: data["translations"][i][1] for i in translation_keys} if split else {}}
            if not split:
                reply["selection"] = ids
            answer("reply", reply)
            process.wait(timeout=90)
            wall = time.monotonic() - start
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait()
    result = receive("delivery")
    summary = json.loads(Path(result["summary"]).read_text())
    verified = verify_inline_cards(summary["restaurants"], result.get("comparison"))
    report = dict(result, scripted_host=True, mode=args.mode, interval=args.interval,
                  translation_count=len(translation_keys), lang=args.lang, locale=args.locale,
                  preserved=summary["translation"].get("preserved"),
                  input_count=len(batch["candidates"]), choice_ready_s=round(ready, 3),
                  wall_s=round(wall, 3), verified=verified, delay=args.delay, ids=ids)
    (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False))
    if not verified or result["stage"] != "ready" or any(
            v["blocked_status"] for v in result["transport"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
