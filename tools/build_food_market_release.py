#!/usr/bin/env python3
"""Stage a local search-only food market canary. Does not publish or install."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def build(out, *, sequence, as_of, checkout=ROOT):
    out = Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError("Output must be a new directory")
    selected = Path(checkout).resolve()
    if selected != ROOT:
        # Keep the Python entry point's strict integer contract, rather than
        # allowing argparse to coerce a string into a valid sequence.
        if type(sequence) is not int or not 1 <= sequence <= 2**53-1 or type(as_of) is not str:
            raise ValueError("Invalid local canary sequence or build time")
        # The canary contract validates against the installed BUNDLED and
        # profile objects loaded in its own Python process. Never combine a
        # foreign checkout's file inputs with this process's baseline.
        compiler = selected / "tools/build_food_market_release.py"
        if not compiler.is_file():
            raise ValueError("Selected checkout lacks the local market compiler")
        completed = subprocess.run(
            [sys.executable, "-B", str(compiler), "--out", str(out.absolute()),
             "--sequence", str(sequence), "--as-of", as_of],
            cwd=selected, capture_output=True, text=True)
        try:
            result = json.loads(completed.stdout)
        except (ValueError, UnicodeError) as error:
            raise ValueError("Selected checkout compiler returned invalid JSON") from error
        if (completed.returncode or not isinstance(result, dict)
                or result.get("status") != "local_canary"):
            reason = result.get("error") if isinstance(result, dict) else None
            raise ValueError("Selected checkout compiler failed" + (": " + reason if isinstance(reason, str) else ""))
        return result

    from tabetai.application.food.market_release import build_release
    from tabetai.storage.food_knowledge import decode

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
    parser.add_argument("--checkout", type=Path, default=ROOT, help="source checkout; default is this repository")
    parser.add_argument("--sequence", type=int, required=True)
    parser.add_argument("--as-of", required=True)
    options = parser.parse_args()
    try:
        print(json.dumps(build(options.out, sequence=options.sequence, as_of=options.as_of, checkout=options.checkout)))
        return 0
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        print(json.dumps({"status": "invalid_local_build", "error": str(error)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
