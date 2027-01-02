"""Measure installed evidence tiers and prepare a bounded developer review queue.

This is an offline audit. It reads only the canonical authoring records and the
verified bundled SQLite artifact. Reports do not admit labels, accept evidence,
change the ranking policy or call a provider.
"""
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PILOT = ROOT / "evals/food/learning-v1/source-pilot.json"
RECHECK = ROOT / "evals/food/learning-v1/source-recheck-v1.json"
MARKETS = ("JP", "KR", "TW", "US")
TYPED = {"dish_family", "dish_variant", "beverage"}
GAPS = ("unique_typed", "ambiguous_typed", "search_only", "other_identity", "no_exact_identity")
PILOT_FIELDS = {"id", "market", "claim_id", "claim_sha256", "url", "publisher", "observation", "locator",
                "rights_status", "terms_url", "content_sha256", "finding", "next_gate", "independent_review"}
GATES = {"corroborate_existing_claim_and_review_exact_variant", "review_new_scoped_occasion_and_source_rights",
         "hold_identity_change_until_source_and_native_review", "corroborate_existing_claim_and_review_historical_scope",
         "recheck_authored_claim_scope_and_source_rights"}


def instant(value):
    if not isinstance(value, str):
        raise ValueError("Evidence time must be explicit")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Evidence time must include an offset")
    return result.astimezone(timezone.utc)


