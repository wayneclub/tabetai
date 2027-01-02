"""Read-only, release-pinned food knowledge catalog over a single SQLite DB.

Importing this module does not read any food files. A bundled catalog is
created on demand; each thread uses its own read-only connection. Explicit
local previews are validated byte snapshots, never an installed/public update.
"""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import os
import re
import sqlite3
import stat
import threading
from urllib.parse import quote

from tabetai.knowledge.db_schema import (
    APPLICATION_ID, APPROVED_CROSSWALK_SHA256, CONTEXT_NAMES, MARKETS, MAX_DB_BYTES,
    MAX_MANIFEST_BYTES, META_KEYS, SCHEMA_VERSION, CatalogError,
    canonical_bytes, decode_json, fold, hash_ok, normalize, parse_manifest,
    positive, require, semantic_hash, REFERENCE_CONTEXT_PREFIX,
    MAX_REFERENCE_CONTEXTS, PROVISIONAL_CONTEXT_PREFIX, schema_sql, tables_for_schema, counts_for_schema,
)

from tabetai.knowledge.reference_examples import MAX_EXAMPLES_PER_ID, nfc, validate_row

ROOT = Path(__file__).resolve().parent
MANIFEST_FILENAME = "food-manifest.json"
DB_FILENAME = "food.db"
_SEARCH = "search_only"
_LEXICAL = "names_only"
_LOCALE = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*\Z")
_CORE_ID = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
_REF_ID = re.compile(r"[a-z][a-z0-9_]*:[a-z0-9][a-z0-9_.:-]{0,159}\Z")
_LOOKUP_SQL = """SELECT r.id,e.id,r.tier,r.payload,r.ordinal
    FROM lookup AS l CROSS JOIN ref AS r ON r.pk=l.ref_pk
    CROSS JOIN entity AS e ON e.pk=r.canonical_pk
    WHERE l.form=? AND (l.flags & ?)<>0 ORDER BY r.tier,r.ordinal"""
_REF_SELECT = """SELECT r.id,e.id,r.tier,r.payload,r.ordinal
    FROM ref AS r JOIN entity AS e ON e.pk=r.canonical_pk"""


def _file_version(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            info.st_mode, info.st_nlink)


def _safe_regular(info):
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def read_release_file(root, name, limit):
    """Return exact bytes and file identity; never follow a release symlink."""
    require(name in (MANIFEST_FILENAME, DB_FILENAME), "invalid release filename")
    path = Path(root).absolute()
    try:
        parent = path.lstat()
        require(stat.S_ISDIR(parent.st_mode), "unsafe release directory")
        file = path / name
        before = file.lstat()
        require(_safe_regular(before) and 0 < before.st_size <= limit, "unsafe release file")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(file, flags), "rb") as handle:
            opened = os.fstat(handle.fileno())
            require(_safe_regular(opened) and _file_version(opened) == _file_version(before),
                    "release file changed")
            raw = handle.read(limit + 1)
            after = os.fstat(handle.fileno())
        require(len(raw) == before.st_size and len(raw) <= limit
                and _file_version(after) == _file_version(before)
                and _file_version(file.lstat()) == _file_version(before)
                and (path.lstat().st_dev, path.lstat().st_ino) == (parent.st_dev, parent.st_ino),
                "release file changed")
        return raw, _file_version(before)
    except OSError as error:
        raise CatalogError("release file unavailable") from error


def verify_db_bytes(manifest, raw):
    descriptor = manifest["db"]
    require(type(raw) is bytes and len(raw) == descriptor["size"] <= MAX_DB_BYTES
            and sha256(raw).hexdigest() == descriptor["sha256"], "database hash or size mismatch")
    require(descriptor["sha256"] not in manifest["withdrawals"], "database withdrawn")
    require(len(raw) >= 100 and raw[:16] == b"SQLite format 3\0", "invalid database header")
    page_size = int.from_bytes(raw[16:18], "big")
    page_size = 65536 if page_size == 1 else page_size
    require(512 <= page_size <= 65536 and page_size & (page_size - 1) == 0
            and raw[18:20] == b"\x01\x01" and len(raw) % page_size == 0
            and int.from_bytes(raw[28:32], "big") == len(raw) // page_size,
            "database layout or journal mode")


@lru_cache(maxsize=2)
def _expected_schema(version=SCHEMA_VERSION):
    db = sqlite3.connect(":memory:")
    try:
        db.executescript(schema_sql(version))
        return tuple(db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema "
                                "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"))
    finally:
        db.close()


