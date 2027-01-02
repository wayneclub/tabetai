"""Compile one immutable local food database from the declared authoring inputs.

No installed food data is an input. A different SQLite producer may generate a
different page layout; the exact issued SHA and the ordered SQL semantic digest
identify those two distinct properties of a release.
"""
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from food_authoring_registry import MARKETS, load_authoring
from food_identity_registry import generate_identity_registry
from food_reference_examples import project_reference_examples
from build_regional_candidate_corpus import load_regional_ledgers, validate_profile_evidence
from sync_food_names import compile_category_names, compile_names
from tabetai.knowledge.db_schema import (APPLICATION_ID, CONTEXT_NAMES, MAX_PAYLOAD_BYTES, META_KEYS,
                                         SUPPORTED_SCHEMA_VERSIONS, schema_sql, tables_for_schema, counts_for_schema, parse_manifest, semantic_hash)
from tabetai.storage.food_knowledge import decode, validate_search_pack
from tabetai.storage.food_index import normalize

DB_PATH = "src/tabetai/knowledge/food.db"
MANIFEST_PATH = "src/tabetai/knowledge/food-manifest.json"
WORKER_PATH = "infra/learn/food_db_projection.mjs"
OUTPUT_PATHS = tuple(sorted((DB_PATH, MANIFEST_PATH, WORKER_PATH)))
MAX_DB_BYTES = 8 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
_HASH = re.compile(r"[0-9a-f]{64}")
_UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z")
_MAX_INT = 2**53 - 1
_CHECKS = set("beef pork chicken poultry lamb fish shellfish shrimp crab crustacean seafood wheat gluten barley rye buckwheat milk egg soy sesame peanut nuts alliums alcohol raw honey mustard caffeine sugar meat".split())


def _compact(value):
    # Source order of row keys, arrays and records is part of the projection.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _canonical(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def _require(condition, message):
    if not condition:
        raise ValueError("Invalid food database: " + message)


def _int(value):
    return type(value) is int and 0 < value <= _MAX_INT


def _str(value, limit):
    return type(value) is str and 0 < len(value) <= limit and value.isprintable()


def _release(inputs, channel, sequence, built_at):
    authored = inputs.release
    _require(set(authored) == {"schema_version", "sequence", "channel", "built_at"}
             and authored["schema_version"] in SUPPORTED_SCHEMA_VERSIONS and authored["channel"] == "bundled",
             "authoring release metadata")
    selected = authored["channel"] if channel is None else channel
    number = authored["sequence"] if sequence is None else sequence
    clock = authored["built_at"] if built_at is None else built_at
    _require(selected in ("bundled", "local_preview") and _int(number)
             and _int(authored["sequence"]) and number >= authored["sequence"], "sequence/channel")
    _require(type(clock) is str and _UTC.fullmatch(clock) is not None, "build time")
    selected_time = datetime.fromisoformat(clock.replace("Z", "+00:00"))
    _require(type(authored["built_at"]) is str and _UTC.fullmatch(authored["built_at"]) is not None,
             "authoring build time")
    _require(selected_time >= datetime.fromisoformat(authored["built_at"].replace("Z", "+00:00")),
             "preview time before authored release")
    _require(selected != "bundled" or (number == authored["sequence"] and clock == authored["built_at"]),
             "bundled revision must be authored")
    return {"schema_version": authored["schema_version"], "channel": selected, "sequence": number,
            "revision": inputs.core["revision"], "authoring_revision": "sha256:" + inputs.source_digest,
            "built_at": clock}


