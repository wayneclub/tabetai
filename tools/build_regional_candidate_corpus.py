#!/usr/bin/env python3
"""Build an offline draft corpus from imported knowledge and source-backed candidates.

This merges existing authoring records; it does not review, publish, install,
fetch, translate or promote them into the search vocabulary.
"""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.storage.food_import import import_topology, write_corpus
from tabetai.storage.food_knowledge import canonical, decode, load_corpus, validate_corpus, validate_record

MARKETS = ("JP", "US", "KR", "TW", "HK", "SG", "TH", "CN", "FR", "GB", "IT", "ES", "CA", "AU")


def _rows(ledger, kind):
    """Validate existing record schemas before modifying a staged corpus."""
    rows = ledger["entities" if kind == "entity" else kind + "s"]
    if not isinstance(rows, list):
        raise ValueError("Regional records must be a list")
    for row in rows:
        if issues := validate_record(kind, row):
            raise ValueError(f"Invalid regional {kind}: {issues}")
        if kind in ("entity", "claim") and row["review_status"] != "draft":
            raise ValueError("Regional candidate must remain draft")
        if kind == "claim" and (row["reviewer"] or row["reviewed_at"] or row["verified_at"]):
            raise ValueError("Regional candidate must not attest review or verification")
    return rows


def merge(records, ledgers):
    """Bind candidate labels to imported IDs and append scoped draft records."""
    by_id = {record["id"]: record for rows in records.values() for record in rows}
    entities = {row["id"]: row for row in records["entity"]}
    for ledger in ledgers:
        fields = {"schema_version", "status", "market", "sources", "entities", "lexical", "claims"}
        if (not isinstance(ledger, dict) or set(ledger) not in (fields, fields | {"typical_examples"})
                or ledger["schema_version"] != 1 or ledger["status"] != "draft" or ledger["market"] not in MARKETS):
            raise ValueError("Invalid regional candidate ledger")
        # An open-data catalogue grant is not proof of an acquired record.
        # Source records with explicit redistribution scope but no content
        # hash may document dataset eligibility only, not support candidates.
        metadata_only = {row["id"] for row in _rows(ledger, "source")
                         if row["rights"]["status"] == "redistribution_approved" and not row["content_hash"]}
        if (any(metadata_only.intersection(row["source_ids"]) for kind in ("entity", "claim") for row in _rows(ledger, kind))
                or any(row.get("source_id") in metadata_only for row in ledger["lexical"])):
            raise ValueError("Open-data catalogue metadata is not acquired record evidence")
        for kind in ("source", "entity", "claim"):
            for row in _rows(ledger, kind):
                if row["id"] in by_id:
                    raise ValueError("Duplicate candidate ID: " + row["id"])
                records.setdefault(kind, []).append(row)
                by_id[row["id"]] = row
                if kind == "entity":
                    entities[row["id"]] = row
    for ledger in ledgers:
        source_ids = {row["id"] for row in ledger["sources"]}
        for row in ledger["lexical"]:
            if (not isinstance(row, dict) or set(row) != {
                    "entity_id", "locale", "name", "action", "source_id", "locator"}
                    or row["action"] not in ("new", "alias", "label", "existing") or row["source_id"] not in source_ids
                    or not isinstance(row["locator"], str) or not row["locator"].strip()):
                raise ValueError("Invalid lexical provenance entry")
            entity = entities.get(row["entity_id"])
            if entity is None:
                raise ValueError("Unknown candidate identity: " + row["entity_id"])
            locale, name = row["locale"], row["name"]
            if not isinstance(name, str) or not name.strip() or not isinstance(locale, str):
                raise ValueError("Invalid candidate name")
            if (name != entity["labels"].get(locale) and name not in entity["aliases"].get(locale, ())):
                raise ValueError("Candidate name missing from imported ID: " + row["entity_id"] + " / " + name)
            if row["source_id"] not in entity["source_ids"]:
                entity["source_ids"].append(row["source_id"])
            # The lexical index remains separate; an observed name is not a
            # review attestation and does not upgrade any legacy entity.
    return records


