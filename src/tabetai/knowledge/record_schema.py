"""Pure authored-food record schema validation in the neutral knowledge leaf.

Both the SQLite compiler/preview gate and legacy corpus storage validate the
same committed JSON Schemas and semantic rules. No provider, filesystem
corpus interface or domain dependency belongs here.
"""
from functools import lru_cache
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit

from tabetai.knowledge.db_schema import decode_json

SCHEMA_PATH = Path(__file__).resolve().parent / "schemas/food-v1.schema.json"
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


@lru_cache(maxsize=2)
def schema(version=2):
    path = SCHEMA_PATH if version == 1 else SCHEMA_PATH.with_name("food-records-v2.schema.json")
    return decode_json(path.read_bytes())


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


def validate_search_pack(data):
    """Validate the public v2 vocabulary separately from reviewed claims."""
    schema = decode_json(SCHEMA_PATH.with_name("food-v2.schema.json").read_bytes())
    errors = _check(data, schema, schema, "")
    if errors:
        raise ValueError(f"Invalid food search pack: {errors[0]}")