def _validate_inputs(inputs):
    """Search-only structure and references, independent of installed BUNDLED."""
    pack = inputs.core
    validate_search_pack(pack)
    entities, markets, profiles = pack["entities"], pack["markets"], inputs.profiles
    _require(_int(pack["revision"]) and entities and set(markets) == set(MARKETS), "vocabulary/market coverage")
    indexed = {}
    for key, row in entities.items():
        _require(re.fullmatch("[a-z][a-z0-9_]{0,63}", key) and "en" in row["labels"], "core identity")
        for language in row["labels"]:
            _require(re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", language), "core locale")
        for word in (key, *row["labels"].values(), *row["aliases"]):
            _require(_str(word, 100) and indexed.setdefault(normalize(word), key) == key, "ambiguous core alias")
    seen = set()
    def visit(key, path):
        _require(key in entities and key not in path and len(path) < 32, "core parent graph")
        if key not in seen:
            for parent in entities[key]["parents"]:
                visit(parent, path | {key})
            seen.add(key)
    for key in entities:
        visit(key, set())
    _require(type(profiles) is dict and set(profiles) <= entities.keys(), "profile identity")
    for market, config in markets.items():
        _require(set(config["picks"]) <= profiles.keys(), "missing pick profile")
        _require(all(_str(city, 250) and set(ids) <= set(config["picks"])
                     for city, ids in config["cities"].items()), "city picks")
        _require(all(_str(word, 250) and normalize(word) == word and key in entities and word not in entities
                     for word, key in config["defaults"].items()), "market default")
        query_ids = {}
        for key, rule in config.get("queries", {}).items():
            _require(re.fullmatch("[a-z][a-z0-9_]{0,63}", key)
                     and (rule.get("word") or key in entities), "market query identity")
            labels = entities.get(key, {}).get("labels", {})
            word = rule.get("word") or labels.get(config["language"]) or labels.get(config["language"].split("-")[0]) or labels.get("en")
            for term in (key, word, *rule.get("aliases", ())):
                _require(_str(term, 250) and query_ids.setdefault(normalize(term), key) == key,
                         "ambiguous market query")
    required = {"market", "ingredients", "method", "flavor", "check"}
    for row in profiles.values():
        _require(type(row) is dict and set(row) in (required, required | {"check_scope"})
                 and row.get("check_scope", "example_only") == "example_only" and row["market"] in markets,
                 "profile scope")
        for key in ("method", "flavor"):
            _require(_str(row[key], 1000), "profile text")
        for key in ("ingredients", "check"):
            _require(type(row[key]) is list and 0 < len(row[key]) <= 100
                     and all(_str(word, 250) for word in row[key]), "profile list")
        _require(set(row["check"]) <= _CHECKS, "unknown restriction concern")
    validate_profile_evidence(load_regional_ledgers(inputs), profiles)
    for key, parts in inputs.categories.items():
        _require(_str(key, 100) and type(parts) is list and len(parts) == 2 and all(
            type(values) is list and values and all(_str(x, 250) for x in values)
            and len(values) == len(set(values)) for values in parts), "category traits")


def _source_bytes(inputs, path):
    raw = path.read_bytes()
    _require(sha256(raw).hexdigest() == inputs.source_hashes[path.relative_to(inputs.root).as_posix()],
             "authoring input changed")
    return raw


def _japan_topic_names(graph):
    """Mirror the former runtime topic labels, not the raw editorial graph."""
    found = {}
    for node in graph.get("nodes") or []:
        if node.get("type") not in ("dish", "ingredient"):
            continue
        labels = node.get("label") or {}
        japanese = str(labels.get("ja") or "").strip()
        if not japanese or japanese in {"屋台", "居酒屋", "ファミリーレストラン"}:
            continue
        shown = {"zh-TW": str(labels.get("zh-TW") or japanese),
                 "en": str(labels.get("en") or japanese),
                 "ko": str(labels.get("ko") or labels.get("en") or japanese)}
        for spelling in (japanese, *labels.values()):
            word = str(spelling or "").strip()
            if word:
                # As before, first authored node wins for duplicate spellings.
                found.setdefault(word.casefold(), [japanese, shown])
    return found


def _contexts(checkout, inputs, names):
    category_names = compile_category_names(checkout, names, inputs=inputs)
    result = {"categories": inputs.categories,
              "category_names": dict(sorted(category_names.items())),
              "japan_topic_names": _japan_topic_names(decode(_source_bytes(inputs, inputs.topology_path).decode("utf-8")))}
    fragments = {"FOOD-KNOWLEDGE.md": "japan_knowledge_md", "FOOD-TOPOLOGY.md": "japan_topology_md"}
    for path in inputs.fragment_paths:
        result[fragments[path.name]] = _source_bytes(inputs, path).decode("utf-8")
    for key, value in inputs.context.items():
        result[key.removesuffix(".json").replace("-", "_")] = value
    _require(set(result) == CONTEXT_NAMES and all(
        0 < len(_compact(value).encode("utf-8")) <= MAX_PAYLOAD_BYTES for value in result.values()),
        "context names/byte limits")
    return result


def _write_db(path, inputs, registry, names, contexts, release):
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA page_size=4096")
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute(f"PRAGMA application_id={APPLICATION_ID}")
        version = release["schema_version"]
        db.execute(f"PRAGMA user_version={version}")
        db.executescript(schema_sql(version))
        db.executemany("INSERT INTO entity VALUES(?,?,?,?)", registry["entity_rows"])
        db.executemany("INSERT INTO ref VALUES(?,?,?,?,?,?)", [
            (pk, key, canonical_pk, tier, _compact(payload), ordinal)
            for pk, key, canonical_pk, tier, payload, ordinal in registry["ref_rows"]])
        db.executemany("INSERT INTO lookup VALUES(?,?,?)", registry["lookup_rows"])
        db.executemany("INSERT INTO relation VALUES(?,?,?)", [
            (core_pk, old_ref_pk, _compact(payload)) for core_pk, old_ref_pk, payload in registry["relation_rows"]])
        db.executemany("INSERT INTO menu VALUES(?,?,?)", registry["menu_rows"])
        db.executemany("INSERT INTO market VALUES(?,?,?)",
                       [(k, i, _compact(v)) for i, (k, v) in enumerate(inputs.core["markets"].items())])
        core_keys = {key: pk for pk, key, tier, _ in registry["entity_rows"] if tier == "search_only"}
        db.executemany("INSERT INTO profile VALUES(?,?,?,?)",
                       [(core_keys[k], v["market"], _compact(v), i) for i, (k, v) in enumerate(inputs.profiles.items())])
        db.executemany("INSERT INTO context VALUES(?,?)",
                       [(k, _compact(v)) for k, v in sorted(contexts.items())])
        if version == 3:
            from tabetai.knowledge.claims import project_ledgers, insert_projection
            ledgers = [decode(_source_bytes(inputs, source).decode("utf-8")) for source in inputs.reviewed_paths]
            refs = {key: canonical_pk for _, key, canonical_pk, _, _, _ in registry["ref_rows"]}
            insert_projection(db, project_ledgers(ledgers, refs, release["built_at"]))
        counts = {t: db.execute("SELECT count(*) FROM " + t).fetchone()[0] for t in tables_for_schema(version)}
        _require(all(count <= counts_for_schema(version)[table] for table, count in counts.items()), "row count limits")
        meta = {**release, "crosswalk_status": registry["crosswalk_status"],
                "crosswalk_revision": registry["crosswalk_revision"],
                "crosswalk_approval_sha256": registry["crosswalk_approval_sha256"],
                "counts": counts}
        _require(set(meta) | {"semantic_sha256"} == META_KEYS, "meta keys")
        db.executemany("INSERT INTO meta VALUES(?,?)", [(k, _compact(v)) for k, v in sorted(meta.items())])
        semantic = semantic_hash(db)
        db.execute("INSERT INTO meta VALUES(?,?)", ("semantic_sha256", _compact(semantic)))
        db.commit()
        db.execute("VACUUM")
        _require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)] and
                 not db.execute("PRAGMA foreign_key_check").fetchall(), "SQLite integrity")
        _require(semantic_hash(db) == semantic, "semantic digest after VACUUM")
        if version == 3:
            from tabetai.knowledge.claims import validate_projection
            validate_projection(db, release["built_at"])
        # Validate lossless reconstruction of runtime content and original
        # order, including independently selected origin market examples.
        for tier, expected in (("search_only", inputs.core["entities"]), ("names_only", names["entities"])):
            rows = db.execute("SELECT id,payload FROM ref WHERE tier=? ORDER BY ordinal", (tier,))
            restored = {key: decode(payload) for key, payload in rows}
            _require(restored == expected and list(restored) == list(expected), "identity row roundtrip/order")
        restored_markets = {k: decode(v) for k, v in db.execute("SELECT id,config FROM market ORDER BY ordinal")}
        _require(restored_markets == inputs.core["markets"] and list(restored_markets) == list(inputs.core["markets"]),
                 "market row roundtrip/order")
        restored_profiles = {k: decode(v) for k, v in db.execute(
            "SELECT entity.id,profile.payload FROM profile JOIN entity ON entity.pk=profile.entity_pk ORDER BY profile.ordinal")}
        _require(restored_profiles == inputs.profiles and list(restored_profiles) == list(inputs.profiles),
                 "profile row roundtrip/order")
        restored_map = {k: decode(v) for k, v in db.execute(
            "SELECT entity.id,relation.payload FROM relation JOIN entity ON entity.pk=relation.core_pk")}
        _require(restored_map == inputs.crosswalk["foods"], "approved crosswalk roundtrip")
        _require({k: decode(v) for k, v in db.execute("SELECT name,payload FROM context")} == contexts,
                 "context row roundtrip")
        return semantic, counts
    finally:
        db.close()


