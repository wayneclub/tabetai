"""Shared SQLite food-release storage contract, independent of domain/runtime.

The compiler and reader use the same literal schema and semantic digest.
The file SHA belongs in the external release descriptor; a database cannot
contain its own whole-file digest.  A semantic digest binds ordered SQL rows
including the original JSON payload bytes, not SQLite's page representation.
"""
from __future__ import annotations

from hashlib import sha256
import json
import re
import unicodedata
from datetime import datetime

SCHEMA_VERSION = 2  # Current bundled authoring default.
SUPPORTED_SCHEMA_VERSIONS = frozenset((2, 3))
APPLICATION_ID = 0x54424644  # TBFD
APPROVED_CROSSWALK_SHA256 = "6967889334f247b93874aea209abdc8515f0befd7f0340f6874376d99ff4c682"
MAX_DB_BYTES = 8 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
MAX_PAYLOAD_BYTES = 256 * 1024
MAX_CACHE_BYTES = 32 * 1024 * 1024
MARKETS = ("JP", "TW", "KR", "US", "HK", "SG", "TH", "FR", "GB", "AU", "IT", "ES", "CA", "CN")
META_KEYS = frozenset(("schema_version", "channel", "sequence", "revision", "authoring_revision",
                       "built_at", "crosswalk_status", "crosswalk_revision", "crosswalk_approval_sha256",
                       "semantic_sha256", "counts"))
CONTEXT_NAMES = frozenset(("categories", "category_names", "dish_cuisines", "food_situations",
                           "food_watch", "food_trends_jp", "food_trends_kr", "food_trends_tw",
                           "food_trends_us", "japan_topic_names", "japan_knowledge_md", "japan_topology_md",
                           "place_evidence"))

