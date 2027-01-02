#!/usr/bin/env python3
"""Validate or replay the developer-only synthetic food evaluation fixtures."""
import argparse
import json
from pathlib import Path

from food_eval.adapters import legacy_smoke
from food_eval.contracts import Invalid, SPLITS
from food_eval.dataset import Dataset
from food_eval.runner import run

DEFAULT = Path(__file__).resolve().parents[1] / "evals/food/v1"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("validate", "run"):
        sub = commands.add_parser(action)
        sub.add_argument("--dataset", type=Path, default=DEFAULT)
        if action == "run":
            sub.add_argument("--split", choices=SPLITS, default="regression")
            sub.add_argument("--out-dir", type=Path, required=True)
            sub.add_argument("--resume", action="store_true")
    commands.add_parser("legacy-smoke")
    args = parser.parse_args()
    try:
        if args.action == "legacy-smoke":
            result = legacy_smoke()
        else:
            dataset = Dataset.load(args.dataset)
            if args.action == "validate":
                result = {"scope": dataset.manifest["scope"], "dataset_sha256": dataset.hash,
                          "cases": len(dataset.cases), "fixtures": len(dataset.answers)}
            else:
                result = run(dataset, args.split, args.out_dir, resume=args.resume)
    except (Invalid, OSError, ValueError) as error:
        parser.exit(2, f"evaluation: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
