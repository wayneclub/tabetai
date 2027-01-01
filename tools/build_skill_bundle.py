#!/usr/bin/env python3
"""Stage a portable Agent Skills bundle in a new directory; do not install it."""
from argparse import ArgumentParser
from hashlib import sha256
from json import dumps
from pathlib import Path, PurePosixPath
import os
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_NAME = "MANIFEST.json"


def write_manifest(out: Path) -> None:
    """Record every staged file's hash so an update can verify only changes.

    The manifest rides in the bundle and stays in the installed skill
    folder; the installer verifies the full managed inventory before
    executing or switching the candidate skill.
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
    if any((ROOT / name).is_symlink() for name in ("src", "src/tabetai", "src/tabetai/knowledge")):
        raise ValueError("Linked source catalogue directories are not packageable")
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


# The developer's Git index defines the selected install inventory. Working
# bytes may differ for reviewed edits (e.g. VERSION during a release), but
# untracked or ignored local files, linked files and other repo trees never
# enter this staged bundle. CI separately fences tracked source drift.
def selected_files(host):
    exact = {name: name for name in ("LICENSE", "requirements.txt", "VERSION")}
    exact.update({f"integrations/{host}/{name}": name for name in ("SKILL.md", "FLOW.md", "DESIGN.md", "bin/tabelog.py")})
    prefixes = {f"integrations/{host}/{name}/": name + "/" for name in ("references", "hooks", "assets")}
    prefixes["src/tabetai/"] = "lib/tabetai/"
    scope = [*exact, *(p.rstrip("/") for p in prefixes)]
    def git(*arguments):
        try:
            return subprocess.run(["git", "-C", str(ROOT), *arguments], check=True,
                                  capture_output=True).stdout
        except (OSError, subprocess.CalledProcessError) as exc:
            raise ValueError("Bundle staging requires the selected Git checkout") from exc
    if Path(os.fsdecode(git("rev-parse", "--show-toplevel").strip())).resolve() != ROOT.resolve():
        raise ValueError("Bundle staging requires the selected Git checkout root")
    if git("ls-files", "--others", "--exclude-standard", "-z", "--", *scope):
        raise ValueError("Stage new install files in Git before building the bundle")
    result = {}
    for entry in git("ls-files", "--stage", "-z", "--", *scope).split(b"\0"):
        if not entry:
            continue
        record, raw = entry.split(b"\t", 1)
        mode, _, stage = record.decode("ascii").split()
        source = raw.decode("utf-8")
        if stage != "0" or mode not in ("100644", "100755"):
            raise ValueError("Nonregular or unmerged tracked install file")
        path = PurePosixPath(source)
        if path.as_posix() != source or path.is_absolute() or ".." in path.parts or any(
                c.isspace() or ord(c) < 32 for c in source):
            raise ValueError("Unsafe tracked install path")
        target = exact.get(source)
        if target is None:
            for prefix, into in prefixes.items():
                if source.startswith(prefix):
                    target = into + source.removeprefix(prefix)
                    break
        if (not target or target in result or PurePosixPath(target).name == MANIFEST_NAME
                or "__pycache__" in path.parts or path.suffix == ".pyc"):
            raise ValueError("Unexpected tracked install file")
        result[target] = (source, 0o755 if mode == "100755" else 0o644)
    required = set(exact.values()) | {"lib/tabetai/knowledge/food.db", "lib/tabetai/knowledge/food-manifest.json",
                                      "assets/tabi/tabi-inline-v3.gif.b64"}
    if not required <= set(result) or any(not any(t.startswith(prefix) for t in result) for prefix in prefixes.values()):
        raise ValueError("Tracked install inventory is incomplete")
    return result


def tracked_bytes(root_fd, source):
    """Open every path component no-follow, read only a stable regular file."""
    parts = PurePosixPath(source).parts
    if os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise ValueError("Safe Git bundle staging requires no-follow directory opens")
    directory = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0), dir_fd=directory)
        with os.fdopen(fd, "rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > 128 * 1024 * 1024:
                raise ValueError("Nonregular or oversized tracked install file")
            data = handle.read(before.st_size + 1)
            after = os.fstat(handle.fileno())
            if len(data) != before.st_size or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                    after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise ValueError("Tracked install file changed during staging")
            return data
    except OSError as exc:
        raise ValueError("Missing or linked tracked install path") from exc
    finally:
        os.close(directory)


def build(out: Path, *, host: str) -> None:
    if host not in {"muse"}:
        raise ValueError("Unsupported skill host")
    # Validate the immutable asset and exact selected working bytes before
    # creating any output. Retain this bounded snapshot through the copy.
    verified_food = _verify_food_database()
    inventory = selected_files(host)
    payload = {}
    total = 0
    if len(inventory) > 10000:
        raise ValueError("Install inventory exceeds bundle bounds")
    if os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise ValueError("Safe Git bundle staging requires no-follow directory opens")
    root_fd = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for target, (source, mode) in inventory.items():
            data = tracked_bytes(root_fd, source)
            total += len(data)
            if total > 128 * 1024 * 1024:
                raise ValueError("Install inventory exceeds bundle bounds")
            payload[target] = (data, mode)
    finally:
        os.close(root_fd)
    for filename, expected in verified_food.items():
        if payload.get("lib/tabetai/knowledge/" + filename, (None,))[0] != expected:
            raise ValueError("Food catalogue changed while staging the bundle")
    # Refuse to touch existing skill installs or owned data.
    out.mkdir(parents=True, exist_ok=False)
    for target, (data, mode) in payload.items():
        path = out / target
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(data)
        path.chmod(mode)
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