SCHEMA_SQL = """
CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE entity(pk INTEGER PRIMARY KEY,id TEXT NOT NULL UNIQUE,tier TEXT NOT NULL,ordinal INTEGER NOT NULL);
CREATE TABLE ref(pk INTEGER PRIMARY KEY,id TEXT NOT NULL UNIQUE,canonical_pk INTEGER NOT NULL REFERENCES entity(pk),tier TEXT NOT NULL,payload TEXT NOT NULL,ordinal INTEGER NOT NULL);
CREATE TABLE lookup(form TEXT NOT NULL,ref_pk INTEGER NOT NULL REFERENCES ref(pk),flags INTEGER NOT NULL CHECK(flags BETWEEN 1 AND 3),PRIMARY KEY(form,ref_pk)) WITHOUT ROWID;
CREATE TABLE relation(core_pk INTEGER PRIMARY KEY REFERENCES entity(pk),old_ref_pk INTEGER REFERENCES ref(pk),payload TEXT NOT NULL);
CREATE TABLE menu(core_pk INTEGER REFERENCES entity(pk),locale TEXT NOT NULL,eligible INTEGER CHECK(eligible IN(0,1)),PRIMARY KEY(core_pk,locale)) WITHOUT ROWID;
CREATE TABLE market(id TEXT PRIMARY KEY,ordinal INTEGER NOT NULL,config TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE profile(entity_pk INTEGER PRIMARY KEY REFERENCES entity(pk),market TEXT REFERENCES market(id),payload TEXT,ordinal INTEGER NOT NULL);
CREATE TABLE context(name TEXT PRIMARY KEY,payload TEXT NOT NULL) WITHOUT ROWID;
CREATE INDEX profile_market ON profile(market,ordinal);
CREATE INDEX ref_canonical ON ref(canonical_pk,ordinal);
CREATE INDEX ref_tier_order ON ref(tier,ordinal);
"""
TABLES = {
    "entity": "pk",
    "ref": "pk",
    "lookup": "form,ref_pk",
    "relation": "core_pk",
    "menu": "core_pk,locale",
    "market": "id",
    "profile": "entity_pk",
    "context": "name",
}
# V3 adds normalized projections without replacing v2 identity or routing.
# Authored payloads retain source spellings; query keys use canonical entity PKs.
V3_SCHEMA_SQL = """
CREATE TABLE review_receipt(id TEXT PRIMARY KEY NOT NULL,market TEXT NOT NULL REFERENCES market(id),reviewer TEXT NOT NULL,reviewed_at TEXT NOT NULL,payload TEXT NOT NULL);
CREATE TABLE source(id TEXT PRIMARY KEY NOT NULL,payload TEXT NOT NULL);
CREATE TABLE claim(id TEXT PRIMARY KEY NOT NULL,subject_pk INTEGER NOT NULL REFERENCES entity(pk),predicate TEXT NOT NULL,object_pk INTEGER REFERENCES entity(pk),market TEXT NOT NULL REFERENCES market(id),valid_from TEXT NOT NULL,valid_until TEXT NOT NULL,superseded_at TEXT,receipt_id TEXT NOT NULL REFERENCES review_receipt(id),payload TEXT NOT NULL);
CREATE TABLE claim_source(claim_id TEXT NOT NULL REFERENCES claim(id),source_id TEXT NOT NULL REFERENCES source(id),locator TEXT NOT NULL,PRIMARY KEY(claim_id,source_id,locator)) WITHOUT ROWID;
CREATE TABLE claim_scope(claim_id TEXT PRIMARY KEY REFERENCES claim(id),year INTEGER,months INTEGER NOT NULL CHECK(months BETWEEN 0 AND 4095),regions TEXT NOT NULL,conditions TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE context_link(market TEXT NOT NULL REFERENCES market(id),predicate TEXT NOT NULL,month INTEGER NOT NULL CHECK(month BETWEEN 0 AND 12),region_id TEXT NOT NULL,claim_id TEXT NOT NULL REFERENCES claim(id),seed_pk INTEGER NOT NULL REFERENCES entity(pk),PRIMARY KEY(market,predicate,month,region_id,claim_id)) WITHOUT ROWID;
CREATE TABLE trend_snapshot(id TEXT PRIMARY KEY NOT NULL,entity_pk INTEGER NOT NULL REFERENCES entity(pk),market TEXT NOT NULL REFERENCES market(id),region_id TEXT NOT NULL,metric TEXT NOT NULL,valid_from TEXT NOT NULL,expires_at TEXT NOT NULL,receipt_id TEXT NOT NULL REFERENCES review_receipt(id),payload TEXT NOT NULL);
CREATE TABLE trend_source(trend_id TEXT NOT NULL REFERENCES trend_snapshot(id),source_id TEXT NOT NULL REFERENCES source(id),locator TEXT NOT NULL,PRIMARY KEY(trend_id,source_id,locator)) WITHOUT ROWID;
CREATE INDEX claim_subject ON claim(subject_pk,market,predicate,id);
CREATE INDEX claim_object ON claim(object_pk,market,predicate,id);
CREATE INDEX claim_subject_order ON claim(subject_pk,market,id);
CREATE INDEX claim_object_order ON claim(object_pk,market,id);
CREATE INDEX trend_market ON trend_snapshot(market,region_id,valid_from,id);
"""
V3_TABLES = {
    "review_receipt": "id", "source": "id", "claim": "id", "claim_source": "claim_id,source_id,locator",
    "claim_scope": "claim_id", "context_link": "market,predicate,month,region_id,claim_id",
    "trend_snapshot": "id", "trend_source": "trend_id,source_id,locator",
}
V3_COUNT_LIMITS = {
    "review_receipt": 256, "source": 4000, "claim": 6000, "claim_source": 24000,
    "claim_scope": 6000, "context_link": 72000,
    "trend_snapshot": 2000, "trend_source": 8000,
}


def schema_sql(version):
    require(version in SUPPORTED_SCHEMA_VERSIONS, "unknown database schema")
    return SCHEMA_SQL + (V3_SCHEMA_SQL if version == 3 else "")


def tables_for_schema(version):
    require(version in SUPPORTED_SCHEMA_VERSIONS, "unknown database schema")
    return {**TABLES, **(V3_TABLES if version == 3 else {})}


def counts_for_schema(version):
    require(version in SUPPORTED_SCHEMA_VERSIONS, "unknown database schema")
    return {**COUNT_LIMITS, **(V3_COUNT_LIMITS if version == 3 else {})}


REFERENCE_CONTEXT_PREFIX = "reference_examples:"
PROVISIONAL_CONTEXT_PREFIX = "provisional_context:"
MAX_REFERENCE_CONTEXTS = 128

COUNT_LIMITS = {
    "entity": 20000, "ref": 20000, "lookup": 150000, "relation": 10000,
    "menu": 100000, "market": len(MARKETS), "profile": 10000, "context": len(CONTEXT_NAMES) + MAX_REFERENCE_CONTEXTS + len(MARKETS),
}
_HASH = re.compile("[0-9a-f]{64}\\Z")
_UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z\Z")
MAX_INTEGER = 2**53 - 1


class CatalogError(ValueError):
    """Unavailable, malformed or untrusted knowledge artifact."""


def require(condition, reason):
    if not condition:
        raise CatalogError(reason)


