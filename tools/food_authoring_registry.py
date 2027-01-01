"""Locate the single food authoring authority and its ordered source inputs.

The manifest declares editable inputs, not runtime output files or publication
approval. Compiler-specific semantic validation happens after this path gate.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.storage.food_knowledge import decode

AUTHORITY = Path("editorial/food-authoring")
MARKETS = ("JP", "US", "KR", "TW", "HK", "SG", "TH", "CN", "FR", "GB", "IT", "ES", "CA", "AU")
REQUIRED_SHARDS = ("us-east-south", "us-west-midwest", "kr-north-central", "kr-south-jeju",
                   "tw-north-central", "tw-south-east-islands")
OPTIONAL_SHARDS = ("kr-menu-800-labels",)
OLD_EDITORIAL_FOLDERS = ("drafts", "labels", "regional-candidates", "parallel-learning", "references")
MANIFEST_FIELDS = {"schema_version", "status", "core", "profiles", "crosswalk", "categories", "legacy",
                   "regional_candidates", "parallel_learning", "references"}
FIXED_PATHS = {"core": "core.json", "profiles": "profiles.json", "crosswalk": "crosswalk.json",
               "categories": "categories.json"}
TOPOLOGY = "legacy/FOOD-TOPOLOGY.json"
FRAGMENTS = ["legacy/FOOD-KNOWLEDGE.md", "legacy/FOOD-TOPOLOGY.md"]
LABELS = "legacy/labels/food-labels-draft.json"
PROJECTION = "parallel-learning/lexical-projection.json"


@dataclass(frozen=True)
class AuthoringInputs:
    """Validated, checkout-local source paths, parsed runtime inputs and byte digests."""
    root: Path
    manifest: dict
    status: str
    core: dict
    profiles: dict
    crosswalk: dict
    categories: dict
    core_path: Path
    profiles_path: Path
    crosswalk_path: Path
    categories_path: Path
    topology_path: Path
    fragment_paths: tuple[Path, ...]
    labels_path: Path
    draft_paths: tuple[Path, ...]
    regional_paths: tuple[Path, ...]
    shard_paths: tuple[Path, ...]
    projection_path: Path
    reference_paths: tuple[Path, ...]
    source_hashes: dict[str, str]
    source_digest: str


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _directory(path):
    _require(path.is_dir() and not path.is_symlink(), f"Invalid authoring directory: {path.name}")


def _json_names(value, prefix, *, required=True):
    """Allow explicit, ordered ordinary JSON files within one source family."""
    _require(isinstance(value, list) and (not required or bool(value)), f"Missing {prefix} source list")
    pattern = re.compile(re.escape(prefix) + r"/[a-z0-9][a-z0-9_-]*\.json")
    _require(all(isinstance(name, str) and pattern.fullmatch(name) for name in value),
             f"Invalid {prefix} source path")
    _require(value == sorted(set(value)), f"Unordered or duplicate {prefix} source list")
    return value


def _source(root, relative):
    # All manifest paths have already been matched to fixed names or a strict
    # one-directory grammar. Check each existing component without resolving
    # a symlink to an undeclared file.
    path = root
    for part in Path(relative).parts[:-1]:
        path /= part
        _directory(path)
    path /= Path(relative).name
    _require(path.is_file() and not path.is_symlink(), f"Missing or invalid authoring file: {relative}")
    return path


def _object(data, name):
    value = decode(data.decode("utf-8"))
    _require(isinstance(value, dict) and bool(value), f"Invalid authoring JSON object: {name}")
    return value


def load_authoring(checkout: Path = ROOT) -> AuthoringInputs:
    """Read the exact manifest inventory; never search generated runtime paths."""
    checkout = Path(checkout)
    editorial = checkout / AUTHORITY.parent
    root = checkout / AUTHORITY
    _directory(editorial)
    _directory(root)
    _require(not any((editorial / name).exists() or (editorial / name).is_symlink()
                     for name in OLD_EDITORIAL_FOLDERS), "Duplicate pre-authority editorial folder")
    manifest_path = _source(root, "manifest.json")
    manifest_bytes = manifest_path.read_bytes()
    manifest = _object(manifest_bytes, "manifest.json")
    _require(set(manifest) == MANIFEST_FIELDS and type(manifest["schema_version"]) is int
             and manifest["schema_version"] == 1 and manifest["status"] == "authoring",
             "Invalid food authoring manifest")
    _require(all(manifest[key] == name for key, name in FIXED_PATHS.items()),
             "Invalid core/profiles/crosswalk/categories source path")

    legacy = manifest["legacy"]
    _require(isinstance(legacy, dict) and set(legacy) == {"topology", "fragments", "labels", "drafts"}
             and legacy["topology"] == TOPOLOGY and legacy["fragments"] == FRAGMENTS
             and legacy["labels"] == LABELS, "Invalid legacy source declaration")
    drafts = _json_names(legacy["drafts"], "legacy/drafts")
    regional = manifest["regional_candidates"]
    _require(regional == [f"regional-candidates/{market.lower()}.json" for market in MARKETS],
             "Invalid ordered regional source list")
    parallel = manifest["parallel_learning"]
    _require(isinstance(parallel, dict) and set(parallel) == {"shards", "projection"}
             and parallel["projection"] == PROJECTION, "Invalid parallel source declaration")
    shards = parallel["shards"]
    required_shards = [f"parallel-learning/{shard}.json" for shard in REQUIRED_SHARDS]
    optional_shards = [f"parallel-learning/{shard}.json" for shard in OPTIONAL_SHARDS]
    _require(shards in (required_shards, required_shards + optional_shards), "Invalid ordered parallel shard list")
    references = _json_names(manifest["references"], "references", required=False)
    _require(not optional_shards[0] in shards or "references/kr-menu-800.json" in references,
             "Missing KFPI reference for label evidence")

    declared = [*FIXED_PATHS.values(), TOPOLOGY, *FRAGMENTS, LABELS, *drafts, *regional,
                *shards, PROJECTION, *references]
    _require(len(declared) == len(set(declared)), "Duplicate authoring source path")
    paths = {name: _source(root, name) for name in declared}
    # A new or renamed file must be declared deliberately. This avoids a
    # glob silently admitting or losing a source and rejects symlinked dirs.
    actual = set()
    for path in root.rglob("*"):
        _require(not path.is_symlink(), "Symlink inside food authoring authority")
        if path.is_file():
            actual.add(path.relative_to(root).as_posix())
        else:
            _require(path.is_dir(), "Unsupported entry inside food authoring authority")
    _require(actual == set(declared) | {"manifest.json"}, "Undeclared or missing food authoring source")
    raw = {name: path.read_bytes() for name, path in paths.items()}
    source_hashes = {name: sha256(data).hexdigest() for name, data in sorted({**raw, "manifest.json": manifest_bytes}.items())}
    source_digest = sha256(json.dumps(source_hashes, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    objects = {key: _object(raw[relative], relative) for key, relative in FIXED_PATHS.items()}
    _require(objects["core"].get("status") == "search_only" and objects["crosswalk"].get("status") == "approved",
             "Invalid core or crosswalk authoring status")
    return AuthoringInputs(
        root=root, manifest=manifest, status=manifest["status"], **objects,
        **{key + "_path": paths[relative] for key, relative in FIXED_PATHS.items()},
        topology_path=paths[TOPOLOGY], fragment_paths=tuple(paths[name] for name in FRAGMENTS),
        labels_path=paths[LABELS], draft_paths=tuple(paths[name] for name in drafts),
        regional_paths=tuple(paths[name] for name in regional), shard_paths=tuple(paths[name] for name in shards),
        projection_path=paths[PROJECTION], reference_paths=tuple(paths[name] for name in references),
        source_hashes=source_hashes, source_digest=source_digest,
    )