def _worker_projection(manifest, core_ids, market_ids, profile_count):
    # Only metadata and the exact core IDs used by Learning's aggregate scan.
    # The entire SQLite data and recipe bodies are deliberately not embedded.
    projection = {"schema_version": manifest["schema_version"], "revision": manifest["revision"],
                  "authoring_revision": manifest["authoring_revision"], "sequence": manifest["sequence"],
                  "db_sha256": manifest["db"]["sha256"], "semantic_sha256": manifest["db"]["semantic_sha256"],
                  "market_order": list(market_ids), "core_ids": list(core_ids), "profile_count": profile_count}
    return ("// Generated by tools/food_db_compiler.py; do not edit.\n"
            "export default " + _compact(projection) + ";\n").encode("utf-8")


def compile_database(checkout=ROOT, *, channel=None, sequence=None, built_at=None, inputs=None):
    """Return three validated byte outputs; all SQL writes are to a temporary file."""
    checkout = Path(checkout).resolve()
    actual = load_authoring(checkout)
    if inputs is not None:
        _require(actual.root == inputs.root.resolve() and actual.source_digest == inputs.source_digest,
                 "authoring changed before compilation")
    inputs = actual
    _validate_inputs(inputs)
    release = _release(inputs, channel, sequence, built_at)
    # The previous installed lexical JSON was sorted recursively. Preserve that
    # precedence and the original per-locale label/alias ordering.
    names = decode(_canonical(compile_names(checkout, core_entities=inputs.core["entities"], inputs=inputs)).decode("utf-8"))
    registry = generate_identity_registry(inputs.core, names, inputs.crosswalk, source_digest=inputs.source_digest)
    contexts = _contexts(checkout, inputs, names)
    contexts.update(project_reference_examples(checkout, registry, inputs=inputs))
    if inputs.provisional_paths:
        from tabetai.knowledge.provisional import project_ledgers
        ledgers = [decode(_source_bytes(inputs, source).decode("utf-8")) for source in inputs.provisional_paths]
        regional = {row["market"]: row for row in (
            decode(_source_bytes(inputs, source).decode("utf-8")) for source in inputs.regional_paths)}
        entities = {pk: id_ for pk, id_, _, _ in registry["entity_rows"]}
        refs = {key: entities[canonical_pk] for _, key, canonical_pk, _, _, _ in registry["ref_rows"]}
        contexts.update(project_ledgers(ledgers, regional, refs, release["built_at"]))
    with TemporaryDirectory(prefix="tabetai-food-db-") as folder:
        path = Path(folder) / "food.db"
        try:
            semantic, counts = _write_db(path, inputs, registry, names, contexts, release)
        except sqlite3.Error as error:
            raise ValueError("Invalid generated food SQLite") from error
        raw = path.read_bytes()
        _require(0 < len(raw) <= MAX_DB_BYTES and set(Path(folder).iterdir()) == {path}, "DB size/sidecars")
    manifest = {**release, "db": {"size": len(raw), "sha256": sha256(raw).hexdigest(), "key": "food.db",
                                  "semantic_sha256": semantic}, "withdrawals": []}
    manifest_bytes = _canonical(manifest)
    parse_manifest(manifest_bytes)
    worker = _worker_projection(manifest, inputs.core["entities"], inputs.core["markets"], counts["profile"])
    _require(load_authoring(checkout).source_digest == inputs.source_digest, "authoring changed during compilation")
    return {DB_PATH: raw, MANIFEST_PATH: manifest_bytes, WORKER_PATH: worker}


