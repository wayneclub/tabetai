#!/usr/bin/env python3
"""Stage a portable Agent Skills bundle in a new directory; do not install it."""
from argparse import ArgumentParser
from hashlib import sha256
from json import dumps
from pathlib import Path
from shutil import copy2, copytree, ignore_patterns
import sys

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_NAME = "MANIFEST.json"


def write_manifest(out: Path) -> None:
    """Record every staged file's hash so an update can verify only changes.

    The manifest rides in the bundle and stays in the installed skill
    folder; the next update compares it with the new bundle's manifest
    and syntax-compiles only the Python files whose hash changed.
    """
    files = {}
    for path in sorted(out.rglob("*")):
        if not path.is_file() or path.name == MANIFEST_NAME:
            continue
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        rel = path.relative_to(out).as_posix()
        files[rel] = sha256(path.read_bytes()).hexdigest()
    manifest = {"version": (out / "VERSION").read_text(
        encoding="utf-8").strip(), "files": files}
    (out / MANIFEST_NAME).write_text(
        dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8")
def _verify_food_database() -> dict[str, bytes]:
    """Verify the source-bound catalogue before creating a portable bundle.

    A self-consistent manifest hash alone does not establish SQLite validity
    or match the canonical authoring inputs. Retain the checked bytes so the
    bundle cannot copy a different catalogue after this gate.
    """
    sys.path.insert(0, str(ROOT / "src"))
    from tabetai.knowledge.catalog import KnowledgeCatalog, read_release_file
    from tabetai.knowledge.db_schema import MAX_DB_BYTES, MAX_MANIFEST_BYTES
    from food_db_compiler import check_database
    knowledge = ROOT / "src/tabetai/knowledge"
    db, manifest = knowledge / "food.db", knowledge / "food-manifest.json"
    if not db.is_file() or db.is_symlink() or not manifest.is_file() or manifest.is_symlink():
        raise ValueError("Missing verified bundled food database; run food_knowledge.py check/sync")
    if any((knowledge / ("food.db" + suffix)).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("Food database has an unexpected write journal")
    manifest_raw, _ = read_release_file(knowledge, "food-manifest.json", MAX_MANIFEST_BYTES)
    database_raw, _ = read_release_file(knowledge, "food.db", MAX_DB_BYTES)
    # This is a validation snapshot, not an installed trusted catalogue.
    # Explicitly require full schema, row, crosswalk, menu and semantic checks.
    with KnowledgeCatalog.from_bytes(manifest_raw, database_raw, expected_channel="bundled"):
        pass
    if check_database(ROOT):
        raise ValueError("Food database is not current with canonical authoring; run food_knowledge.py check/sync")
    if manifest.read_bytes() != manifest_raw or db.read_bytes() != database_raw:
        raise ValueError("Food database changed during bundle verification")
    obsolete = ("food-v2.json", "food_names.json", "regional-profiles.json", "categories.json",
                "category_names.json", "dish_cuisines.json", "food-situations.json", "food-watch.json",
                "place_evidence.json", "food-trends-jp.json", "food-trends-kr.json", "food-trends-tw.json",
                "food-trends-us.json")
    if any((knowledge / name).exists() for name in obsolete):
        raise ValueError("Duplicate obsolete culinary runtime assets are not packageable")
    return {"food.db": database_raw, "food-manifest.json": manifest_raw}


def build(out: Path, *, host: str) -> None:
    if host not in {"muse"}:
        raise ValueError("Unsupported skill host")
    # Validate the immutable asset before creating an output directory.
    verified_food = _verify_food_database()
    # Refuse to touch existing skill installs or owned data.
    out.mkdir(parents=True, exist_ok=False)
    copy2(ROOT / "LICENSE", out / "LICENSE")
    copy2(ROOT / "requirements.txt", out / "requirements.txt")
    # Host procedure remains separate; culinary data is only in the
    # verified database under lib/tabetai/knowledge.
    filenames = ("SKILL.md", "FLOW.md", "DESIGN.md")
    for filename in filenames:
        copy2(ROOT / "integrations" / host / filename, out / filename)
    copytree(ROOT / "integrations" / host / "references", out / "references")
    copytree(ROOT / "integrations" / host / "hooks", out / "hooks")
    copy2(ROOT / "VERSION", out / "VERSION")
    # Whole assets tree: the first-run greeting GIF (.gif.b64) lives here,
    # and a pattern list is how it once got left out of installs.
    copytree(ROOT / "integrations" / host / "assets", out / "assets")
    copytree(ROOT / "src" / "tabetai", out / "lib" / "tabetai",
             ignore=ignore_patterns("__pycache__", "*.pyc"))
    for filename, expected in verified_food.items():
        path = out / "lib" / "tabetai" / "knowledge" / filename
        if not path.is_file() or path.is_symlink() or path.read_bytes() != expected:
            raise ValueError("Food catalogue changed while staging the bundle")
    bin_dir = out / "bin"
    bin_dir.mkdir()
    # The launcher ships in the repo; copy it verbatim so a bundle install
    # and a file-copy install run exactly the same file.
    copy2(ROOT / "integrations" / host / "bin" / "tabelog.py",
          bin_dir / "tabelog.py")
    write_manifest(out)


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--host", choices=["muse"], required=True)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        build(args.output, host=args.host)
    except FileExistsError:
        parser.error("output must be a new directory")
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
