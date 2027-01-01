#!/usr/bin/env python3
"""Stage a local search-only food market canary. Does not publish or install."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.application.food.market_release import build_release
from tabetai.storage.food_knowledge import decode


def build(out, *, sequence, as_of):
    out = Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError("Output must be a new directory")
    folder = ROOT / "src/tabetai/knowledge"
    read = lambda path: decode(path.read_text(encoding="utf-8"))
    manifest, objects = build_release(
        read(folder / "food-v2.json"), read(folder / "regional-profiles.json"),
        read(ROOT / "docs/development/food-id-map.json"), read(folder / "food_names.json"),
        sequence=sequence, built_at=as_of)
    # Validate first; never overwrite an installed or earlier release.
    out.mkdir(parents=True, exist_ok=False)
    (out / "objects").mkdir()
    for key, raw in objects.items():
        (out / key).write_bytes(raw)
    (out / "manifest.json").write_bytes(manifest)
    return {"status": "local_canary", "manifest_sha256": sha256(manifest).hexdigest(),
            "objects": len(objects), "bytes": len(manifest) + sum(map(len, objects.values()))}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sequence", type=int, required=True)
    parser.add_argument("--as-of", required=True)
    options = parser.parse_args()
    try:
        print(json.dumps(build(options.out, sequence=options.sequence, as_of=options.as_of)))
        return 0
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        print(json.dumps({"status": "invalid_local_build", "error": str(error)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
