"""Bounded, source-attributed examples; never authoritative recipe or safety data."""
from hashlib import sha256
from unicodedata import normalize as unicode_normalize
from urllib.parse import urlsplit
import re

from tabetai.knowledge.db_schema import MARKETS, canonical_bytes, hash_ok, require, utc_ok

MAX_EXAMPLES_PER_ID = 3
MAX_SELECTED_EXAMPLES = 128
ROW_FIELDS = frozenset(("entity_id", "status", "scope", "market", "language", "source_name",
                       "source_locale", "ingredients", "method", "regions", "menu_notes",
                       "source_ids", "evidence"))
RUNTIME_FIELDS = ROW_FIELDS | {"shard_id", "row_sha256", "source_refs", "dietary_status",
                               "requires_menu_check", "summary_basis"}
SOURCE_FIELDS = frozenset(("source_id", "publisher", "url", "language", "retrieved_at", "rights_status",
                          "terms_url", "checked_at", "source_record_sha256", "content_hash"))
_LOCALE = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*\Z")
_REF = re.compile(r"[a-z][a-z0-9_]*:[a-z0-9][a-z0-9_.:-]{0,159}\Z")


def nfc(value):
    return unicode_normalize("NFC", value)


def text(value, limit):
    return type(value) is str and 0 < len(value) <= limit and value.strip() == value and value.isprintable()


def locale(value):
    return type(value) is str and bool(_LOCALE.fullmatch(value)) and value != "und"


def source_url(value):
    if not text(value, 2048):
        return False
    try:
        parsed = urlsplit(value)
        return (parsed.scheme == "https" and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None)
    except ValueError:
        return False


def _list(value, low, high, limit):
    return (type(value) is list and low <= len(value) <= high
            and all(text(v, limit) for v in value) and len(set(value)) == len(value))


def validate_row(row, *, runtime=False):
    require(type(row) is dict and set(row) == (RUNTIME_FIELDS if runtime else ROW_FIELDS),
            "reference example fields")
    require(type(row["entity_id"]) is str and _REF.fullmatch(row["entity_id"])
            and row["status"] == "draft_reference" and row["scope"] == "typical_example"
            and row["market"] in MARKETS and locale(row["language"]) and locale(row["source_locale"])
            and text(row["source_name"], 100) and nfc(row["source_name"]) == row["source_name"]
            and _list(row["ingredients"], 1, 10, 100) and text(row["method"], 300)
            and _list(row["regions"], 0, 5, 100) and _list(row["menu_notes"], 0, 4, 200)
            and _list(row["source_ids"], 1, 4, 180), "reference example field values")
    evidence = row["evidence"]
    require(type(evidence) is list and 1 <= len(evidence) <= 8 and all(
        type(e) is dict and set(e) == {"source_id", "locator"}
        and e["source_id"] in row["source_ids"] and text(e["locator"], 360)
        for e in evidence) and {e["source_id"] for e in evidence} == set(row["source_ids"]),
        "reference example evidence")
    if not runtime:
        return
    require(row["dietary_status"] == "unverified" and row["requires_menu_check"] is True
            and row["summary_basis"] == "independently_authored_source_example"
            and text(row["shard_id"], 64) and hash_ok(row["row_sha256"])
            and sha256(canonical_bytes({k: row[k] for k in ROW_FIELDS})[:-1]).hexdigest() == row["row_sha256"],
            "reference example scope or digest")
    refs = row["source_refs"]
    require(type(refs) is list and len(refs) == len(row["source_ids"]) and all(
        type(s) is dict and set(s) == SOURCE_FIELDS and text(s["publisher"], 180)
        and source_url(s["url"]) and locale(s["language"])
        and utc_ok(s["retrieved_at"]) and utc_ok(s["checked_at"]) and source_url(s["terms_url"])
        and s["rights_status"] in {"reference_only", "redistribution_approved"}
        and hash_ok(s["source_record_sha256"])
        and (s["content_hash"] is None or hash_ok(s["content_hash"]))
        and (s["rights_status"] != "redistribution_approved" or hash_ok(s["content_hash"]))
        for s in refs) and [s["source_id"] for s in refs] == row["source_ids"]
        and any(s["language"] == row["source_locale"] for s in refs), "reference example source rights")
