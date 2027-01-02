#!/usr/bin/env python3
"""Plan or evaluate a private graph treatment. Performs no remote operations."""
import argparse
import json
from pathlib import Path
from food_eval import graph_ablation as graph
from run_food_comparator import HOST_DEFAULT, lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan","register","blind-packets","report"])
    parser.add_argument("--manifest", type=Path, default=HOST_DEFAULT)
    parser.add_argument("--split", choices=graph.base.SIZES, default="shakedown")
    for name in ("registration","references","captures","judgments","reference-dir","trace-dir","packet-dir","blind-key-file"):
        parser.add_argument("--"+name, type=Path)
    parser.add_argument("--registration-sha256")
    a = parser.parse_args()
    load = lambda p: json.loads(p.read_text(encoding="utf-8"))
    try:
        result = graph.run(a.action, load(a.manifest), a.split,
            registration=load(a.registration) if a.registration else None, registration_pin=a.registration_sha256,
            references=lines(a.references), captures=lines(a.captures), judgments=lines(a.judgments),
            reference_dir=a.reference_dir, trace_dir=a.trace_dir, packet_dir=a.packet_dir,
            key=a.blind_key_file.read_bytes() if a.blind_key_file else None)
    except (ValueError, KeyError, TypeError, OSError) as error:
        parser.exit(2, f"graph ablation: {error}\n")
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
