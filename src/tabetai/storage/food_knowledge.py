"""Offline food contract validation and bounded corpus loading.

The committed JSON Schema is authoritative. The dependency-free interpreter
supports only the keywords used by that schema and rejects unknown keywords.
No schema, reference or food source is ever fetched from the network.
"""
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit


SCHEMA_PATH = Path(__file__).resolve().parents[1] / "knowledge/schemas/food-v1.schema.json"
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_CORPUS_BYTES = 64 * 1024 * 1024
MAX_RECORD_BYTES = 256 * 1024
MAX_RECORDS = 20000
KEYWORDS = {"$schema", "$id", "title", "description", "$defs", "$ref", "type",
            "anyOf", "oneOf", "enum", "const", "properties", "required",
            "additionalProperties", "items", "minItems", "maxItems",
            "uniqueItems", "minLength", "maxLength", "pattern", "format",
            "minimum", "maximum"}


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False)


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def decode(text):
    def invalid(value):
        raise ValueError(f"Non-finite JSON number: {value}")
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=invalid)


@lru_cache(maxsize=2)
def schema(version=2):
    path = SCHEMA_PATH if version == 1 else SCHEMA_PATH.with_name("food-records-v2.schema.json")
    return decode(path.read_text(encoding="utf-8"))


def upgrade(kind, record):
    """Normalize a validated legacy input without changing its original file or evidence."""
    if not isinstance(record, dict) or record.get("schema_version") != 1:
        return record
    result = {**record, "schema_version": 2}
    if kind == "case":
        result["context"] = upgrade("context", record["context"])
    if kind == "context":
        result["market"] = "JP"
        result["preferences"] = [upgrade("preference", row) for row in record["preferences"]]
    if kind == "direction":
        result["search_terms"] = result.pop("search_terms_ja")
    return result


def _instant(value):
    # Storage does not import domain; format validation is self-contained.
    from datetime import datetime
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", value):
        raise ValueError("Expected RFC3339 timestamp")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


TYPES = {"null": lambda v: v is None, "object": lambda v: isinstance(v, dict),
         "array": lambda v: isinstance(v, list), "string": lambda v: isinstance(v, str),
         "boolean": lambda v: isinstance(v, bool), "integer": lambda v: type(v) is int,
         "number": lambda v: type(v) is int or (type(v) is float and math.isfinite(v))}


def _same(left, right):
    """JSON equality: strings compare directly, 1 and true stay different."""
    if isinstance(left, str) or isinstance(right, str):
        return left == right
    return canonical(left) == canonical(right)


def _other_kind(value, branch, root):
    """A tagged branch whose ``kind`` differs cannot match."""
    if "$ref" in branch:
        branch = root["$defs"].get(branch["$ref"][8:], {})
    tag = branch.get("properties", {}).get("kind", {}).get("const")
    return tag is not None and "kind" in branch.get("required", ()) and isinstance(value, dict) \
        and value.get("kind") != tag


def _check(value, spec, root, path):
    errors = []
    if not KEYWORDS.issuperset(spec):
        raise ValueError(f"Unsupported schema keywords: {sorted(set(spec) - KEYWORDS)}")
    if "$ref" in spec:
        reference = spec["$ref"]
        if not reference.startswith("#/$defs/"):
            raise ValueError("Only local schema references are supported")
        return _check(value, root["$defs"][reference[8:]], root, path)
    for keyword in ("anyOf", "oneOf"):
        if keyword in spec:
            matches = sum(not _other_kind(value, branch, root) and not _check(value, branch, root, path)
                          for branch in spec[keyword])
            if matches == 0 or (keyword == "oneOf" and matches != 1):
                errors.append({"path": path, "code": keyword, "message": "Value does not match permitted shape"})
            return errors
    def issue(code, message):
        errors.append({"path": path, "code": code, "message": message})
    kind = spec.get("type")
    if kind and not (kind in TYPES and TYPES[kind](value)):
        issue("type", f"Expected {kind}")
        return errors
    if "const" in spec and not _same(value, spec["const"]):
        issue("const", "Unexpected constant")
    if "enum" in spec and not any(_same(value, v) for v in spec["enum"]):
        issue("enum", "Unknown enum value")
    if isinstance(value, dict):
        properties = spec.get("properties", {})
        for key in spec.get("required", []):
            if key not in value:
                issue("required", f"Missing field: {key}")
        if spec.get("additionalProperties") is False:
            for key in sorted(set(value) - set(properties)):
                issue("additionalProperties", f"Unknown field: {key}")
        elif isinstance(spec.get("additionalProperties"), dict):
            for key in sorted(set(value) - set(properties)):
                errors.extend(_check(value[key], spec["additionalProperties"], root, f"{path}/{key}"))
        for key in sorted(set(value) & set(properties)):
            errors.extend(_check(value[key], properties[key], root, f"{path}/{key}"))
    if isinstance(value, list):
        if len(value) < spec.get("minItems", 0) or len(value) > spec.get("maxItems", MAX_RECORDS):
            issue("items", "Array length outside permitted range")
        if spec.get("uniqueItems") and len({v if isinstance(v, str) else (canonical(v),) for v in value}) != len(value):
            issue("uniqueItems", "Repeated array value")
        for index, item in enumerate(value):
            if "items" in spec:
                errors.extend(_check(item, spec["items"], root, f"{path}/{index}"))
    if isinstance(value, str):
        if len(value) < spec.get("minLength", 0) or len(value) > spec.get("maxLength", MAX_RECORD_BYTES):
            issue("length", "String length outside permitted range")
        if "pattern" in spec and not re.search(spec["pattern"], value):
            issue("pattern", "String does not match required pattern")
        try:
            if spec.get("format") == "date-time":
                _instant(value)
            if spec.get("format") == "uri":
                parts = urlsplit(value)
                if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username or parts.password:
                    raise ValueError("Expected public HTTP(S) reference without credentials")
        except ValueError:
            issue("format", "Invalid timestamp or reference URL")
    if type(value) in (int, float):
        if (type(value) is float and not math.isfinite(value)) or value < spec.get("minimum", -math.inf) or value > spec.get("maximum", math.inf):
            issue("range", "Number outside permitted range")
    return errors