def validate_profile_evidence(ledgers, profiles):
    """Every example-only packaged profile has one exact source-backed draft record."""
    seen = set()
    for ledger in ledgers:
        rows = ledger.get("typical_examples", [])
        if not isinstance(rows, list):
            raise ValueError("Invalid typical example ledger")
        sources = {row["id"]: row for row in _rows(ledger, "source")}
        for row in rows:
            if (not isinstance(row, dict) or set(row) != {"id", "status", "scope", "origin", "profile_sha256",
                    "source_ids", "evidence"} or row["status"] != "draft"
                    or row["scope"] != "typical_example" or row["origin"] != ledger["market"]):
                raise ValueError("Invalid typical example provenance")
            key = row["id"]
            profile = profiles.get(key)
            if (key in seen or not profile or profile.get("market") != row["origin"]
                    or profile.get("check_scope") != "example_only"
                    or row["profile_sha256"] != sha256(canonical(profile).encode()).hexdigest()):
                raise ValueError("Typical example identity, scope or digest mismatch")
            ids = row["source_ids"]
            evidence = row["evidence"]
            if (not isinstance(ids, list) or not ids or len(set(ids)) != len(ids)
                    or not set(ids) <= sources.keys() or not isinstance(evidence, list)
                    or any(not isinstance(e, dict) or set(e) != {"source_id", "locator"}
                           or not isinstance(e["locator"], str) or not e["locator"].strip() for e in evidence)
                    or set(ids) != {e["source_id"] for e in evidence}
                    or any(sources[source]["rights"]["status"] == "redistribution_approved"
                           and not sources[source]["content_hash"] for source in ids)):
                raise ValueError("Typical example source or locator mismatch")
            seen.add(key)
    if seen != {key for key, profile in profiles.items() if profile.get("check_scope") == "example_only"}:
        raise ValueError("Missing typical example provenance")


def load_regional_ledgers(inputs):
    """Read exactly the registered regional scope, in established market order."""
    paths = {path.stem.upper(): path for path in inputs.regional_paths}
    if len(paths) != len(inputs.regional_paths) or set(paths) != set(MARKETS):
        raise ValueError("Regional ledger inventory mismatch")
    ledgers = []
    for market in MARKETS:
        ledger = decode(paths[market].read_text(encoding="utf-8"))
        if ledger.get("market") != market:
            raise ValueError("Regional ledger filename and scope mismatch")
        ledgers.append(ledger)
    return ledgers


def build(out, *, as_of, checkout=ROOT, inputs=None, core_entities=None):
    checkout, out = Path(checkout), Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError("Output must be a new directory")
    if inputs is None:
        from food_authoring_registry import load_authoring
        inputs = load_authoring(checkout)
    ledgers = load_regional_ledgers(inputs)
    validate_profile_evidence(ledgers, inputs.profiles)
    core = inputs.core["entities"] if core_entities is None else core_entities
    with TemporaryDirectory(prefix="tabetai-regional-") as tmp:
        imported, staged = Path(tmp) / "imported", Path(tmp) / "staged"
        import_topology(inputs.topology_path, inputs.fragment_paths, imported, as_of=as_of,
                        labels_path=inputs.labels_path, draft_paths=inputs.draft_paths)
        _, records = load_corpus(imported)
        have_parallel = bool(inputs.shard_paths)
        if have_parallel:
            from sync_food_names import names_from_records
            from parallel_learning import merge_drafts

            base_names = names_from_records(records["entity"])
        merge(records, ledgers)
        if have_parallel:
            merge_drafts(checkout, records, core, base_names, inputs=inputs)
        write_corpus(staged, records, release="regional-candidates-v1", status="quarantine",
                     changelog=["Source-backed candidate records; no human review or public factual release."])
        report = validate_corpus(staged, as_of=as_of)
        if report["valid"]:
            copytree(staged, out)
        return report


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=ROOT)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--as-of", required=True)
    options = parser.parse_args()
    try:
        report = build(options.out, as_of=options.as_of, checkout=options.checkout)
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report["valid"] else 1
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        print(json.dumps({"valid": False, "error": str(error)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
