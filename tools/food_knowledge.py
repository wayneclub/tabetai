#!/usr/bin/env python3
"""Developer-only entry for canonical food authoring and offline projections."""
from argparse import ArgumentParser
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from food_authoring_registry import load_authoring
from food_asset_compiler import check_assets, compile_assets
from food_asset_transaction import snapshot_assets, write_assets
from build_regional_candidate_corpus import build as build_draft


def build_canary(*args, **kwargs):
    # Importing the artifact compiler may load the packaged vocabulary. A
    # broken/missing generated core must not prevent inventory/check/sync.
    from build_food_market_release import build
    return build(*args, **kwargs)


def _new_output(path, checkout):
    """Artifact staging is separate from tracked authoring and generated assets."""
    raw = Path(path).expanduser()
    if raw.exists() or raw.is_symlink():
        raise FileExistsError("Output must be a new directory")
    out = raw.resolve()
    if out == checkout or checkout in out.parents:
        raise ValueError("Build output must be outside the selected checkout")
    if not out.parent.is_dir():
        raise ValueError("Build output parent must already exist")
    return out


def _inventory(inputs):
    # Digests/relative filenames are useful for the editor; no draft contents,
    # inferred review status or raw source material are emitted.
    return {"status": "authoring", "valid": True,
            "source_digest": inputs.source_digest,
            "sources": dict(sorted(inputs.source_hashes.items())),
            "counts": {"draft_files": len(inputs.draft_paths),
                       "regional_ledgers": len(inputs.regional_paths),
                       "parallel_shards": len(inputs.shard_paths),
                       "reference_files": len(inputs.reference_paths)}}


def _build(options, checkout, inputs, planned):
    """Build privately, then deliver only complete output from the same source snapshot."""
    out = _new_output(options.out, checkout)
    # Existing compiler/builders own schema and publication boundaries. Even
    # failed builds or a source edit during compilation leave requested out absent.
    with TemporaryDirectory(prefix="tabetai-food-authoring-build-") as folder:
        staged = Path(folder) / "artifact"
        if options.command == "build-draft":
            report = build_draft(staged, as_of=options.as_of, checkout=checkout)
            result = {"counts": report.get("counts", {}), "errors": len(report.get("errors", [])),
                      "warnings": len(report.get("warnings", []))}
            if not report.get("valid"):
                result["error_examples"] = report.get("errors", [])[:20]
                return {"status": "invalid_draft", "valid": False, "result": result}, 1
            status = "quarantine"
        else:
            result = build_canary(staged, sequence=options.sequence, as_of=options.as_of, checkout=checkout)
            if result.get("status") != "local_canary":
                raise ValueError("Canary compiler did not return a local canary")
            status = "local_canary"
        if load_authoring(checkout).source_digest != inputs.source_digest or check_assets(checkout, planned):
            raise ValueError("Authoring or generated assets changed during build; retry from a consistent snapshot")
        if not staged.is_dir() or staged.is_symlink():
            raise ValueError("Compiler did not produce a valid staged directory")
        # copytree's exclusive target creation refuses an existing destination,
        # including a race with another caller; it never merges with user files.
        copytree(staged, out)
    return {"status": status, "valid": True, "source_digest": inputs.source_digest,
            "result": result}, 0


def run(options):
    checkout = Path(options.checkout).expanduser().resolve()
    inputs = load_authoring(checkout)
    if options.command == "inventory":
        return _inventory(inputs), 0
    writing = options.command == "sync" and options.write
    # Snapshot generated files before compiling, not after. The writer owns a
    # lock, input/output drift fences and rollback of its fixed output allowlist.
    expected_outputs = snapshot_assets(checkout) if writing else None
    planned = compile_assets(checkout, inputs=inputs)
    if writing:
        updated = write_assets(checkout, planned, expected_input_digest=inputs.source_digest,
                               input_digest=lambda selected: load_authoring(selected).source_digest,
                               expected_outputs=expected_outputs)
        return {"status": "synced", "valid": True, "source_digest": inputs.source_digest,
                "updated": list(updated), "generated": sorted(planned)}, 0
    drift = check_assets(checkout, planned)
    if drift:
        return {"status": "drift", "valid": False, "source_digest": inputs.source_digest,
                "mismatches": sorted(drift), "next_step": "Run sync --write after reviewing authoring changes"}, 1
    if options.command in {"build-draft", "build-canary"}:
        return _build(options, checkout, inputs, planned)
    return {"status": "current", "valid": True, "source_digest": inputs.source_digest,
            "generated": sorted(planned)}, 0


def parser():
    top = ArgumentParser(description=__doc__)
    top.add_argument("--checkout", type=Path, default=ROOT, help="Selected authoring repository (default: this checkout)")
    commands = top.add_subparsers(dest="command", required=True)
    commands.add_parser("inventory", help="List canonical source files and hashes; read-only")
    commands.add_parser("check", help="Validate canonical inputs and exact generated projections; read-only")
    sync = commands.add_parser("sync", help="Check projections or write the fixed generated assets explicitly")
    sync.add_argument("--write", action="store_true", help="Apply the complete validated projection")
    draft = commands.add_parser("build-draft", help="Stage the complete quarantine corpus, never publish")
    canary = commands.add_parser("build-canary", help="Stage the immutable local-only market pack canary")
    for command in (draft, canary):
        command.add_argument("--out", required=True, type=Path, help="New directory outside the checkout")
        command.add_argument("--as-of", required=True, help="Explicit RFC3339 clock")
    canary.add_argument("--sequence", required=True, type=int, help="Monotonic local release sequence")
    return top


def main(argv=None):
    options = parser().parse_args(argv)
    try:
        result, status = run(options)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, RuntimeError) as error:
        result, status = {"status": "invalid", "valid": False, "error": str(error)}, 1
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False))
    return status


if __name__ == "__main__":
    sys.exit(main())
