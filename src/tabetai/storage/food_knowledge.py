"""Offline corpus loading and validation using the shared food record contract.

Keep the exact user/developer corpus APIs, bounds, and source checksum checks
here. The pure executable schema interpreter is shared in the neutral
knowledge leaf; the SQLite reader need not import corpus storage.
"""
import hashlib
from pathlib import Path

from tabetai.private_json import decode
from tabetai.knowledge.record_schema import (
    SCHEMA_PATH, MAX_RECORD_BYTES, MAX_RECORDS, KEYWORDS, TYPES, VALUE_KINDS,
    canonical, schema, upgrade, _instant, _same, _other_kind, _check,
    validate_record, validate_search_pack,
)

MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_CORPUS_BYTES = 64 * 1024 * 1024


def _references(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"entity_id", "ingredient_id"} and item:
                yield item
            elif key in {"region_ids", "aroma_ids", "texture_ids"}:
                yield from item
            else:
                yield from _references(item)
    elif isinstance(value, list):
        for item in value:
            yield from _references(item)


def load_corpus(directory):
    """Load manifest-listed regular files only, bounded and checksum verified."""
    root = Path(directory)
    manifest_path = root / "manifest.json"
    if manifest_path.is_symlink() or manifest_path.stat().st_size > MAX_RECORD_BYTES:
        raise ValueError("Invalid manifest file")
    manifest = decode(manifest_path.read_text(encoding="utf-8"))
    errors = validate_record("manifest", manifest)
    if errors:
        raise ValueError(f"Invalid manifest: {errors}")
    records, seen_paths, total, count = {}, set(), 0, 0
    for entry in manifest["files"]:
        name = entry["path"]
        if name in seen_paths:
            raise ValueError("Duplicate manifest path")
        seen_paths.add(name)
        path = root / name
        size = path.stat().st_size
        total += size
        if path.is_symlink() or not path.is_file() or size > MAX_FILE_BYTES or total > MAX_CORPUS_BYTES:
            raise ValueError("Corpus file is not regular or exceeds byte limit")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError(f"Checksum mismatch: {name}")
        rows = []
        for number, line in enumerate(raw.splitlines(), 1):
            if not line or len(line) > MAX_RECORD_BYTES:
                raise ValueError(f"Invalid record size: {name}:{number}")
            count += 1
            if count > MAX_RECORDS:
                raise ValueError("Corpus exceeds record limit")
            row = decode(line)
            if isinstance(row, dict) and row.get("schema_version") != manifest["schema_version"]:
                raise ValueError(f"Mixed record versions: {name}:{number}")
            if manifest["schema_version"] == 1:
                if validate_record(entry["kind"], row):
                    raise ValueError(f"Invalid legacy record: {name}:{number}")
                row = upgrade(entry["kind"], row)
            rows.append(row)
        if len(rows) != entry["records"]:
            raise ValueError(f"Record count mismatch: {name}")
        records.setdefault(entry["kind"], []).extend(rows)
    return upgrade("manifest", manifest), records


def validate_corpus(directory, *, as_of, publish=False):
    """Validate author submissions without asserting they are culinary truth."""
    manifest, records = load_corpus(directory)
    return validate_records(manifest, records, as_of=as_of, publish=publish)


