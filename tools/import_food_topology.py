#!/usr/bin/env python3
"""Import legacy FOOD assets to a new editorial quarantine directory."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.storage.food_import import import_topology
from tabetai.domain.food import parse_instant


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", required=True, type=Path)
    parser.add_argument("--prose", action="append", type=Path, default=[])
    parser.add_argument("--labels", type=Path,
                        help="Draft names for languages the graph lacks, e.g. src/tabetai/knowledge/labels/food-labels-draft.json")
    parser.add_argument("--draft", action="append", type=Path, default=[],
                        help="Unreviewed topic file or directory, e.g. src/tabetai/knowledge/drafts")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--as-of", required=True, help="Acquisition timestamp, e.g. 2026-12-22T00:00:00Z")
    args = parser.parse_args()
    try:
        parse_instant(args.as_of)
        report = import_topology(args.graph, args.prose, args.out, as_of=args.as_of, labels_path=args.labels,
                                 draft_paths=args.draft)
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
