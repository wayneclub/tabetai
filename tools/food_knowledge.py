#!/usr/bin/env python3
"""The developer-only canonical food authoring and SQLite build entry."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from food_authoring_registry import load_authoring
from food_asset_transaction import ASSET_PATHS, snapshot_assets, write_assets
from build_regional_candidate_corpus import build as build_draft

DB_PATH = "src/tabetai/knowledge/food.db"
MANIFEST_PATH = "src/tabetai/knowledge/food-manifest.json"


def compile_database(*args, **kwargs):
    # Missing/corrupt generated SQLite or preview files must not prevent
    # inventory or compiler repair from the independent authoring authority.
    from food_db_compiler import compile_database as compile
    return compile(*args, **kwargs)


def check_database(*args, **kwargs):
    from food_db_compiler import check_database as check
    return check(*args, **kwargs)


def _new_output(path, checkout):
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
    return {"status": "authoring", "valid": True,
            "source_digest": inputs.source_digest,
            "sources": dict(sorted(inputs.source_hashes.items())),
            "counts": {"draft_files": len(inputs.draft_paths),
                       "regional_ledgers": len(inputs.regional_paths),
                       "parallel_shards": len(inputs.shard_paths),
                       "reference_files": len(inputs.reference_paths)}}


def _same_sources(checkout, inputs):
    if load_authoring(checkout).source_digest != inputs.source_digest:
        raise ValueError("Authoring changed during compilation; retry from a consistent snapshot")


def _validate_plan(planned):
    if type(planned) is not dict or set(planned) != set(ASSET_PATHS) or any(
            type(body) is not bytes or not body for body in planned.values()):
        raise ValueError("Compiler returned an unexpected generated asset set")


def _preview(staged, options, checkout, inputs):
    planned = compile_database(checkout, channel="local_preview", sequence=options.sequence,
                               built_at=options.as_of, inputs=inputs)
    _validate_plan(planned)
    database = planned[DB_PATH]
    manifest_bytes = planned[MANIFEST_PATH]
    manifest = json.loads(manifest_bytes)
    descriptor = manifest["db"]
    if (manifest["channel"] != "local_preview" or manifest["sequence"] != options.sequence
            or manifest["authoring_revision"] != "sha256:" + inputs.source_digest
            or descriptor["key"] != "food.db" or descriptor["size"] != len(database)
            or descriptor["sha256"] != sha256(database).hexdigest()):
        raise ValueError("Preview compiler returned inconsistent database provenance")
    staged.mkdir()
    (staged / "food.db").write_bytes(database)
    (staged / "food-manifest.json").write_bytes(manifest_bytes)
    return {"status": "local_preview", "sequence": manifest["sequence"],
            "revision": manifest["revision"], "db_bytes": len(database),
            "db_sha256": descriptor["sha256"], "semantic_sha256": descriptor["semantic_sha256"],
            "manifest_sha256": sha256(manifest_bytes).hexdigest()}


def _build(options, checkout, inputs):
    """Draft or preview from source, without requiring a write to the installed projection."""
    out = _new_output(options.out, checkout)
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
            result = _preview(staged, options, checkout, inputs)
            status = "local_preview"
        _same_sources(checkout, inputs)
        if not staged.is_dir() or staged.is_symlink():
            raise ValueError("Compiler did not produce a valid staged directory")
        # A new, exclusive destination: do not merge with existing user data.
        copytree(staged, out)
    return {"status": status, "valid": True, "source_digest": inputs.source_digest, "result": result}, 0


def run(options):
    checkout = Path(options.checkout).expanduser().resolve()
    inputs = load_authoring(checkout)
    if options.command == "inventory":
        return _inventory(inputs), 0
    if options.command == "review-inventory":
        from tabetai.knowledge.claims import review_inventory
        from tabetai.knowledge.db_schema import decode_json
        path = next((p for p in inputs.reviewed_paths
                     if p.relative_to(inputs.root).as_posix() == options.ledger), None)
        if path is None:
            raise ValueError("Select an explicitly declared reviewed ledger")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != inputs.source_hashes[options.ledger]:
            raise ValueError("Authoring changed during review inventory")
        # This command never issues review checks, a reviewer identity or an
        # approval. It supplies hashes to an independently authorized editor.
        return {"status": "inventory_only", "source_digest": inputs.source_digest,
                "row_sha256": review_inventory(decode_json(raw, 8 * 1024 * 1024))}, 0
    if options.command in {"build-draft", "build-db"}:
        return _build(options, checkout, inputs)
    writing = options.command == "sync" and options.write
    # Snapshot generated files before the independent canonical compilation.
    expected_outputs = snapshot_assets(checkout) if writing else None
    planned = compile_database(checkout, inputs=inputs)
    _validate_plan(planned)
    drift = check_database(checkout, planned)
    _same_sources(checkout, inputs)
    if writing:
        # Semantic equivalence on another SQLite producer must not cause
        # gratuitous DB churn. Exact packaged SHA is validated by the checker.
        if not drift:
            if snapshot_assets(checkout) != expected_outputs:
                raise ValueError("Generated assets changed during check; retry")
            _same_sources(checkout, inputs)
            updated = ()
        else:
            updated = write_assets(checkout, planned, expected_input_digest=inputs.source_digest,
                                   input_digest=lambda selected: load_authoring(selected).source_digest,
                                   expected_outputs=expected_outputs)
        return {"status": "synced", "valid": True, "source_digest": inputs.source_digest,
                "updated": list(updated), "generated": sorted(planned)}, 0
    if drift:
        return {"status": "drift", "valid": False, "source_digest": inputs.source_digest,
                "mismatches": sorted(drift), "next_step": "Run sync --write after reviewing authoring changes"}, 1
    return {"status": "current", "valid": True, "source_digest": inputs.source_digest,
            "generated": sorted(planned)}, 0


def parser():
    top = ArgumentParser(description=__doc__)
    top.add_argument("--checkout", type=Path, default=ROOT, help="Selected authoring repository (default: this checkout)")
    commands = top.add_subparsers(dest="command", required=True)
    commands.add_parser("inventory", help="List canonical source files and hashes; read-only")
    review = commands.add_parser("review-inventory", help="Hash declared reviewed rows; never approve them")
    review.add_argument("--ledger", required=True, help="Exact declared reviewed-claims relative path")
    commands.add_parser("check", help="Validate the canonical source and generated SQLite release; read-only")
    sync = commands.add_parser("sync", help="Check projections or write the complete verified database explicitly")
    sync.add_argument("--write", action="store_true", help="Apply the fixed generated database, manifest and Worker projection")
    draft = commands.add_parser("build-draft", help="Stage the complete quarantine corpus, never publish")
    db = commands.add_parser("build-db", help="Build an explicit local-only SQLite preview and manifest")
    for command in (draft, db):
        command.add_argument("--out", required=True, type=Path, help="New directory outside the checkout")
        command.add_argument("--as-of", required=True, help="Explicit RFC3339 clock")
    db.add_argument("--sequence", required=True, type=int, help="Monotonic local release sequence")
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