def validate_records(manifest, records, *, as_of, publish=False):
    """Validate the exact loaded, checksum-verified snapshot before indexing."""
    errors, warnings, seen, by_kind = [], [], set(), {}
    for kind, rows in records.items():
        by_kind[kind] = {}
        for index, record in enumerate(rows):
            issues = validate_record(kind, record)
            errors.extend({"kind": kind, "index": index, **issue} for issue in issues)
            if issues:
                continue
            key = record["id"]
            if key in seen:
                errors.append({"kind": kind, "index": index, "path": "/id", "code": "duplicate_id", "message": key})
            seen.add(key)
            by_kind[kind][key] = record
    if errors:
        return {"valid": False, "errors": errors, "warnings": [], "counts": {k: len(v) for k, v in records.items()}}
    entities, sources, claims = (by_kind.get(k, {}) for k in ("entity", "source", "claim"))
    def error(record, code, message):
        errors.append({"id": record["id"], "code": code, "message": message})
    def exists(record, key, collection):
        if key not in collection:
            error(record, "dangling_reference", key)
    from datetime import datetime, timezone
    now = _instant(as_of).astimezone(timezone.utc)
    triples = {}
    for record in entities.values():
        for key in record["source_ids"]:
            exists(record, key, sources)
        missing = [lang for lang, value in record["labels"].items() if value is None]
        if missing:
            warnings.append({"id": record["id"], "code": "translation_gap", "languages": missing})
        if publish and (record["review_status"] != "reviewed" or record["classification_candidates"] or not record["source_ids"]):
            error(record, "not_publishable", "Entity requires sourced review and resolved classification")
    for record in claims.values():
        exists(record, record["subject"], entities)
        for key in _references({"value": record["value"], "scope": record["scope"]}):
            exists(record, key, entities)
        for key in record["source_ids"]:
            exists(record, key, sources)
        for key in record["supersedes"]:
            exists(record, key, claims)
        legacy_relation = (record["legacy"]["original_relation"]
                           if record["legacy"] and record["predicate"] == "legacy_relation" else None)
        triple = canonical([record["subject"], record["predicate"], record["value"], record["scope"], legacy_relation])
        if triple in triples:
            error(record, "duplicate_claim", triples[triple])
        triples[triple] = record["id"]
        stale = any(_instant(record["freshness"][key]) <= now for key in ("expires_at", "next_review_at") if record["freshness"][key])
        unsupported = [key for key in record["source_ids"] if sources.get(key, {}).get("kind") in {"legacy", "inference"}]
        if stale:
            warnings.append({"id": record["id"], "code": "evidence_expired"})
        if record["review_status"] != "reviewed" or unsupported or stale or record["confidence"] == "unknown" or record["assertion"] == "disputed":
            warnings.append({"id": record["id"], "code": "unverified"})
            if publish:
                error(record, "not_publishable", "Claim is not current reviewed evidence")
        if record["verified_at"] and _instant(record["verified_at"]) > now:
            error(record, "future_verification", "Verification lies in the future")
        if record["predicate"] in {"has_price_structure", "has_service_parameters"}:
            subject = entities.get(record["subject"], {})
            warnings.append({"id": record["id"], "code": "scope_not_venue_guarantee", "subject_kind": subject.get("kind")})
    for record in by_kind.get("fragment", {}).values():
        exists(record, record["source_id"], sources)
        if publish:
            error(record, "quarantined_fragment", "Raw legacy text cannot be published")
    for record in by_kind.get("case", {}).values():
        for key in record["relevant_claim_ids"]:
            exists(record, key, claims)
        for key in record["acceptable_entity_ids"]:
            exists(record, key, entities)
        if publish and record["split"] == "held_out":
            error(record, "evaluation_leak", "Held-out cases cannot ship in retrieval corpus")
    for record in by_kind.get("explanation", {}).values():
        for key in record["entity_ids"]:
            exists(record, key, entities)
        for key in record["claim_ids"]:
            exists(record, key, claims)
            if publish and claims.get(key, {}).get("review_status") != "reviewed":
                error(record, "unreviewed_explanation", key)
        if publish and record["review_status"] != "reviewed":
            error(record, "unreviewed_explanation", "Explanation needs review")
    if publish:
        for record in sources.values():
            rights = record["rights"]
            if rights["status"] != "redistribution_approved" or not rights["checked_at"] or not rights["attribution"]:
                error(record, "rights_unapproved", "Publication requires explicit rights review and attribution")
        if not entities or not claims or manifest["status"] != "published":
            errors.append({"code": "release_not_publishable", "message": "Published manifest and nonempty reviewed corpus required"})
    return {"valid": not errors, "errors": errors, "warnings": warnings,
            "counts": {kind: len(rows) for kind, rows in records.items()}}