def _configure(db):
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA query_only=ON")
    require(db.execute("PRAGMA trusted_schema").fetchone() == (0,)
            and db.execute("PRAGMA query_only").fetchone() == (1,), "safe SQLite pragmas unavailable")
    if hasattr(db, "enable_load_extension"):
        try:
            db.enable_load_extension(False)
        except sqlite3.NotSupportedError:
            pass  # Built without loading extensions.


def _authorizer(action, arg1, arg2, database, source):
    # Our library issues fixed SELECT queries only. Even a caller who has
    # an internal connection cannot attach, create, execute writes or load
    # an extension. Trusted schema and exact ddl are separate gates.
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").casefold() != "load_extension":
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _metadata(db, manifest):
    version = manifest["schema_version"]
    tables, limits = tables_for_schema(version), counts_for_schema(version)
    require(db.execute("PRAGMA application_id").fetchone() == (APPLICATION_ID,)
            and db.execute("PRAGMA user_version").fetchone() == (version,),
            "database schema identity")
    schema = tuple(db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema "
                              "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"))
    require(schema == _expected_schema(version), "unexpected database schema")
    rows = list(db.execute("SELECT key,value FROM meta ORDER BY key LIMIT 100"))
    require(len(rows) == len(META_KEYS) and set(k for k, _ in rows) == META_KEYS, "database metadata fields")
    meta = {key: decode_json(value) for key, value in rows}
    # A publication sequence may advance while referencing exact, older
    # nonrevoked preview bytes. The DB's embedded sequence is its build
    # sequence; bundled installs still require exact equality.
    require(positive(meta["sequence"]) and
            (meta["sequence"] == manifest["sequence"] if manifest["channel"] == "bundled"
             else meta["sequence"] <= manifest["sequence"]), "database build sequence mismatch")
    require(all(type(meta[k]) is type(manifest[k]) and meta[k] == manifest[k] for k in
                ("schema_version", "channel", "revision", "authoring_revision", "built_at"))
            and meta["semantic_sha256"] == manifest["db"]["semantic_sha256"],
            "database metadata/manifest mismatch")
    require(meta["crosswalk_status"] == "approved" and positive(meta["crosswalk_revision"])
            and meta["crosswalk_approval_sha256"] == APPROVED_CROSSWALK_SHA256, "database crosswalk metadata")
    counts = meta["counts"]
    require(type(counts) is dict and set(counts) == set(tables)
            and all(type(n) is int and 0 <= n <= limits[k] for k, n in counts.items())
            and counts["market"] == len(MARKETS) and counts["context"] >= len(CONTEXT_NAMES)
            and counts["entity"] > 0 and counts["ref"] >= counts["entity"], "database count bounds")
    if version == 3:
        require(counts["review_receipt"] > 0 and counts["claim"] + counts["trend_snapshot"] > 0,
                "reviewed database has no accepted evidence")
    return meta


def _text(value, limit=4096):
    return type(value) is str and 0 < len(value) <= limit and value.isprintable()


def _strings(value, *, empty=True):
    return type(value) is list and (empty or bool(value)) and all(_text(v) for v in value)


def _locale_labels(row):
    labels = row.get("labels") if type(row) is dict else None
    return (type(labels) is dict and bool(labels)
            and all(type(k) is str and _LOCALE.fullmatch(k) and _text(v) for k, v in labels.items()))


def _payload(tier, raw):
    obj = decode_json(raw)
    if tier == _SEARCH:
        require(type(obj) is dict and set(obj) == {"labels", "aliases", "parents", "tags"}
                and _locale_labels(obj) and "en" in obj["labels"]
                and all(_strings(obj[k]) and len(set(obj[k])) == len(obj[k]) for k in ("aliases", "parents", "tags")),
                "invalid core entity payload")
    else:
        require(tier == _LEXICAL and type(obj) is dict and set(obj) == {"labels", "aliases"}
                and _locale_labels(obj) and type(obj["aliases"]) is dict
                and all(type(k) is str and _LOCALE.fullmatch(k) and _strings(v)
                        for k, v in obj["aliases"].items()), "invalid lexical payload")
    return obj


def _spellings(obj, tier):
    yield from obj["labels"].items()
    aliases = obj["aliases"]
    if tier == _SEARCH:
        yield from (("und", value) for value in aliases)
    else:
        for locale, names in aliases.items():
            yield from ((locale, value) for value in names)


