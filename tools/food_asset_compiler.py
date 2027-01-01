"""Compile and verify the generated food assets from the selected authoring tree.

Compilation never writes the checkout, even when its generated projections are
missing or stale. Only the explicit transactional writer can install the plan.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copytree
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

from food_authoring_registry import MARKETS, load_authoring
from build_regional_candidate_corpus import load_regional_ledgers, validate_profile_evidence
from sync_food_names import compile_category_names, compile_names
from tabetai.storage.food_knowledge import validate_search_pack

ROOT = Path(__file__).resolve().parents[1]
_KNOWLEDGE = "src/tabetai/knowledge/"
_MUSE = "integrations/muse/"
_CORE = _KNOWLEDGE + "food-v2.json"
_PROFILES = _KNOWLEDGE + "regional-profiles.json"
_NAMES = _KNOWLEDGE + "food_names.json"
_CATEGORIES = _KNOWLEDGE + "categories.json"
_CATEGORY_NAMES = _KNOWLEDGE + "category_names.json"
_CROSSWALK = "docs/development/food-id-map.json"
OUTPUT_PATHS = tuple(sorted((_CORE, _PROFILES, _NAMES, _CATEGORIES, _CATEGORY_NAMES, _CROSSWALK,
                             _MUSE + "FOOD-TOPOLOGY.json", _MUSE + "FOOD-KNOWLEDGE.md",
                             _MUSE + "FOOD-TOPOLOGY.md")))


def _pretty(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _sorted(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _crosswalk_bytes(value):
    # Preserve the reviewed, ordered one-row-per-identity map representation.
    head = {key: row for key, row in value.items() if key != "foods"}
    body = json.dumps(head, ensure_ascii=False, indent=2, allow_nan=False)[:-2]
    rows = ",\n".join("    " + json.dumps(key, ensure_ascii=False) + ": "
                      + json.dumps(row, ensure_ascii=False, allow_nan=False)
                      for key, row in value["foods"].items())
    return (body + ',\n  "foods": {\n' + rows + "\n  }\n}\n").encode("utf-8")


def _source_bytes(inputs, path):
    raw = path.read_bytes()
    relative = path.relative_to(inputs.root).as_posix()
    if sha256(raw).hexdigest() != inputs.source_hashes[relative]:
        raise ValueError("Food authoring changed during compilation: " + relative)
    return raw


def _validate_scope(inputs):
    if set(inputs.core["markets"]) != set(MARKETS):
        raise ValueError("Food market coverage mismatch")
    # The profile origin may differ from the guide market. Preserve all
    # declared cross-market examples rather than requiring duplicate profiles.
    for market, config in inputs.core["markets"].items():
        if not set(config["picks"]) <= inputs.profiles.keys():
            raise ValueError("Missing food pick profile: " + market)
    for key, parts in inputs.categories.items():
        if (not isinstance(key, str) or not key or type(parts) is not list or len(parts) != 2
                or any(type(items) is not list or not items
                       or any(type(text) is not str or not text.strip() or not text.isprintable() for text in items)
                       or len(items) != len(set(items)) for items in parts)):
            raise ValueError("Invalid food category: " + key)


def _require_plan(planned):
    if not isinstance(planned, dict) or set(planned) != set(OUTPUT_PATHS):
        raise ValueError("Invalid generated food asset paths")
    if any(type(raw) is not bytes or not raw for raw in planned.values()):
        raise ValueError("Invalid generated food asset bytes")


# The current local-canary validator checks identity against the installed
# baseline, not arbitrary authoring data. Validate with a private candidate
# installation so a stale on-disk asset (or previously imported BUNDLED) cannot
# determine the result of the compiler. No release objects are exported here.
_VALIDATE_CANDIDATE = r'''
from pathlib import Path
import json
from tabetai.application.food.market_release import build_release, PILOT_MARKETS
root = Path.cwd()
def read(relative):
    return json.loads((root / relative).read_text(encoding="utf-8"))
base = "src/tabetai/knowledge/"
manifest, objects = build_release(read(base + "food-v2.json"), read(base + "regional-profiles.json"),
                                  read("docs/development/food-id-map.json"), read(base + "food_names.json"),
                                  sequence=1, built_at="2027-01-01T00:00:00Z")
if set(json.loads(manifest)["markets"]) != set(PILOT_MARKETS) or len(objects) != len(PILOT_MARKETS) + 1:
    raise ValueError("Incomplete local canary validation")
'''


def _validate_candidate(checkout, planned):
    source = checkout / "src/tabetai"
    if not source.is_dir() or source.is_symlink() or (checkout / "src").is_symlink():
        raise ValueError("Missing selected checkout's food runtime")
    generated = {Path(path).relative_to("src/tabetai").as_posix() for path in OUTPUT_PATHS
                 if path.startswith("src/tabetai/")}

    def ignore_stale(directory, names):
        relative = Path(directory).relative_to(source)
        ignored = {name for name in names if name == "__pycache__" or name.endswith(".pyc")
                   or (relative / name).as_posix() in generated}
        for name in set(names) - ignored:
            path = Path(directory) / name
            mode = path.lstat().st_mode
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise ValueError("Unsafe selected runtime entry: " + (relative / name).as_posix())
        return ignored

    with TemporaryDirectory(prefix="tabetai-food-candidate-") as folder:
        stage = Path(folder)
        copytree(source, stage / "src/tabetai", ignore=ignore_stale)
        for path, raw in planned.items():
            dest = stage / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
        env = {**os.environ, "PYTHONPATH": str(stage / "src"), "PYTHONDONTWRITEBYTECODE": "1",
               "TABETAI_NO_CACHE": "1", "TABETAI_GOOGLE": "0"}
        try:
            result = subprocess.run([sys.executable, "-B", "-c", _VALIDATE_CANDIDATE],
                                    cwd=stage, env=env, capture_output=True, text=True,
                                    timeout=60, check=False)
        except subprocess.TimeoutExpired as error:
            raise ValueError("Food candidate validation timed out") from error
        if result.returncode:
            # Keep normal diagnostics helpful without returning the contents
            # of any source record or including arbitrary external paths.
            lines = result.stderr.strip().splitlines()
            error = lines[-1] if lines else "candidate validator exited unsuccessfully"
            raise ValueError("Food candidate validation failed: " + error)


def compile_assets(checkout=ROOT, *, inputs=None):
    """Return all nine validated byte projections; never install them."""
    checkout = Path(checkout).resolve()
    current = load_authoring(checkout)
    if inputs is not None and (current.root != inputs.root.resolve()
                               or current.source_digest != inputs.source_digest):
        raise ValueError("Food authoring changed before compilation")
    # Reparse from the digest-fenced authority rather than trusting mutable
    # dicts on a previously returned AuthoringInputs instance.
    inputs = current
    validate_search_pack(inputs.core)
    _validate_scope(inputs)
    validate_profile_evidence(load_regional_ledgers(inputs), inputs.profiles)
    names = compile_names(checkout, core_entities=inputs.core["entities"], inputs=inputs)
    category_names = compile_category_names(checkout, names, inputs=inputs)
    planned = {_CORE: _pretty(inputs.core), _PROFILES: _pretty(inputs.profiles),
               _CROSSWALK: _crosswalk_bytes(inputs.crosswalk), _NAMES: _sorted(names),
               _CATEGORY_NAMES: _sorted(category_names),
               _CATEGORIES: _source_bytes(inputs, inputs.categories_path),
               _MUSE + "FOOD-TOPOLOGY.json": _source_bytes(inputs, inputs.topology_path),
               **{_MUSE + path.name: _source_bytes(inputs, path) for path in inputs.fragment_paths}}
    _require_plan(planned)
    _validate_candidate(checkout, planned)
    if load_authoring(checkout).source_digest != inputs.source_digest:
        raise ValueError("Food authoring changed during compilation")
    return planned


def _matches(root, relative, expected):
    directory = None
    try:
        # Pin each directory without following a link. A replaced intermediate
        # path therefore cannot redirect this read outside the selected root.
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        directory = os.open(root, flags)
        parts = Path(relative).parts
        for part in parts[:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        info = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != len(expected):
            return False
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(parts[-1], flags, dir_fd=directory), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                    or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino)):
                return False
            return stream.read(len(expected) + 1) == expected
    except OSError:
        return False
    finally:
        if directory is not None:
            os.close(directory)


def check_assets(checkout, planned):
    """Report missing, unsafe or unequal generated files without modifying them."""
    _require_plan(planned)
    root = Path(checkout).resolve()
    return [path for path in OUTPUT_PATHS if not _matches(root, path, planned[path])]