def _digest(row):
    return sha256(json.dumps(row, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _https(url):
    if not isinstance(url, str):
        return False
    parts = urlsplit(url)
    return parts.scheme == "https" and bool(parts.hostname) and not parts.username and not parts.password


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and value.isprintable() and len(value) <= 1000


def pilot_report(path=PILOT, authoring=None, *, markets=MARKETS, include_claim_ids=False):
    """Bind re-observations to unchanged draft rows; never issue review receipts."""
    authoring = authoring or ROOT / "editorial/food-authoring"
    from food_authoring_registry import MARKETS as ALL_MARKETS
    if not markets or not set(markets) <= set(ALL_MARKETS):
        raise ValueError("Invalid pilot scope")
    raw = path.read_bytes()
    data = json.loads(raw)
    if (set(data) != {"schema_version", "status", "observed_date", "base_catalog_sha256", "observations"}
            or data["schema_version"] != 1 or data["status"] != "candidate_only_not_reviewed"
            or not re.fullmatch(r"[a-f0-9]{64}", data["base_catalog_sha256"])
            or not isinstance(data["observations"], list) or not 1 <= len(data["observations"]) <= 32):
        raise ValueError("Invalid bounded pilot")
    date.fromisoformat(data["observed_date"])
    claims, sources = {}, {}
    for market in markets:
        ledger = json.loads((authoring / "regional-candidates" / f"{market.lower()}.json").read_text(encoding="utf-8"))
        claims[market] = {row["id"]: row for row in ledger["claims"]}
        sources[market] = {row["id"]: row for row in ledger["sources"]}
    ids, urls, states, market_counts = set(), set(), Counter(), Counter()
    for row in data["observations"]:
        if (set(row) != PILOT_FIELDS or not re.fullmatch(r"[a-z][a-z0-9-]{1,79}", row["id"])
                or row["id"] in ids or row["url"] in urls or row["market"] not in markets
                or not _https(row["url"]) or not _text(row["publisher"]) or not _text(row["locator"])
                or row["rights_status"] != "reference_only" or row["content_sha256"] is not None
                or row["independent_review"] is not None or row["next_gate"] not in GATES
                or (row["terms_url"] is not None and not _https(row["terms_url"]))):
            raise ValueError("Pilot cannot claim approval, acquisition or repeated source")
        claim = claims[row["market"]].get(row["claim_id"])
        if (not claim or _digest(claim) != row["claim_sha256"] or claim["review_status"] != "draft"
                or any(claim[key] is not None for key in ("reviewed_at", "verified_at", "reviewer"))):
            raise ValueError("Pilot target changed; recheck its exact draft provenance")
        if row["next_gate"] == "recheck_authored_claim_scope_and_source_rights" and not any(
                sources[row["market"]][key]["url"] == row["url"]
                and sources[row["market"]][key]["publisher"] == row["publisher"]
                for key in claim["source_ids"]):
            raise ValueError("Recheck must bind an authored claim source")
        if row["observation"] == "opened_public_text":
            if not _text(row["finding"]) or row["next_gate"].startswith("hold_"):
                raise ValueError("Missing bounded observation")
        elif row["observation"] != "excerpt_only_open_failed" or row["finding"] is not None or not row["next_gate"].startswith("hold_"):
            raise ValueError("Unavailable source cannot have a finding")
        ids.add(row["id"])
        urls.add(row["url"])
        states[row["observation"]] += 1
        market_counts[row["market"]] += 1
    return {"status": data["status"], "observed_date": data["observed_date"],
            "base_catalog_sha256": data["base_catalog_sha256"], "packet_sha256": sha256(raw).hexdigest(),
            "source_attempts": len(ids), "opened_public_text": states["opened_public_text"],
            "excerpt_only_open_failed": states["excerpt_only_open_failed"], "by_market": dict(sorted(market_counts.items())),
            "raw_acquired": 0, "human_reviewed": 0, "runtime_admissions": 0,
            **({"claim_ids": sorted({row["claim_id"] for row in data["observations"]})}
               if include_claim_ids else {})}


def identity_gap(matches):
    typed = {row["canonical_id"] for row in matches if row["id"].split(":", 1)[0] in TYPED}
    if len(typed) > 1:
        return "ambiguous_typed"
    if typed:
        return "unique_typed"
    if any(row["tier"] == "search_only" for row in matches):
        return "search_only"
    return "other_identity" if matches else "no_exact_identity"


def identity_inventory(catalog, reference, *, queue_limit=0, queue_offset=0):
    """Partition the exact source frame with a deterministic, unapproved queue.

    The old source-row classification records a historical audit. It is used
    only to prioritize identity review, never as the present lookup result.
    """
    rows = reference["rows"]
    if (len({row["item_code"] for row in rows}) != len(rows)
            or len({row["native_name"] for row in rows}) != len(rows)):
        raise ValueError("Identity source frame contains duplicate rows")
    counts, queue = Counter(), []
    for row in rows:
        matches = catalog.lookup(row["native_name"], locale="ko", folded=False)
        gap = identity_gap(matches)
        counts[gap] += 1
        if gap == "unique_typed":
            continue
        prior = row["status"]
        # Risk-first, not automatic alias matching: the earlier conflict and
        # exact-draft references should be reviewed before inventing new IDs.
        priority = (0 if prior in {"ambiguous_identity", "multiple_source_rows_for_identity"} or gap == "ambiguous_typed"
                    else 1 if prior == "exact_draft_only" or gap == "search_only" else 2)
        queue.append((priority, row["item_code"], {
            "item_code": row["item_code"], "native_name": row["native_name"], "source_row": row["row"],
            "source_row_sha256": _digest(row), "current_gap": gap, "historical_status": prior,
            "current_reference_ids": sorted({m["id"] for m in matches}),
            "review_status": "pending", "action": "verify_identity_and_scope_not_auto_alias",
        }))
    return {"rows": len(rows), "counts": {key: counts[key] for key in GAPS},
            "review_queue_count": len(queue), "review_queue_offset": queue_offset,
            "review_queue": [row for _, _, row in sorted(queue)[queue_offset:queue_offset + queue_limit]]}


def provisional_inventory(db, now):
    result = {market: dict(total=0, current=0, expired=0, not_yet_valid=0) for market in MARKETS}
    for name, encoded in db.execute("SELECT name,payload FROM context WHERE name LIKE 'provisional_context:%'"):
        market = name.split(":", 1)[1]
        if market not in result:
            continue
        payload = json.loads(encoded)
        for item in payload["records"]:
            start, end = (instant(item["admission"][k]) for k in ("checked_at", "valid_until"))
            if start >= end:
                raise ValueError("Reversed admission window")
            counts = result[market]
            counts["total"] += 1
            key = "not_yet_valid" if now < start else "expired" if now >= end else "current"
            counts[key] += 1
    return result


def trend_inventory(db, now):
    result = {}
    for market in MARKETS:
        found = db.execute("SELECT payload FROM context WHERE name=?", ("food_trends_" + market.lower(),)).fetchone()
        if not found:
            result[market] = dict(learned=None, expires=None, rows=None, status="missing")
            continue
        value = json.loads(found[0])
        learned, expiry = (date.fromisoformat(value[key]) for key in ("learned", "expires"))
        if (value["market"] != market or expiry < learned or not isinstance(value["trends"], list)):
            raise ValueError("Invalid trend inventory")
        status = "not_yet_valid" if now.date() < learned else "expired" if now.date() > expiry else "current"
        result[market] = dict(learned=learned.isoformat(), expires=expiry.isoformat(), rows=len(value["trends"]), status=status)
    return result


def learning_report(as_of, *, queue_limit=0, queue_offset=0, claim_limit=0, claim_offset=0):
    from food_culture_audit import AUTHORING, measure_runtime, validate_pack

    if (type(queue_limit) is not int or not 0 <= queue_limit <= 40
            or type(queue_offset) is not int or not 0 <= queue_offset <= 800
            or queue_offset and not queue_limit):
        raise ValueError("Review page limit must be 0..40 and offset 0..800")
    now = instant(as_of)
    runtime = measure_runtime()  # Opens the trusted artifact via its normal validator.
    from tabetai.knowledge.catalog import bundled_catalog
    reference = json.loads((AUTHORING / "references/kr-menu-800.json").read_text(encoding="utf-8"))
    with bundled_catalog() as catalog:
        identities = identity_inventory(catalog, reference, queue_limit=queue_limit, queue_offset=queue_offset)
    expected = runtime["kfpi_exact_typed"]
    counts = identities["counts"]
    if (identities["rows"] != expected["rows"] or counts["unique_typed"] != expected["unique_typed"]
            or counts["ambiguous_typed"] != expected["ambiguous_typed"]
            or counts["search_only"] != expected["search_only_without_typed"]
            or sum(counts.values()) != expected["rows"]):
        raise ValueError("Identity gap denominators disagree")
    from food_graph_audit import graph_learning_audit
    from food_authoring_registry import MARKETS as ALL_MARKETS
    pilot = pilot_report(include_claim_ids=True)
    recheck = pilot_report(RECHECK, markets=ALL_MARKETS, include_claim_ids=True)
    priority_claims = set(pilot.pop("claim_ids")) | set(recheck.pop("claim_ids"))
    db_path = ROOT / "src/tabetai/knowledge/food.db"
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        reviewed = db.execute("SELECT COUNT(*) FROM claim").fetchone()[0] if "claim" in tables else 0
        receipts = db.execute("SELECT COUNT(*) FROM review_receipt").fetchone()[0] if "review_receipt" in tables else 0
        provisional = provisional_inventory(db, now)
        trends = trend_inventory(db, now)
        graph, claim_queue = graph_learning_audit(db, as_of=now, limit=claim_limit, offset=claim_offset,
                                                  priority_claims=priority_claims)
    if sha256(db_path.read_bytes()).hexdigest() != runtime["catalog_db_sha256"]:
        raise ValueError("Catalog changed during measurement")
    return {"schema_version": 1, "scope": "knowledge_inventory_not_accuracy", "as_of": now.isoformat(),
            "runtime": runtime, "knowledge_quality": {"provisional_by_market": provisional,
                "reviewed_sql_claim_rows": reviewed, "reviewed_sql_receipt_rows": receipts,
                "candidate_packet": validate_pack(), "trend_snapshots": trends},
            "learning": {"kfpi_identity_gaps": identities, "source_pilot": pilot,
                         "source_recheck": recheck, "graph_audit": graph, "claim_review_queue": claim_queue}}