def _profile(raw, market):
    obj = decode_json(raw)
    require(type(obj) is dict and set(obj) in ({"market", "ingredients", "method", "flavor", "check"},
                                               {"market", "ingredients", "method", "flavor", "check", "check_scope"})
            and obj["market"] == market and market in MARKETS and _strings(obj["ingredients"], empty=False)
            and _strings(obj["check"], empty=False) and _text(obj["method"]) and _text(obj["flavor"])
            and ("check_scope" not in obj or obj["check_scope"] == "example_only"), "invalid profile payload")
    return obj


def _market(raw):
    obj = decode_json(raw)
    require(type(obj) is dict and {"language", "picks", "cities", "defaults"} <= set(obj)
            <= {"language", "picks", "cities", "defaults", "queries"}
            and type(obj["language"]) is str and _LOCALE.fullmatch(obj["language"])
            and _strings(obj["picks"], empty=False) and len(set(obj["picks"])) == len(obj["picks"])
            and type(obj["cities"]) is dict and type(obj["defaults"]) is dict
            and all(_text(k) and _strings(v, empty=False) for k, v in obj["cities"].items())
            and all(_text(k) and _text(v) for k, v in obj["defaults"].items())
            and ("queries" not in obj or type(obj["queries"]) is dict), "invalid market payload")
    for key, rule in obj.get("queries", {}).items():
        require(type(key) is str and _CORE_ID.fullmatch(key)
                and type(rule) is dict and set(rule) <= {"word", "aliases"}
                and ("word" not in rule or (_text(rule["word"]) and bool(normalize(rule["word"]))))
                and ("aliases" not in rule or (_strings(rule["aliases"])
                                                and all(normalize(word) for word in rule["aliases"]))),
                "invalid nested market query")
    return obj


def _relation(raw):
    obj = decode_json(raw)
    require(type(obj) is dict and {"old", "relation"} <= set(obj) <= {"old", "relation", "note", "different"}
            and obj["relation"] in ("same", "narrower", "broader", "related", "none")
            and (obj["old"] is None if obj["relation"] == "none" else _text(obj["old"])),
            "invalid relation payload")
    return obj


def _ordinals(values, label):
    require(sorted(values) == list(range(len(values))), "invalid " + label + " order")