def _safe_bytes(root, key, cap):
    directory = None
    try:
        # Pin each parent and file descriptor without following symlinks;
        # never read an arbitrary target reached through a replaced path.
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        directory = os.open(root, flags)
        parts = Path(key).parts
        for part in parts[:-1]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        info = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= cap:
            return None
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(parts[-1], flags, dir_fd=directory), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                    or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino)):
                return None
            raw = stream.read(cap + 1)
            return raw if len(raw) == info.st_size else None
    except OSError:
        return None
    finally:
        if directory is not None:
            os.close(directory)


def _manifest_matches(raw, expected, db_bytes):
    if raw is None or db_bytes is None:
        return False
    try:
        actual = parse_manifest(raw)
        descriptor = actual["db"]
        # Across SQLite producer versions, the page layout may differ. Exact
        # issued bytes must still be independently hash/size-pinned, and all
        # other manifest fields must match the planned semantic release.
        updated = {**expected, "db": {**expected["db"], "size": len(db_bytes),
                                     "sha256": sha256(db_bytes).hexdigest()}}
        return raw == _canonical(actual) == _canonical(updated) and descriptor["sha256"] == sha256(db_bytes).hexdigest()
    except (KeyError, TypeError, ValueError, UnicodeError):
        return False


def _verify_db_semantics(raw, expected_digest, version):
    try:
        with TemporaryDirectory(prefix="tabetai-food-db-check-") as folder:
            path = Path(folder) / "food.db"
            path.write_bytes(raw)
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA query_only=ON")
                expected = sqlite3.connect(":memory:")
                try:
                    expected.executescript(schema_sql(version))
                    query = "SELECT type,name,tbl_name,sql FROM sqlite_schema WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY type,name"
                    if db.execute(query).fetchall() != expected.execute(query).fetchall():
                        return False
                finally:
                    expected.close()
                return (db.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
                        and db.execute("PRAGMA user_version").fetchone()[0] == version
                        and db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                        and not db.execute("PRAGMA foreign_key_check").fetchall()
                        and semantic_hash(db) == expected_digest
                        and decode(db.execute("SELECT value FROM meta WHERE key='semantic_sha256'").fetchone()[0]) == expected_digest)
    except (OSError, sqlite3.Error, ValueError, TypeError):
        return False