VALUE_KINDS = {"has_sensory_profile": "sensory", "seasonal_window": "season",
               "has_service_parameters": "service", "has_price_structure": "price",
               "has_dietary_status": "dietary"}


def validate_record(kind, record):
    """Return stable-path issues, including semantic rules beyond JSON Schema."""
    root = schema(1 if isinstance(record, dict) and record.get("schema_version") == 1 else 2)
    if kind not in root["$defs"]:
        raise ValueError(f"Unknown record kind: {kind}")
    errors = _check(record, root["$defs"][kind], root, "")
    if errors:
        return errors
    def issue(path, code, message):
        errors.append({"path": path, "code": code, "message": message})
    if kind == "entity" and record["schema_version"] == 2:
        for field in ("labels", "aliases"):
            if any(not re.fullmatch(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})*", name) for name in record[field]):
                issue("/" + field, "language", "Expected a language tag")
        if not record["labels"]:
            issue("/labels", "empty", "At least one label field is required")
    if kind == "context" and record["schema_version"] == 2:
        from zoneinfo import ZoneInfo
        try:
            ZoneInfo(record["timezone"])
        except (ValueError, KeyError):
            issue("/timezone", "timezone", "Expected an IANA time zone")
        if record["market"] == "JP" and record["timezone"] != "Asia/Tokyo":
            issue("/timezone", "timezone", "Japan uses Asia/Tokyo")
        if record["market"] != "JP" and record["budget"] is not None:
            issue("/budget", "currency", "JPY budget is only supported in Japan")
    if kind == "claim":
        expected = VALUE_KINDS.get(record["predicate"], "entity_ref")
        value = record["value"]
        if set(record["source_ids"]) != {e["source_id"] for e in record["evidence"]}:
            issue("/evidence", "source_evidence", "Every source needs an evidence locator and vice versa")
        if value["kind"] != expected:
            issue("/value", "predicate_kind", f"Predicate requires {expected}")
        if value["kind"] == "sensory":
            for key, interval in value["dimensions"].items():
                if interval and interval[0] > interval[1]:
                    issue(f"/value/dimensions/{key}", "interval", "Interval is reversed")
        if value["kind"] == "price" and value["amount_low"] is not None and value["amount_high"] is not None and value["amount_low"] > value["amount_high"]:
            issue("/value", "interval", "Price interval is reversed")
        if value["kind"] == "service" and value["minimum_party"] and value["maximum_party"] and value["minimum_party"] > value["maximum_party"]:
            issue("/value", "interval", "Party interval is reversed")
        if value["kind"] == "dietary":
            if value["status"] == "certified" and not value["certifier"]:
                issue("/value/certifier", "certification", "Certification requires an identified certifier")
            if value["restriction"] == "allergen" and not value["ingredient_id"]:
                issue("/value/ingredient_id", "allergen_identity", "An allergen claim must identify its ingredient")
        if record["predicate"] == "legacy_relation" and (not record["legacy"] or not record["legacy"]["original_relation"]):
            issue("/legacy", "legacy_relation", "Original relation must be retained")
        if record["review_status"] == "reviewed":
            for field in ("verified_at", "reviewed_at", "reviewer"):
                if not record[field]:
                    issue("/" + field, "review_metadata", "Reviewed claim requires this field")
            if record["confidence"] == "unknown" or not any(record["freshness"][k] for k in ("expires_at", "next_review_at")):
                issue("/freshness", "review_metadata", "Reviewed claim needs confidence and a review deadline")
            if record["predicate"] == "has_dietary_status" and record["basis"] in {"recipe_inference", "legacy_import"}:
                issue("/basis", "safety_inference", "Inference cannot establish dietary safety")
            if record["predicate"] == "seasonal_window" and not record["scope"]["region_ids"]:
                issue("/scope/region_ids", "season_region", "Reviewed seasonality requires regional scope")
        if record["verified_at"]:
            start = _instant(record["verified_at"])
            for key in ("expires_at", "next_review_at"):
                date = record["freshness"][key]
                if date and _instant(date) <= start:
                    issue("/freshness/" + key, "chronology", "Deadline must follow verification")
    if kind == "preference":
        if record["scope"] != "persistent" and not record["expires_at"]:
            issue("/expires_at", "expiry_required", "Meal/trip preferences need an expiry")
        if record["source"] == "inferred" and (record["hard"] or record["scope"] == "persistent"):
            issue("/source", "inferred_scope", "Inference cannot create hard or persistent preferences")
        if record["expires_at"] and _instant(record["expires_at"]) <= _instant(record["created_at"]):
            issue("/expires_at", "chronology", "Expiry must follow creation")
    return errors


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


def validate_search_pack(data):
    """Validate the public v2 vocabulary separately from reviewed claims."""
    schema = decode(SCHEMA_PATH.with_name("food-v2.schema.json").read_text(encoding="utf-8"))
    errors = _check(data, schema, schema, "")
    if errors:
        raise ValueError(f"Invalid food search pack: {errors[0]}")
