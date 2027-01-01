"""Versioned local projections of the existing search vocabulary and examples.

The canary has no reviewed culinary claims or publication authority. A digest
identifies bytes, not an editorial approval. The installed assets remain the
baseline and the only authoring source supported in this channel.
"""
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from tabetai.domain.food import parse_instant
from tabetai.domain.market_food import BUNDLED, Vocabulary
from tabetai.domain.regional_profiles import _profiles, kind_of
from tabetai.storage.food_knowledge import decode, validate_search_pack


PILOT_MARKETS = ("JP", "US", "KR", "TW")
MAX_MANIFEST_BYTES = 64 * 1024
MAX_ARTIFACT_BYTES = 256 * 1024
MAX_CACHE_BYTES = 4 * 1024 * 1024
_MAX_INTEGER = 2**53 - 1
_HASH = re.compile(r"[0-9a-f]{64}")
_UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z")
# Only the reviewed crosswalk at the canary baseline may be projected. It
# is not a reviewed corpus. This digest avoids installing another editable
# mapping or requiring an installed host to read repository documentation.
_APPROVED_CROSSWALK = "6967889334f247b93874aea209abdc8515f0befd7f0340f6874376d99ff4c682"


@dataclass(frozen=True)
class PackPair:
    sequence: int
    market: str
    manifest_sha256: str
    core_sha256: str
    market_sha256: str
    vocabulary: Vocabulary
    profiles: dict


def _json_types(value):
    # Do not silently turn numeric keys or Python tuples into different JSON.
    if type(value) is dict:
        if not all(type(key) is str for key in value):
            raise ValueError("Non-string JSON key")
        for child in value.values():
            _json_types(child)
    elif type(value) is list:
        for child in value:
            _json_types(child)
    elif value is not None and type(value) not in (str, int, float, bool):
        raise ValueError("Non-JSON value")