def check_database(checkout=ROOT, planned=None):
    """Return mismatches without modifying any generated or authoring file."""
    root = Path(checkout).resolve()
    planned = compile_database(root) if planned is None else planned
    _require(type(planned) is dict and set(planned) == set(OUTPUT_PATHS)
             and all(type(v) is bytes and v for v in planned.values()), "output allowlist")
    existing = {DB_PATH: _safe_bytes(root, DB_PATH, MAX_DB_BYTES),
                MANIFEST_PATH: _safe_bytes(root, MANIFEST_PATH, MAX_MANIFEST_BYTES),
                WORKER_PATH: _safe_bytes(root, WORKER_PATH, MAX_MANIFEST_BYTES)}
    expected = decode(planned[MANIFEST_PATH].decode("utf-8"))
    db, manifest = existing[DB_PATH], existing[MANIFEST_PATH]
    drift = set()
    if db != planned[DB_PATH] and (db is None or not _verify_db_semantics(db, expected["db"]["semantic_sha256"], expected["schema_version"])):
        drift.add(DB_PATH)
    if not _manifest_matches(manifest, expected, db):
        drift.add(MANIFEST_PATH)
        # A byte edit without a matching issued descriptor is not an accepted
        # alternate producer layout, even if SQL rows happen to be readable.
        if db != planned[DB_PATH]:
            drift.add(DB_PATH)
    expected_worker = planned[WORKER_PATH]
    if not drift and db != planned[DB_PATH]:
        expected_worker = expected_worker.replace(expected["db"]["sha256"].encode(), sha256(db).hexdigest().encode(), 1)
    if existing[WORKER_PATH] != expected_worker:
        drift.add(WORKER_PATH)
    return sorted(drift)