def _validate_preview(db, meta):
    """Independent bounded semantic validation before accepting a preview.

    Packaged bytes are built and integrity-checked by the compiler; their
    pinned file digest protects that exact result. External preview bytes
    have no such prior validation and need the complete structural gate.
    """
    require(db.execute("PRAGMA integrity_check(1)").fetchall() == [("ok",)]
            and db.execute("PRAGMA foreign_key_check").fetchone() is None, "SQLite integrity check failed")
    for table in tables_for_schema(meta["schema_version"]):
        require(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == meta["counts"][table],
                "database row count mismatch")
    require(semantic_hash(db) == meta["semantic_sha256"], "database semantic digest mismatch")
    entities = {pk: (id_, tier, order) for pk, id_, tier, order in db.execute(
        "SELECT pk,id,tier,ordinal FROM entity")}
    refs = {}
    ref_orders = {}
    rows_by_id = {}
    lookup = {}
    canonical_by_form = {}
    locale_forms = {}
    search_ids = {}
    orders = {_SEARCH: [], _LEXICAL: []}
    for pk, id_, canonical, tier, raw, order in db.execute("SELECT * FROM ref"):
        require(tier in orders and canonical in entities and positive(pk)
                and type(order) is int and order >= 0
                and type(id_) is str and (_CORE_ID if tier == _SEARCH else _REF_ID).fullmatch(id_),
                "invalid reference row")
        obj = _payload(tier, raw)
        orders[tier].append(order)
        refs[pk] = (id_, canonical, tier, obj)
        ref_orders[pk] = order
        rows_by_id[id_] = pk
        if tier == _SEARCH:
            require(entities[canonical] == (id_, _SEARCH, order), "invalid core canonical identity")
            search_ids[id_] = canonical
        for locale, value in _spellings(obj, tier):
            n, f = normalize(value), fold(value)
            require(bool(n) and bool(f), "empty lookup form")
            lookup[n, pk] = lookup.get((n, pk), 0) | 1
            lookup[f, pk] = lookup.get((f, pk), 0) | 2
            for form in (n, f):
                canonical_by_form.setdefault(form, set()).add(canonical)
            locale_forms.setdefault((locale, n), set()).add(canonical)
    for tier, sequence in orders.items():
        _ordinals(sequence, tier)
    crosswalk = {}
    merged = {}
    seen_core = set()
    for core_pk, old_ref_pk, raw in db.execute("SELECT * FROM relation"):
        require(core_pk in entities and entities[core_pk][1] == _SEARCH and core_pk not in seen_core,
                "invalid crosswalk subject")
        seen_core.add(core_pk)
        obj = _relation(raw)
        require(old_ref_pk == rows_by_id.get(obj["old"]) and
                (old_ref_pk is None if obj["old"] is None else old_ref_pk is not None and refs[old_ref_pk][2] == _LEXICAL),
                "crosswalk target mismatch")
        different = obj.get("different", {})
        require(type(different) in (dict, list) and obj["old"] not in different
                and all(type(id_) is str and id_ in rows_by_id
                        and refs[rows_by_id[id_]][2] == _LEXICAL
                        and refs[rows_by_id[id_]][1] != core_pk for id_ in different),
                "different identity reference mismatch")
        if obj["relation"] == "same":
            require(old_ref_pk not in merged and refs[old_ref_pk][1] == core_pk, "false same-identity relation")
            merged[old_ref_pk] = core_pk
        elif old_ref_pk is not None:
            require(refs[old_ref_pk][1] != core_pk, "non-same identity relation merged")
        crosswalk[entities[core_pk][0]] = obj
    require(seen_core == set(search_ids.values()), "incomplete crosswalk")
    approved = {"schema_version": 1, "status": meta["crosswalk_status"],
                "vocabulary_revision": meta["crosswalk_revision"], "foods": crosswalk}
    require(sha256(canonical_bytes(approved)).hexdigest() == meta["crosswalk_approval_sha256"]
            == APPROVED_CROSSWALK_SHA256, "crosswalk approval digest mismatch")
    expected_entities = set(search_ids.values())
    for pk, (id_, canonical, tier, _) in refs.items():
        if tier == _LEXICAL and pk not in merged:
            require(entities[canonical] == (id_, _LEXICAL, ref_orders[pk]),
                    "false lexical canonical identity or order")
            expected_entities.add(canonical)
    require(expected_entities == set(entities), "unreferenced canonical entity")
    require(dict(((form, ref_pk), flags) for form, ref_pk, flags in db.execute("SELECT * FROM lookup")) == lookup,
            "lookup index does not match labels")
    menu = {}
    for _, (id_, canonical, tier, obj) in refs.items():
        if tier != _SEARCH:
            continue
        for locale, value in obj["labels"].items():
            n = normalize(value)
            hits = locale_forms.get((locale, n), set()) | locale_forms.get(("und", n), set())
            menu[canonical, locale] = int(locale != "und" and hits == {canonical})
        require(set(obj["parents"]) <= set(search_ids), "dangling core parent")
    require(dict(((pk, locale), eligible) for pk, locale, eligible in db.execute("SELECT * FROM menu")) == menu,
            "menu label eligibility mismatch")
    # Core alias uniqueness & graph cycles are independently checked here
    # before the domain Vocabulary consumes these records.
    by_key = {id_: refs[rows_by_id[id_]][3] for id_ in search_ids}
    alias = {}
    done = set()
    def visit(key, path):
        require(key not in path and len(path) < 32, "invalid core parent graph")
        if key not in done:
            for parent in by_key[key]["parents"]:
                visit(parent, path | {key})
            done.add(key)
    for key, obj in by_key.items():
        for text in (key, *obj["labels"].values(), *obj["aliases"]):
            form = normalize(text)
            require(alias.setdefault(form, key) == key, "ambiguous core alias")
        visit(key, set())
    markets = {}
    market_order = []
    for market, order, raw in db.execute("SELECT * FROM market"):
        obj = _market(raw)
        require(market in MARKETS and set(obj["picks"]) <= set(search_ids)
                and all(city.strip() and set(picks) <= set(obj["picks"])
                        for city, picks in obj["cities"].items())
                and set(obj["defaults"].values()) <= set(search_ids), "market reference mismatch")
        require(all(word == normalize(word) and word not in search_ids for word in obj["defaults"]),
                "invalid market default")
        query_forms = {}
        # Match the runtime's query-label fallback without importing domain
        # code: a query-only ID needs an explicit word; a core ID can use
        # its destination-language label. Reject conflicting market aliases
        # before an untrusted preview can reach the Vocabulary constructor.
        for key, rule in obj.get("queries", {}).items():
            word = rule.get("word")
            if word is None:
                require(key in by_key, "missing market query word")
                labels = by_key[key]["labels"]
                language = obj["language"]
                word = labels.get(language) or labels.get(language.split("-")[0]) or labels["en"]
            for term in (key, word, *rule.get("aliases", ())):
                form = normalize(term)
                require(bool(form) and query_forms.setdefault(form, key) == key, "ambiguous nested market query")
        markets[market] = obj
        market_order.append(order)
    require(set(markets) == set(MARKETS), "market coverage")
    _ordinals(market_order, "market")
    profile_ids = set()
    profile_order = []
    for pk, market, raw, order in db.execute("SELECT * FROM profile"):
        require(pk in seen_core, "profile identity mismatch")
        _profile(raw, market)
        profile_ids.add(entities[pk][0])
        profile_order.append(order)
    _ordinals(profile_order, "profile")
    # Not every search pick requires a typical example; missing is explicit.
    contexts = {}
    for name, raw in db.execute("SELECT name,payload FROM context"):
        value = decode_json(raw)
        if name.startswith(REFERENCE_CONTEXT_PREFIX):
            entity_id = name.removeprefix(REFERENCE_CONTEXT_PREFIX)
            require(type(value) is list and 1 <= len(value) <= MAX_EXAMPLES_PER_ID, "reference examples count")
            for example in value:
                validate_row(example, runtime=True)
                ref = refs.get(rows_by_id.get(example["entity_id"]))
                require(ref is not None and entities[ref[1]][0] == entity_id, "reference example identity")
                spelling = example["source_name"]
                require(any(tag == example["source_locale"] and nfc(label) == spelling
                            for tag, label in _spellings(ref[3], ref[2])), "reference example exact label")
                for form in (normalize(spelling), fold(spelling)):
                    require(canonical_by_form.get(form) == {ref[1]},
                            "reference example ambiguous identity")
            require(len({r["row_sha256"] for r in value}) == len(value), "duplicate reference examples")
        elif name.startswith(PROVISIONAL_CONTEXT_PREFIX):
            from tabetai.knowledge.provisional import validate_payload
            canonical = {c[0]: entities[c[1]][0] for c in refs.values()}
            validate_payload(value, canonical, name.removeprefix(PROVISIONAL_CONTEXT_PREFIX), meta["built_at"])
        elif name in ("japan_knowledge_md", "japan_topology_md"):
            require(type(value) is str and bool(value), "Japan prose payload")
        elif name == "place_evidence":
            require(type(value) is list, "place evidence payload")
        elif name == "japan_topic_names":
            require(type(value) is dict and 0 < len(value) <= 5000
                    and all(_text(key) and type(row) is list and len(row) == 2 and _text(row[0])
                            and type(row[1]) is dict and set(row[1]) == {"zh-TW", "en", "ko"}
                            and all(_text(v) for v in row[1].values()) for key, row in value.items()),
                    "Japan topic names payload")
        else:
            require(type(value) is dict, "context payload")
        contexts[name] = value
    extra = set(contexts) - CONTEXT_NAMES
    references = {k for k in extra if k.startswith(REFERENCE_CONTEXT_PREFIX)}
    provisional = {k for k in extra if k.startswith(PROVISIONAL_CONTEXT_PREFIX)}
    require(CONTEXT_NAMES <= set(contexts) and len(references) <= MAX_REFERENCE_CONTEXTS
            and len(provisional) <= len(MARKETS) and references | provisional == extra, "context inventory mismatch")
    if meta["schema_version"] == 3:
        from tabetai.knowledge.claims import validate_projection
        validate_projection(db, meta["built_at"])