def hash_ok(value):
    return type(value) is str and _HASH.fullmatch(value) is not None


def positive(value):
    return type(value) is int and 0 < value <= MAX_INTEGER


def utc_ok(value):
    if type(value) is not str or _UTC.fullmatch(value) is None:
        return False
    try:
        datetime.fromisoformat(value[:-1] + "+00:00")
        return True
    except ValueError:
        return False


def canonical_bytes(value):
    try:
        return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                           allow_nan=False) + "\n").encode("utf-8")
    except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError) as error:
        raise CatalogError("noncanonical JSON") from error


def _unique(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result, "duplicate JSON key")
        result[k] = v
    return result


def _constant(_):
    raise CatalogError("nonfinite JSON number")


def decode_json(raw, limit=MAX_PAYLOAD_BYTES):
    try:
        if type(raw) is bytes:
            require(0 < len(raw) <= limit, "JSON byte limit")
            raw = raw.decode("utf-8")
        require(type(raw) is str and 0 < len(raw.encode("utf-8")) <= limit, "JSON byte limit")
        return json.loads(raw, object_pairs_hook=_unique, parse_constant=_constant)
    except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError) as error:
        if isinstance(error, CatalogError):
            raise
        raise CatalogError("invalid JSON payload") from error


def parse_manifest(raw):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_MANIFEST_BYTES, "manifest byte limit")
    obj = decode_json(raw, MAX_MANIFEST_BYTES)
    require(type(obj) is dict and set(obj) == {
        "schema_version", "channel", "sequence", "revision", "authoring_revision",
        "built_at", "db", "withdrawals"}, "manifest fields")
    require(raw == canonical_bytes(obj), "noncanonical manifest")
    require(type(obj["schema_version"]) is int and obj["schema_version"] in SUPPORTED_SCHEMA_VERSIONS,
            "manifest schema")
    require(obj["channel"] in ("bundled", "local_preview") and positive(obj["sequence"])
            and positive(obj["revision"]), "manifest version")
    rev = obj["authoring_revision"]
    require(type(rev) is str and rev.startswith("sha256:") and hash_ok(rev[7:]) and utc_ok(obj["built_at"]),
            "manifest provenance")
    db = obj["db"]
    require(type(db) is dict and set(db) == {"size", "sha256", "key", "semantic_sha256"},
            "database descriptor fields")
    require(db["key"] == "food.db" and positive(db["size"]) and db["size"] <= MAX_DB_BYTES
            and hash_ok(db["sha256"]) and hash_ok(db["semantic_sha256"]), "database descriptor")
    denies = obj["withdrawals"]
    require(type(denies) is list and len(denies) <= 1024 and all(hash_ok(d) for d in denies)
            and denies == sorted(set(denies)), "withdrawal descriptors")
    # A withdrawal-only/failing replacement manifest is valid trust evidence.
    return obj


def semantic_hash(db):
    """Digest exact table contents in fixed table/PK order; no self-hash."""
    hash_ = sha256()
    version = db.execute("PRAGMA user_version").fetchone()[0]
    for table, order in (("meta", "key"), *tables_for_schema(version).items()):
        hash_.update(canonical_bytes(["table", table]))
        if table == "meta":
            rows = db.execute("SELECT key,value FROM meta WHERE key<>'semantic_sha256' ORDER BY key")
        else:
            # table/order are literal trusted schema constants, never input.
            rows = db.execute(f"SELECT * FROM {table} ORDER BY {order}")
        for row in rows:
            hash_.update(canonical_bytes(list(row)))
    return hash_.hexdigest()


def normalize(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text).casefold()).strip()


_FORMS = str.maketrans(dict((
    "焼燒 鶏雞 鷄雞 塩鹽 麺麵 麪麵 巻卷 黒黑 団團 鉄鐵 桜櫻 緑綠 醸釀 楽樂 鯵鰺 雑雜 沢澤 専專 広廣 醤醬 懐懷 薬藥 "
    "竜龍 産產 氷冰 実實 弁便 浜濱 縄繩 円圓 糸絲 変變 歯齒 様樣 殻殼 髪髮 児兒 蔵藏 発發 篭籠 仏佛 徳德 蛍螢 滝瀧 "
    "栄榮 処處 芸藝 坦擔 担擔 臺台 温溫 国國 亀龜 豊豐 満滿 炉爐 黄黃 点點 条條 寿壽 伝傳 関關 恵惠 呉吳 抜拔 裏裡 横橫 戸戶"
).split()))


def fold(text):
    return re.sub("(.)々", r"\1\1", normalize(text)).translate(_FORMS)