def canonical_bytes(value):
    """Hash exact deterministic UTF-8 bytes; never reserialize served objects."""
    try:
        _json_types(value)
        return (json.dumps(value, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError) as error:
        raise ValueError("Invalid canonical food release JSON") from error


def _require(condition, reason):
    if not condition:
        raise ValueError("Invalid market release: " + reason)


def _fields(value, expected):
    _require(type(value) is dict and set(value) == set(expected.split()), "fields")


def _integer(value, maximum=_MAX_INTEGER):
    return type(value) is int and 1 <= value <= maximum


def _digest(value):
    return type(value) is str and _HASH.fullmatch(value) is not None


def _sha(raw):
    return sha256(raw).hexdigest()


def _key(digest):
    return f"objects/{digest}.json"


def _hashes(value, *, maximum=1024, nonempty=False):
    _require(type(value) is list and (not nonempty or value) and len(value) <= maximum, "digest list")
    _require(all(_digest(digest) for digest in value), "digest list item")
    _require(value == sorted(set(value)), "digest list order or duplicate")


def _decode_canonical(raw, limit):
    _require(type(raw) is bytes and 0 < len(raw) <= limit, "byte limit")
    try:
        value = decode(raw.decode("utf-8"))
        _require(raw == canonical_bytes(value), "noncanonical bytes")
        return value
    except (ValueError, UnicodeError, TypeError, RecursionError, OverflowError) as error:
        raise ValueError("Invalid market release JSON") from error


def _descriptor(row, *, market=False):
    base = "version schema_version size sha256 key"
    _fields(row, base + (" compatible_core_sha256" if market else ""))
    digest = row["sha256"]
    _require(_digest(digest), "artifact digest")
    _require(row["version"] == "sha256:" + digest and row["key"] == _key(digest), "artifact identity")
    _require(type(row["schema_version"]) is int and row["schema_version"] == 1, "artifact schema")
    _require(_integer(row["size"], MAX_ARTIFACT_BYTES), "artifact size")
    if market:
        _hashes(row["compatible_core_sha256"], maximum=8, nonempty=True)


def _manifest(value):
    _fields(value, "schema_version channel sequence authoring_revision built_at global markets withdrawals")
    _require(type(value["schema_version"]) is int and value["schema_version"] == 1, "manifest schema")
    _require(value["channel"] == "local_canary" and _integer(value["sequence"]), "channel or sequence")
    source = value["authoring_revision"]
    _require(type(source) is str and source.startswith("sha256:") and _digest(source[7:]), "authoring revision")
    clock = value["built_at"]
    _require(type(clock) is str and _UTC.fullmatch(clock) is not None, "build time")
    parse_instant(clock)
    _descriptor(value["global"])
    _require(type(value["markets"]) is dict and set(value["markets"]) <= set(PILOT_MARKETS), "market codes")
    core = value["global"]["sha256"]
    seen = {core}
    for row in value["markets"].values():
        _descriptor(row, market=True)
        _require(core in row["compatible_core_sha256"], "core compatibility")
        _require(row["sha256"] not in seen, "duplicate artifact")
        seen.add(row["sha256"])
    _hashes(value["withdrawals"])
    _require(len(canonical_bytes(value)) <= MAX_MANIFEST_BYTES, "manifest byte limit")
    return value


def parse_manifest(raw):
    """Validate manifest shape and exact wire bytes, excluding arbitrary URLs."""
    return _manifest(_decode_canonical(raw, MAX_MANIFEST_BYTES))


def _crosswalk(value, entities, names=None):
    _fields(value, "schema_version status vocabulary_revision foods")
    _require(type(value["schema_version"]) is int and value["schema_version"] == 1
             and value["status"] == "approved" and _integer(value["vocabulary_revision"]), "crosswalk approval")
    _require(_sha(canonical_bytes(value)) == _APPROVED_CROSSWALK, "crosswalk changed; review required")
    foods = value["foods"]
    _require(type(foods) is dict and set(foods) == set(entities), "crosswalk coverage")
    same = set()
    for row in foods.values():
        _require(type(row) is dict and {"old", "relation"} <= set(row) <= {"old", "relation", "note", "different"},
                 "crosswalk row")
        old, relation = row["old"], row["relation"]
        _require(relation in ("same", "narrower", "broader", "related", "none"), "crosswalk relation")
        _require((old is None) == (relation == "none"), "crosswalk identity")
        different = row.get("different", {})
        _require(type(different) in (dict, list) and old not in different, "crosswalk different identities")
        if names is not None:
            _require(all(key in names for key in (list(different) + ([old] if old else []))), "crosswalk name reference")
        if relation == "same":
            _require(old not in same, "crosswalk repeated same identity")
            same.add(old)


def _vocabulary(data):
    try:
        validate_search_pack(data)
        _require(_integer(data["revision"]) and data["revision"] >= BUNDLED.revision, "vocabulary revision")
        # The local canary cannot create or redefine concepts, labels, graph
        # relationships, tags or aliases. A reviewed publisher is separate.
        _require(data["entities"] == BUNDLED.entities, "canary changes bundled entities")
        _require(set(data["markets"]) == set(BUNDLED.markets), "bundled market coverage")
        for market, config in data["markets"].items():
            baseline = BUNDLED.markets[market]
            # The only mutable market configuration in this canary is the
            # order of existing picks, useful for independent release tests.
            _require({k: v for k, v in config.items() if k != "picks"}
                     == {k: v for k, v in baseline.items() if k != "picks"}
                     and set(config["picks"]) == set(baseline["picks"]), "canary changes market vocabulary")
            _require(market in PILOT_MARKETS or config == baseline, "nonpilot market changed")
        return Vocabulary(data)
    except (KeyError, TypeError, RecursionError, OverflowError) as error:
        raise ValueError("Invalid market release vocabulary") from error


def _profile_map(profiles, entities, market=None):
    _require(type(profiles) is dict and set(profiles) <= set(entities), "profile IDs")
    baseline = {key: row for key, row in _profiles().items() if market is None or row["market"] == market}
    _require(profiles == baseline, "canary changes or omits typical examples")
    for row in profiles.values():
        if type(row) is dict and "check_scope" in row:
            _fields(row, "market ingredients method flavor check check_scope")
            _require(row["check_scope"] == "example_only", "example check scope")
        else:
            _fields(row, "market ingredients method flavor check")
        _require(row["market"] in BUNDLED.markets and (market is None or row["market"] == market),
                 "profile origin")
        for field in ("method", "flavor"):
            _require(type(row[field]) is str and 0 < len(row[field]) <= 1000 and row[field].isprintable(),
                     "profile text")
        for field in ("ingredients", "check"):
            items = row[field]
            _require(type(items) is list and 1 <= len(items) <= 100 and
                     all(type(text) is str and 0 < len(text) <= 250 and text.isprintable() for text in items),
                     "profile list")
        _require(all(kind_of(check) == check for check in row["check"]), "unknown precaution")
    return profiles


def _artifact(row, raw):
    _require(type(raw) is bytes and len(raw) == row["size"] and len(raw) <= MAX_ARTIFACT_BYTES,
             "artifact byte size")
    _require(_sha(raw) == row["sha256"], "artifact hash")
    return _decode_canonical(raw, MAX_ARTIFACT_BYTES)


def compose_pair(manifest, market, core_raw, market_raw):
    """Validate one complete core/market pair without mutating the baseline."""
    _manifest(manifest)
    _require(type(market) is str and market in manifest["markets"], "market not advertised")
    core_ref, market_ref = manifest["global"], manifest["markets"][market]
    core_hash, market_hash = core_ref["sha256"], market_ref["sha256"]
    _require(core_hash not in manifest["withdrawals"] and market_hash not in manifest["withdrawals"],
             "withdrawn artifact")
    core = _artifact(core_ref, core_raw)
    overlay = _artifact(market_ref, market_raw)
    _fields(core, "schema_version status vocabulary_revision entities crosswalk")
    _fields(overlay, "schema_version status market config recipes_scope dietary_status profiles")
    _require(all(type(value["schema_version"]) is int and value["schema_version"] == 1
                 and value["status"] == "search_only" for value in (core, overlay)), "artifact status")
    _require(overlay["market"] == market and overlay["recipes_scope"] == "typical_example"
             and overlay["dietary_status"] == "unverified", "profile scope")
    data = {"schema_version": 2, "revision": core["vocabulary_revision"], "status": "search_only",
            "entities": core["entities"], "markets": deepcopy(BUNDLED.markets)}
    data["markets"][market] = overlay["config"]
    vocabulary = _vocabulary(data)
    _crosswalk(core["crosswalk"], vocabulary.entities)
    profiles = _profile_map(overlay["profiles"], vocabulary.entities, market)
    _require(set(vocabulary.markets[market]["picks"]) <= set(profiles), "missing market pick profile")
    return PackPair(manifest["sequence"], market, _sha(canonical_bytes(manifest)),
                    core_hash, market_hash, vocabulary, profiles)


def _make_descriptor(raw, *, compatible=None):
    _require(len(raw) <= MAX_ARTIFACT_BYTES, "artifact byte limit")
    digest = _sha(raw)
    row = {"version": "sha256:" + digest, "schema_version": 1, "size": len(raw),
           "sha256": digest, "key": _key(digest)}
    if compatible is not None:
        row["compatible_core_sha256"] = [compatible]
    return row


def build_release(vocabulary, profiles, crosswalk, names, *, sequence, built_at, withdrawals=()):
    """Build a deterministic local release from the existing packaged inputs.

    No network, review decision or mutable destination is involved. All four
    pilot combinations are validated before any bytes are returned.
    """
    book = _vocabulary(vocabulary)
    _profile_map(profiles, book.entities)
    _fields(names, "schema_version status entities")
    _require(type(names["schema_version"]) is int and names["schema_version"] == 2
             and names["status"] == "names_only" and type(names["entities"]) is dict, "names-only input")
    _crosswalk(crosswalk, book.entities, names["entities"])
    core = canonical_bytes({"schema_version": 1, "status": "search_only", "vocabulary_revision": book.revision,
                            "entities": book.entities, "crosswalk": crosswalk})
    core_ref = _make_descriptor(core)
    objects = {core_ref["key"]: core}
    markets = {}
    for market in PILOT_MARKETS:
        raw = canonical_bytes({"schema_version": 1, "status": "search_only", "market": market,
                               "config": book.markets[market], "recipes_scope": "typical_example",
                               "dietary_status": "unverified",
                               "profiles": {key: row for key, row in profiles.items() if row["market"] == market}})
        ref = _make_descriptor(raw, compatible=core_ref["sha256"])
        markets[market] = ref
        objects[ref["key"]] = raw
    source = {"vocabulary": vocabulary, "profiles": profiles, "crosswalk": crosswalk, "names": names}
    try:
        denied = sorted(set(withdrawals))
    except (TypeError, ValueError) as error:
        raise ValueError("Invalid market release withdrawal list") from error
    manifest = {"schema_version": 1, "channel": "local_canary", "sequence": sequence,
                "authoring_revision": "sha256:" + _sha(canonical_bytes(source)), "built_at": built_at,
                "global": core_ref, "markets": markets, "withdrawals": denied}
    raw = canonical_bytes(manifest)
    parsed = parse_manifest(raw)
    for market, ref in markets.items():
        compose_pair(parsed, market, core, objects[ref["key"]])
    return raw, objects