class KnowledgeCatalog:
    """A pinned release's lazy, immutable SQL read view.

    A bundled catalog reads an installed, digest-verified immutable file
    with mode=ro. A preview uses a bounded in-memory snapshot, so arbitrary
    local preview paths are never opened by SQLite directly.
    """

    def __init__(self, root: Path, *, expected_channel="bundled"):
        self._root = Path(root).absolute()
        raw, _ = read_release_file(self._root, MANIFEST_FILENAME, MAX_MANIFEST_BYTES)
        manifest = parse_manifest(raw)
        require(manifest["channel"] == expected_channel == "bundled", "release channel mismatch")
        data, version = read_release_file(self._root, DB_FILENAME, MAX_DB_BYTES)
        verify_db_bytes(manifest, data)
        trusted = self._root == ROOT.absolute()
        # Only the installed package location is an immutable trusted
        # source. Arbitrary caller-provided directories may self-label
        # 'bundled', but do not gain trusted menu or restriction semantics.
        self._init(raw, manifest, version if trusted else None,
                   None if trusted else data, None, not trusted, trusted)

    @classmethod
    def from_bytes(cls, manifest_raw, db_raw, *, expected_channel="local_preview",
                   authorize=None):
        manifest = parse_manifest(manifest_raw)
        require(manifest["channel"] == expected_channel, "release channel mismatch")
        verify_db_bytes(manifest, db_raw)
        self = cls.__new__(cls)
        self._root = None
        # Self-asserted channel metadata is not package identity. Always
        # validate externally supplied byte snapshots, even if the caller
        # requests a bundled channel for offline verification.
        self._init(manifest_raw, manifest, None, db_raw, authorize, True, False)
        # Validate before returning an explicit preview or accepting a cache pointer.
        self._connection()
        return self

    def _init(self, raw, manifest, version, data, authorize, verify_full, trusted):
        self._raw = raw
        self._manifest = manifest
        self._version = version
        self._bytes = data
        self._authorize = authorize
        self._verify_full = verify_full
        self._trusted_installed = trusted
        self._thread = threading.local()
        self._topics = None
        self._topics_lock = threading.Lock()
        self.schema_version = manifest["schema_version"]
        self.sequence = manifest["sequence"]
        self.revision = manifest["revision"]
        self.channel = manifest["channel"]
        self.authoring_revision = manifest["authoring_revision"]
        self.db_sha256 = manifest["db"]["sha256"]
        self.semantic_sha256 = manifest["db"]["semantic_sha256"]
        self.manifest_sha256 = sha256(raw).hexdigest()

    def _connection(self):
        if self._authorize is not None:
            self._authorize(self.db_sha256)
        existing = getattr(self._thread, "db", None)
        if existing is not None:
            return existing
        db = None
        try:
            if self._bytes is not None:
                db = sqlite3.connect(":memory:")
                require(hasattr(db, "deserialize"), "SQLite snapshot support unavailable")
                db.deserialize(self._bytes)
            else:
                path = self._root / DB_FILENAME
                _version = path.lstat()
                require(_safe_regular(_version) and _file_version(_version) == self._version,
                        "pinned bundled database changed")
                uri = "file:" + quote(path.as_posix(), safe="/") + "?mode=ro&immutable=1"
                db = sqlite3.connect(uri, uri=True)
                require(_file_version(path.lstat()) == self._version, "pinned bundled database changed")
            _configure(db)
            meta = _metadata(db, self._manifest)
            if self._verify_full:
                _validate_preview(db, meta)
            db.set_authorizer(_authorizer)
            self._thread.db = db
            self._thread.meta = meta
            return db
        except (sqlite3.Error, OSError, ValueError, TypeError, RecursionError, OverflowError) as error:
            if db is not None:
                db.close()
            if isinstance(error, CatalogError):
                raise
            raise CatalogError("knowledge database validation failed") from error

    def close(self):
        db = getattr(self._thread, "db", None)
        if db is not None:
            db.close()
            self._thread.db = None
            self._thread.meta = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def _rows(self, sql, values=()):
        try:
            return list(self._connection().execute(sql, values))
        except sqlite3.Error as error:
            raise CatalogError("knowledge database read failed") from error

    def _one(self, sql, values=()):
        try:
            return self._connection().execute(sql, values).fetchone()
        except sqlite3.Error as error:
            raise CatalogError("knowledge database read failed") from error

    @staticmethod
    def _ref(row):
        return {"id": row[0], "canonical_id": row[1], "tier": row[2],
                "payload": _payload(row[2], row[3]), "ordinal": row[4]}

    def lookup(self, text, *, folded=False, locale=None):
        if not isinstance(text, str) or not text or len(text) > 4096:
            return []
        form = fold(text) if folded else normalize(text)
        if not form:
            return []
        matches = [self._ref(row) for row in self._rows(_LOOKUP_SQL, (form, 2 if folded else 1))]
        if locale is not None:
            transform = fold if folded else normalize
            matches = [row for row in matches if any(
                language == locale and transform(label) == form
                for language, label in _spellings(row["payload"], row["tier"]))]
        return matches

    def refs(self, tier=None, kinds=None):
        if tier is not None and tier not in (_SEARCH, _LEXICAL):
            raise CatalogError("unknown reference tier")
        rows = (self._rows(_REF_SELECT + " ORDER BY r.tier,r.ordinal") if tier is None else
                self._rows(_REF_SELECT + " WHERE r.tier=? ORDER BY r.ordinal", (tier,)))
        return [self._ref(row) for row in rows
                if kinds is None or row[0].split(":", 1)[0] in kinds]

    def by_ref(self, id_):
        row = self._one(_REF_SELECT + " WHERE r.id=?", (id_,))
        return None if row is None else self._ref(row)

    def by_canonical(self, canonical_id):
        return [self._ref(row) for row in self._rows(
            _REF_SELECT + " WHERE e.id=? ORDER BY r.tier,r.ordinal", (canonical_id,))]

    def lexical_records(self):
        return {row["id"]: row["payload"] for row in self.refs(_LEXICAL)}

    def core_entities(self):
        return {row["id"]: row["payload"] for row in self.refs(_SEARCH)}

    def core(self):
        entities = self.core_entities()
        self._connection()
        meta = self._thread.meta
        crosswalk = {key: _relation(raw) for key, raw in self._rows(
            "SELECT e.id,r.payload FROM relation r JOIN entity e ON e.pk=r.core_pk ORDER BY e.ordinal")}
        origin = {key: market for key, market in self._rows(
            "SELECT e.id,p.market FROM profile p JOIN entity e ON e.pk=p.entity_pk ORDER BY p.ordinal")}
        menu = {"eligible": {}, "blocked": {}}
        for key, locale, eligible in self._rows(
                "SELECT e.id,m.locale,m.eligible FROM menu m JOIN entity e ON e.pk=m.core_pk ORDER BY e.ordinal,m.locale"):
            menu["eligible" if eligible and self.trusted_menu_labels else "blocked"].setdefault(key, []).append(locale)
        return {"schema_version": 2, "kind": "core", "revision": self.revision, "status": _SEARCH,
                "entities": entities, "entity_order": list(entities),
                "crosswalk": {"schema_version": 1, "status": meta["crosswalk_status"],
                              "vocabulary_revision": meta["crosswalk_revision"], "foods": crosswalk},
                "profile_origins": origin, "profile_order": list(origin), "menu": menu}

    @property
    def artifact_sequence(self):
        """Build sequence of the exact DB bytes, potentially older on rollback."""
        self._connection()
        return self._thread.meta["sequence"]

    @property
    def trusted_dietary_policy(self):
        return self._trusted_installed

    @property
    def trusted_reviewed_claims(self):
        return self.schema_version == 3 and self._trusted_installed

    @property
    def trusted_provisional_claims(self):
        return self._trusted_installed

    @property
    def trusted_menu_labels(self):
        return self._trusted_installed

    def menu_eligible(self, core_id, locale):
        if not self.trusted_menu_labels:
            return False
        row = self._one("SELECT m.eligible FROM menu m JOIN entity e ON e.pk=m.core_pk "
                        "WHERE e.id=? AND m.locale=?", (core_id, locale))
        return bool(row and row[0] == 1)

    def market_configs(self):
        return {key: _market(raw) for key, raw in self._rows("SELECT id,config FROM market ORDER BY ordinal")}

    def market_config(self, market):
        row = self._one("SELECT config FROM market WHERE id=?", (market,))
        return _market(row[0]) if row is not None else None

    def routing(self):
        rows = self.market_configs()
        return {"schema_version": 2, "kind": "routing", "markets": rows, "market_order": list(rows)}

    def profile(self, id_, requested_market=None):
        # The authored origin is authoritative, never the request locale or
        # market. Caller may mark a cross-market example explicitly.
        row = self._one("SELECT p.market,p.payload FROM entity e JOIN profile p ON p.entity_pk=e.pk "
                        "WHERE e.id=?", (id_,))
        return _profile(row[1], row[0]) if row is not None else None

    def profiles(self, market=None):
        select = "SELECT e.id,p.market,p.payload FROM profile p JOIN entity e ON e.pk=p.entity_pk"
        rows = self._rows(select + " ORDER BY p.ordinal") if market is None else self._rows(
            select + " WHERE p.market=? ORDER BY p.ordinal", (market,))
        return {id_: _profile(raw, origin) for id_, origin, raw in rows}

    def market(self, market):
        require(self.market_config(market) is not None, "unknown market")
        rows = self.profiles(market)
        return {"schema_version": 2, "kind": "market", "market": market, "scope": "typical_example",
                "dietary_status": "unverified", "profiles": rows, "profile_order": list(rows)}

    def context(self, name=None):
        if name is None:
            return {key: decode_json(raw) for key, raw in self._rows(
                "SELECT name,payload FROM context WHERE name NOT LIKE ? AND name NOT LIKE ? ORDER BY name",
                (REFERENCE_CONTEXT_PREFIX + "%", PROVISIONAL_CONTEXT_PREFIX + "%"))}
        require(name in CONTEXT_NAMES, "unknown context")
        row = self._one("SELECT payload FROM context WHERE name=?", (name,))
        require(row is not None, "missing context")
        return decode_json(row[0])

    def reference_examples(self, entity_id, term, market):
        """Only the installed bundle supplies selected references by exact attested name or typed ID."""
        if not self._trusted_installed:
            return []
        row = self._one("SELECT payload FROM context WHERE name=?", (REFERENCE_CONTEXT_PREFIX + entity_id,))
        if row is None:
            return []
        return [r for r in decode_json(row[0]) if r["market"] == market and
                (term == r["entity_id"] or nfc(term.strip()) == r["source_name"])]

    def claims(self, *, subject=None, predicate=None, object_id=None, market, as_of, limit=24):
        from tabetai.knowledge.claims import read_claims
        return read_claims(self, subject=subject, predicate=predicate, object_id=object_id,
                           market=market, as_of=as_of, limit=limit)

    def context_claims(self, market, as_of, *, predicates=("contextual_affinity", "seasonal_window"),
                       month=None, region_ids=(), year=None, limit=24):
        from tabetai.knowledge.claims import read_context_claims
        return read_context_claims(self, market, as_of, predicates=predicates, month=month,
                                   region_ids=region_ids, year=year, limit=limit)

    def provisional_context_claims(self, market, as_of, *, predicates=("contextual_affinity", "seasonal_window", "associated_with_place"),
                                   month=None, region_ids=(), year=None, limit=24):
        from tabetai.knowledge.provisional import read_context_claims
        return read_context_claims(self, market, as_of, predicates=predicates, month=month,
                                   region_ids=region_ids, year=year, limit=limit)

    def trends(self, market, as_of, *, region_id=None, limit=12):
        from tabetai.knowledge.claims import read_trends
        return read_trends(self, market, as_of, region_id=region_id, limit=limit)

    def categories(self):
        return self.context("categories")

    def category_names(self):
        return self.context("category_names")

    def dish_cuisines(self):
        return self.context("dish_cuisines")

    def place_evidence(self):
        return self.context("place_evidence")

    def situations(self):
        return self.context("food_situations")

    def trend_watch(self, market=None):
        data = self.context("food_watch")
        return data if market is None else data.get(market, {})

    def trend_feed(self, market):
        name = "food_trends_" + str(market).lower()
        return self.context(name) if name in CONTEXT_NAMES else {}

    def japan_knowledge(self):
        return self.context("japan_knowledge_md")

    def japan(self):
        return {"topic_names": self.context("japan_topic_names"),
                "knowledge_md": self.japan_knowledge(),
                "topology_md": self.context("japan_topology_md")}

    def topic_lookup(self, normalized_word):
        # The independently curated first-node Japanese spellings are
        # generated once by the compiler, with no raw graph edges loaded.
        self._connection()
        with self._topics_lock:
            if self._topics is None:
                self._topics = self.context("japan_topic_names")
            match = self._topics.get(normalized_word)
            return (match[0], dict(match[1])) if match else None


# functools.lru_cache alone allows simultaneous first misses to execute
# the constructor independently. Serialize that short local verification
# while leaving every thread's read-only SQL connection independent.
_BUNDLED_CATALOG_LOCK = threading.Lock()


@lru_cache(maxsize=1)
def _bundled_catalog_cached():
    return KnowledgeCatalog(ROOT)


def bundled_catalog():
    with _BUNDLED_CATALOG_LOCK:
        return _bundled_catalog_cached()


def _clear_bundled_catalog():
    with _BUNDLED_CATALOG_LOCK:
        _bundled_catalog_cached.cache_clear()


# Preserve the private developer/test cache controls; clearing cannot
# race a still-running constructor. Failed construction is not cached.
bundled_catalog.cache_clear = _clear_bundled_catalog
bundled_catalog.cache_info = _bundled_catalog_cached.cache_info
bundled_catalog.cache_parameters = _bundled_catalog_cached.cache_parameters
