#!/usr/bin/env python3
"""Import legacy FOOD assets to a new editorial quarantine directory."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.storage.food_import import import_topology
from tabetai.domain.food import parse_instant


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=ROOT, help="Checkout containing the authoring registry")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--as-of", required=True, help="Acquisition timestamp, e.g. 2026-12-22T00:00:00Z")
    args = parser.parse_args()
    try:
        parse_instant(args.as_of)
        from food_authoring_registry import load_authoring

        inputs = load_authoring(args.checkout)
        report = import_topology(inputs.topology_path, inputs.fragment_paths, args.out, as_of=args.as_of,
                                 labels_path=inputs.labels_path, draft_paths=inputs.draft_paths)
        print(json.dumps({"status": "quarantine", "out": str(args.out),
                          "nodes": report["nodes"], "edges": report["edges"],
                          "claims": report["claims"], "draft_entities": report["draft_entities"],
                          "draft_claims": report["draft_claims"], "duplicate_edges": report["duplicate_edges"]}))
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        print(json.dumps({"error": "invalid_import", "message": str(error)}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
