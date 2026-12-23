#!/usr/bin/env python3
"""Validate editorial JSONL, then stage a reproducible new food corpus release."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.domain.food import parse_instant
from tabetai.storage.food_import import write_corpus
from tabetai.storage.food_knowledge import (MAX_CORPUS_BYTES, MAX_FILE_BYTES,
                                           MAX_RECORD_BYTES, MAX_RECORDS,
                                           decode, validate_corpus)

FILES = {"entities.jsonl": "entity", "claims.jsonl": "claim", "sources.jsonl": "source",
         "legacy-fragments.jsonl": "fragment", "cases.jsonl": "case",
         "explanations.jsonl": "explanation"}


def build(source, out, *, release, as_of, publish=False):
    """Do not mutate the source or leave an invalid output on validation failure."""
    parse_instant(as_of)
    source, out = Path(source), Path(out)
    if out.exists():
        raise FileExistsError("Output must be a new directory")
    if not source.is_dir():
        raise ValueError("Input must be an editorial directory")
    records, total, count = {}, 0, 0
    for name, kind in FILES.items():
        path = source / name
        if not path.exists():
            continue
        size = path.stat().st_size
        total += size
        if path.is_symlink() or not path.is_file() or size > MAX_FILE_BYTES or total > MAX_CORPUS_BYTES:
            raise ValueError("Editorial input exceeds limits or is not regular")
        rows = []
        with path.open("rb") as stream:
            for line in stream:
                count += 1
                if len(line) > MAX_RECORD_BYTES or count > MAX_RECORDS:
                    raise ValueError("Editorial record exceeds limits")
                if line.strip():
                    rows.append(decode(line))
        records[kind] = rows
    if not records.get("entity") or not records.get("source") or not records.get("claim"):
        raise ValueError("Entities, sources and claims are required")
    with TemporaryDirectory(prefix="tabetai-food-build-") as tmp:
        stage = Path(tmp) / "release"
        write_corpus(stage, records, release=release,
                     changelog=[f"Built from reviewed editorial input; release {release}." if publish
                                else f"Draft editorial build; release {release}; not runtime evidence."],
                     status="published" if publish else "draft")
        result = validate_corpus(stage, as_of=as_of, publish=publish)
        if result["valid"]:
            shutil.copytree(stage, out)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--release", required=True)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    try:
        result = build(args.input, args.out, release=args.release, as_of=args.as_of, publish=args.publish)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0 if result["valid"] else 1
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        print(json.dumps({"valid": False, "error": "invalid_food_build", "message": str(error)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
