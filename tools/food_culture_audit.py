#!/usr/bin/env python3
"""Offline developer audit for a frozen, explicitly non-gold culture case pack."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "evals" / "food" / "culture-v1"
AUTHORING = ROOT / "editorial" / "food-authoring"
MARKETS = ("JP", "KR", "TW", "US")
TYPED = {"dish_family", "dish_variant", "beverage"}


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _digest(path):
    return sha256(path.read_bytes()).hexdigest()


def _record_digest(row):
    return sha256(json.dumps(row, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode()).hexdigest()


def _source_urls(value):
    if isinstance(value, dict):
        if isinstance(value.get("url"), str):
            yield value["url"]
        for child in value.values():
            yield from _source_urls(child)
    elif isinstance(value, list):
        for child in value:
            yield from _source_urls(child)


def _family_match(host, family):
    return host == family or host.endswith("." + family)


def _checked_unique(rows, key, description):
    by_key = {row[key]: row for row in rows}
    if len(rows) != len(by_key):
        raise ValueError(f"Duplicate {description}")
    return by_key


def validate_pack(pack=PACK, authoring=AUTHORING):
    """Check IDs, hashes, evidence boundary and source-family independence."""
    manifest = _read(pack / "manifest.json")
    if (manifest["status"] != "public_source_case_candidates"
            or manifest["case_split"] != "public_development_only_not_sealed"
            or manifest["human_reviewed_cases"] != 0
            or manifest["baseline_attempts"] != 0
            or manifest["raw_menu_snapshots"] != 0
            or manifest["review_packet_status"] != "pending"):
        raise ValueError("Public candidate pack cannot claim blind, human or measured results")
    artifacts = {path.name: _digest(path) for path in pack.iterdir()
                 if path.is_file() and path.name != "manifest.json"}
    if artifacts != manifest["artifacts"]:
        raise ValueError("Frozen pack artifact digest mismatch")
    cases = _checked_unique(_jsonl(pack / "cases.jsonl"), "id", "case ID")
    sources = _checked_unique(_jsonl(pack / "sources.jsonl"), "id", "source ID")
    judgments = _checked_unique(_jsonl(pack / "candidate-judgments.jsonl"),
                                "case_id", "judgment case")
    if (len(cases) != manifest["case_count"] or set(cases) != set(judgments)
            or set(sources) != {case["source_id"] for case in cases.values()}
            or Counter(case["market"] for case in cases.values()) != manifest["market_counts"]):
        raise ValueError("Case, market, source or judgment denominator mismatch")
    families = {row["source_family"] for row in sources.values()}
    if len(families) != len(sources) or len(families) != manifest["independent_operator_groups"]:
        raise ValueError("A source family must have one independent cluster")
    for key, case in cases.items():
        source = sources[case["source_id"]]
        judgment = judgments[key]
        host = urlsplit(source["url"]).hostname or ""
        if (case["split"] != "public_development"
                or case["cluster"] != source["source_family"]
                or case["operator"] != source["operator"]
                or not _family_match(host, source["source_family"])
                or urlsplit(source["url"]).scheme != "https"
                or source["rights"] != "reference_only"
                or source["content_snapshot_sha256"] is not None
                or judgment["source_id"] != source["id"]
                or judgment["status"] != "pending_independent_human_review"
                or not judgment["supported"] or not judgment["prohibited"]):
            raise ValueError("Invalid candidate-source boundary")
    # Compare the whole canonical authoring authority, not only this batch.
    # JSON URLs are structured records, not a network fetch or full text dump.
    for path in authoring.rglob("*.json"):
        for url in _source_urls(_read(path)):
            host = urlsplit(url).hostname or ""
            if any(_family_match(host, family) for family in families):
                raise ValueError("Evaluation operator source overlaps knowledge authority")
    claim_ids, source_ids = set(), set()
    claim_hashes, source_hashes = {}, {}
    claim_counts = Counter()
    for market in MARKETS:
        ledger = _read(authoring / "regional-candidates" / f"{market.lower()}.json")
        p5 = f":regional:{market.lower()}:p5-"
        known = {row["id"] for row in ledger["sources"] if p5 in row["id"]}
        for row in ledger["sources"]:
            if row["id"] in known:
                if row["rights"]["status"] != "reference_only" or row["content_hash"] is not None:
                    raise ValueError("Candidate source promoted without review")
                source_ids.add(row["id"])
                source_hashes[row["id"]] = _record_digest(row)
        if any(item["source_id"] in known for item in ledger["lexical"]):
            raise ValueError("Draft culture source admitted as lexical authority")
        for claim in ledger["claims"]:
            if p5 in claim["id"]:
                if (claim["id"] in claim_ids or claim["review_status"] != "draft"
                        or any(claim[k] is not None for k in ("reviewer", "reviewed_at", "verified_at"))
                        or not set(claim["source_ids"]) <= known
                        or not claim["scope"]["region_ids"] or not claim["exceptions"]):
                    raise ValueError("Invalid unreviewed draft culture claim")
                claim_ids.add(claim["id"])
                claim_hashes[claim["id"]] = _record_digest(claim)
                claim_counts[market] += 1
    if (claim_ids != set(manifest["candidate_claim_ids"])
            or len(claim_ids) != manifest["candidate_claim_count"]
            or source_ids != set(manifest["source_ids"])
            or len(source_ids) != manifest["source_count"]
            or claim_counts != manifest["claim_counts"]
            or claim_hashes != manifest["claim_record_sha256"]
            or source_hashes != manifest["source_record_sha256"]):
        raise ValueError("Review packet source or claim inventory mismatch")
    return {"valid": True, "cases": len(cases), "operator_groups": len(families),
            "candidate_claims": len(claim_ids), "candidate_sources": len(source_ids),
            "human_reviewed_cases": 0, "draft_claims_with_reference_only_sources": len(claim_ids)}


def identity_counts(catalog, terms, locale):
    """Exact native typed membership only; not fuzzy or successful recommendation."""
    counts = {"rows": 0, "unique_typed": 0, "ambiguous_typed": 0,
              "no_typed_match": 0, "search_only_without_typed": 0}
    for term in terms:
        matches = catalog.lookup(term, locale=locale, folded=False)
        ids = {r["canonical_id"] for r in matches if r["id"].split(":")[0] in TYPED}
        counts["rows"] += 1
        if len(ids) == 1:
            counts["unique_typed"] += 1
        elif ids:
            counts["ambiguous_typed"] += 1
        else:
            counts["no_typed_match"] += 1
            if any(r["tier"] == "search_only" for r in matches):
                counts["search_only_without_typed"] += 1
    return counts


def measure_runtime(pack=PACK, authoring=AUTHORING):
    """Measure the current bundled catalog, read-only. Report the DB digest each time."""
    sys.path.insert(0, str(ROOT / "src"))
    from tabetai.knowledge.catalog import bundled_catalog
    catalog = bundled_catalog()
    snapshot = _read(pack / "coverage.json")
    reference = _read(authoring / "references" / "kr-menu-800.json")
    native = [row["native_name"] for row in reference["rows"]]
    if len(native) != len(set(native)):
        raise ValueError("KFPI source duplicate native names; denominator needs adjudication")
    curated = {market: identity_counts(catalog, item["terms"], item["locale"])
               for market, item in snapshot["curated_identity_targets"].items()}
    return {"catalog_db_sha256": _digest(ROOT / "src/tabetai/knowledge/food.db"),
            "catalog_revision": catalog.revision,
            "kfpi_workbook_sha256": reference["artifact"]["sha256"],
            "kfpi_exact_typed": identity_counts(catalog, native, "ko"),
            "curated_exact_typed": curated}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--learning-report", action="store_true", help="Read-only evidence-tier inventory")
    parser.add_argument("--as-of", help="Explicit offset-aware audit instant")
    parser.add_argument("--review-queue-limit", type=int, default=0,
                        help="Include at most 40 source-frame review candidates in the developer report")
    parser.add_argument("--review-queue-offset", type=int, default=0, help="Review queue page offset")
    parser.add_argument("--claim-review-limit", type=int, default=0,
                        help="Include at most 40 pending draft claim review records")
    parser.add_argument("--claim-review-offset", type=int, default=0, help="Draft claim review page offset")
    options = parser.parse_args()
    if options.learning_report:
        if not options.as_of:
            parser.error("--learning-report requires --as-of")
        from food_learning_quality import learning_report
        result = learning_report(options.as_of, queue_limit=options.review_queue_limit,
                                 queue_offset=options.review_queue_offset,
                                 claim_limit=options.claim_review_limit, claim_offset=options.claim_review_offset)
    else:
        if (options.as_of or options.review_queue_limit or options.review_queue_offset
                or options.claim_review_limit or options.claim_review_offset):
            parser.error("--as-of and review queue options require --learning-report")
        result = {"validation": validate_pack(), "runtime": measure_runtime()}
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
