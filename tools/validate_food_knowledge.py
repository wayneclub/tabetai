#!/usr/bin/env python3
"""Validate authoring records or a manifest-listed food corpus, entirely offline."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.storage.food_knowledge import (MAX_RECORD_BYTES, decode,
                                           validate_corpus, validate_record)
from tabetai.domain.food import parse_instant


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--corpus", type=Path)
    target.add_argument("--record", type=Path)
    parser.add_argument("--kind", help="entity, claim, source, context, direction, preference, case, fragment, manifest")
    parser.add_argument("--publish", action="store_true", help="Require a publishable, reviewed, rights-cleared corpus")
    parser.add_argument("--as-of", required=True, help="Explicit RFC3339 validation clock")
    args = parser.parse_args()
    try:
        parse_instant(args.as_of)
        if args.corpus:
            if args.kind:
                raise ValueError("--kind applies only to --record")
            result = validate_corpus(args.corpus, as_of=args.as_of, publish=args.publish)
        else:
            if not args.kind or args.publish:
                raise ValueError("Record validation requires --kind and does not support --publish")
            if args.record.is_symlink() or not args.record.is_file() or args.record.stat().st_size > MAX_RECORD_BYTES:
                raise ValueError("Record must be a bounded regular file")
            errors = validate_record(args.kind, decode(args.record.read_text(encoding="utf-8")))
            result = {"valid": not errors, "errors": errors}
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0 if result["valid"] else 1
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        print(json.dumps({"valid": False, "error": "invalid_food_data", "message": str(error)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
