#!/usr/bin/env python3
"""Stage a portable Agent Skills bundle in a new directory; do not install it."""
from argparse import ArgumentParser
from hashlib import sha256
from json import dumps, loads
from pathlib import Path
from shutil import copy2, copytree, ignore_patterns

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
def _verify_food_database() -> None:
    """The packaged database is one immutable runtime asset with an exact hash."""
    knowledge = ROOT / "src/tabetai/knowledge"
    db, manifest = knowledge / "food.db", knowledge / "food-manifest.json"
    if not db.is_file() or db.is_symlink() or not manifest.is_file() or manifest.is_symlink():
        raise ValueError("Missing verified bundled food database; run food_knowledge.py check/sync")
    if any((knowledge / ("food.db" + suffix)).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("Food database has an unexpected write journal")
    data = loads(manifest.read_bytes())
    ref = data["db"]
    if (data["schema_version"] != 2 or data["channel"] != "bundled" or ref["key"] != "food.db"
            or ref["size"] != db.stat().st_size or ref["sha256"] != sha256(db.read_bytes()).hexdigest()
            or ref["sha256"] in data.get("withdrawals", ())):
        raise ValueError("Food database and packaged manifest do not match")
    obsolete = ("food-v2.json", "food_names.json", "regional-profiles.json", "categories.json",
                "category_names.json", "dish_cuisines.json", "food-situations.json", "food-watch.json",
                "place_evidence.json", "food-trends-jp.json", "food-trends-kr.json", "food-trends-tw.json",
                "food-trends-us.json")
    if any((knowledge / name).exists() for name in obsolete):
        raise ValueError("Duplicate obsolete culinary runtime assets are not packageable")


def build(out: Path, *, host: str) -> None:
    if host not in {"muse"}:
        raise ValueError("Unsupported skill host")
    # Validate the immutable asset before creating an output directory.
    _verify_food_database()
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


if __name__ == "__main__":
    main()
