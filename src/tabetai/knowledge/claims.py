"""V3 reviewed-claim projection and bounded evidence reads.

This is the physical projection of the existing v2 claim/source authoring
contract. The outer ledger declares a market, not a second culinary ontology.
Only explicit reviewed, redistribution-approved records can enter this tier;
a preview never gains authority from its self-asserted review metadata.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
from hashlib import sha256
import re

from tabetai.knowledge.db_schema import (
    CatalogError, MARKETS, MAX_PAYLOAD_BYTES, V3_COUNT_LIMITS, V3_TABLES,
    canonical_bytes, decode_json, hash_ok, require,
)

MAX_RESULTS = 64
MAX_LINKS = 16
MAX_SCOPES = 32
CONTEXT_PREDICATES = ("contextual_affinity", "seasonal_window", "associated_with_place")
_REGION = re.compile(r"place:[a-z0-9][a-z0-9_.:-]{0,159}\Z")
_ID = re.compile(r"[a-z][a-z0-9_]*:[a-z0-9][a-z0-9_.:-]{0,159}\Z")
REVIEW_CHECKS = ("conflicts_resolved", "locators_checked", "redistribution_rights_checked", "source_identity_checked")
TREND_METRICS = {
    "search_interest_index": ("search_interest", "index"),
    "search_yoy_ratio": ("search_interest", "ratio"),
    "reported_sales": ("reported_sales", "count"),
    "observed_orders": ("observed_orders", "count"),
}


def _json(value):
    result = canonical_bytes(value)
    require(len(result) <= MAX_PAYLOAD_BYTES, "reviewed record byte limit")
    return result.decode("utf-8")


def _instant(value):
    if type(value) is not str or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})", value):
        raise CatalogError("reviewed timestamp must include an offset")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat(
            timespec="microseconds")
    except (ValueError, OverflowError) as error:
        raise CatalogError("invalid reviewed timestamp") from error


def _text(value, limit=4000):
    return type(value) is str and 0 < len(value.strip()) <= limit and len(value) <= limit and value.isprintable()


def _id(value):
    return type(value) is str and _ID.fullmatch(value)


def _region(value):
    return type(value) is str and _REGION.fullmatch(value)


def _record(kind, row):
    # Reuse the existing authored record schema and semantic checks. The
    # dependency is lazy: v2 guide/resolve does not need the old corpus loader.
    from tabetai.knowledge.record_schema import validate_record
    require(type(row) is dict and type(row.get("schema_version")) is int and row["schema_version"] == 2
            and not validate_record(kind, row), f"invalid reviewed {kind} record")
    _json(row)


def _source(source, built_at):
    _record("source", source)
    rights = source["rights"]
    require(source["kind"] in ("official", "venue", "publication")
            and _text(source["publisher"]) and source["url"]
            and hash_ok(source["content_hash"])
            and rights["status"] == "redistribution_approved" and _text(rights["attribution"]),
            "reviewed source requires attributable redistribution approval and digest")
    retrieved = _instant(source["retrieved_at"])
    checked = _instant(rights["checked_at"])
    require(retrieved <= built_at and checked <= built_at
            and (source["published_at"] is None or _instant(source["published_at"]) <= retrieved),
            "reviewed source chronology")
    return max(retrieved, checked)


def _links(row, sources):
    ids, evidence = row["source_ids"], row["evidence"]
    require(type(ids) is list and 1 <= len(ids) <= MAX_LINKS and all(_id(key) for key in ids) and len(set(ids)) == len(ids)
            and type(evidence) is list and 1 <= len(evidence) <= MAX_LINKS
            and all(type(e) is dict and set(e) == {"source_id", "locator"}
                    and _text(e["locator"]) and type(e["source_id"]) is str for e in evidence),
            "reviewed evidence bounds")
    pairs = sorted((e["source_id"], e["locator"]) for e in evidence)
    require(len(set(pairs)) == len(pairs) and set(ids) == {key for key, _ in pairs}
            and set(ids) <= set(sources), "reviewed evidence references")
    return pairs


def _review(row, links, source_dates, built_at):
    require(row["review_status"] == "reviewed" and _text(row["reviewer"]),
            "reviewed metadata required")
    verified, reviewed = _instant(row["verified_at"]), _instant(row["reviewed_at"])
    require(verified <= reviewed <= built_at, "review chronology")
    require(all(_instant(s["retrieved_at"]) <= verified for s in links),
            "source retrieved after claim verification")
    return max(reviewed, *(source_dates[s["id"]] for s in links))


def _canonical_ref(refs, id_):
    require(_id(id_) and id_ in refs, "reviewed entity not in approved identity registry")
    return refs[id_]


def _check_aux_entities(value, refs):
    # Nested typed values reference the same catalog, not a parallel entity index.
    for key in ("ingredient_id",):
        if value.get(key) is not None:
            _canonical_ref(refs, value[key])
    for key in ("aroma_ids", "texture_ids"):
        items = value.get(key, [])
        require(len(items) <= MAX_SCOPES, "reviewed value bounds")
        for id_ in items:
            _canonical_ref(refs, id_)


def _claim(row, market, refs, sources, source_dates, built_at):
    _record("claim", row)
    require(row["id"].startswith("claim:") and row["basis"] in ("source_statement", "expert_description")
            and row["assertion"] != "disputed" and row["confidence"] in ("supported", "strong")
            and row["legacy"] is None and row["predicate"] != "legacy_relation",
            "draft, disputed or inferred claim cannot be published")
    scope = row["scope"]
    require(len(scope["region_ids"]) <= MAX_SCOPES and all(_region(x) for x in scope["region_ids"])
            and len(scope["conditions"]) <= MAX_SCOPES and len(row["exceptions"]) <= MAX_SCOPES
            and len(row["supersedes"]) <= MAX_LINKS, "reviewed scope bounds")
    for condition in scope["conditions"]:
        require(len(condition["intent_path"]) <= 100 and
                (type(condition["value"]) is not list or len(condition["value"]) <= MAX_SCOPES),
                "reviewed condition bounds")
    subject = _canonical_ref(refs, row["subject"])
    value = row["value"]
    object_pk = _canonical_ref(refs, value["entity_id"]) if value["kind"] == "entity_ref" else None
    _check_aux_entities(value, refs)
    pairs = _links(row, sources)
    starts = _review(row, [sources[key] for key in row["source_ids"]], source_dates, built_at)
    deadlines = [_instant(row["freshness"][key]) for key in ("expires_at", "next_review_at")
                 if row["freshness"][key] is not None]
    require(bool(deadlines) and min(deadlines) > starts, "reviewed freshness window")
    # Regions are OR; month/year and each condition are AND. Distinct claims
    # express alternative scope groups without guessing geographic ancestry.
    months = set(scope["months"])
    if value["kind"] == "season":
        require(bool(scope["region_ids"]), "seasonal claim requires explicit region")
        months = (months & set(value["months"])) if months else set(value["months"])
        require(bool(months), "empty seasonal month intersection")
    mask = sum(1 << (month - 1) for month in months)
    return (subject, row["predicate"], object_pk, market, starts, min(deadlines)), pairs, mask


def _trend(row, market, refs, sources, source_dates, built_at):
    fields = {"id", "entity_id", "region_id", "metric", "basis", "unit", "value", "coverage",
              "window_start", "window_end", "observed_at", "expires_at", "verified_at",
              "reviewed_at", "reviewer", "review_status", "source_ids", "evidence"}
    require(type(row) is dict and set(row) == fields and _id(row["id"]) and row["id"].startswith("trend:")
            and (row["region_id"] is None or _region(row["region_id"]))
            and type(row["metric"]) is str and TREND_METRICS.get(row["metric"]) == (row["basis"], row["unit"])
            and type(row["value"]) in (int, float) and math.isfinite(row["value"]) and 0 <= row["value"] <= 2**53 - 1
            and _text(row["coverage"], 1000), "invalid trend observation")
    _json(row)
    if row["unit"] == "index":
        require(row["value"] <= 100, "trend index outside range")
    if row["unit"] == "count":
        require(type(row["value"]) is int, "trend count must be integral")
    subject = _canonical_ref(refs, row["entity_id"])
    pairs = _links(row, sources)
    starts = _review(row, [sources[key] for key in row["source_ids"]], source_dates, built_at)
    window_start, window_end, observed, end = (_instant(row[key]) for key in
        ("window_start", "window_end", "observed_at", "expires_at"))
    require(window_start < window_end <= observed <= _instant(row["verified_at"]) and end > starts,
            "trend observation chronology")
    return (subject, market, row["region_id"] or "", row["metric"], starts, end), pairs


def review_inventory(ledger):
    """Hash exact canonical rows for a reviewer; never produce acceptance."""
    result = {}
    for field in ("sources", "claims", "trends"):
        rows = ledger[field]
        require(type(rows) is list and all(type(row) is dict and _id(row.get("id")) for row in rows)
                and len({row["id"] for row in rows}) == len(rows), "invalid review inventory")
        result[field] = {row["id"]: sha256(canonical_bytes(row)).hexdigest() for row in rows}
    return result


def _receipt(ledger, built_at):
    receipt = ledger["review_receipt"]
    require(type(receipt) is dict and set(receipt) == {"schema_version", "reviewer", "reviewed_at",
                                                    "checks", "sources", "claims", "trends"}
            and type(receipt["schema_version"]) is int and receipt["schema_version"] == 1
            and _id(receipt["reviewer"]) and receipt["reviewer"].startswith("reviewer:")
            and receipt["checks"] == list(REVIEW_CHECKS), "explicit reviewed acceptance receipt required")
    checked = _instant(receipt["reviewed_at"])
    require(checked <= built_at, "future review receipt")
    expected = review_inventory(ledger)
    require(all(receipt[key] == ids for key, ids in expected.items()), "review receipt row digest mismatch")
    # No automatic human attestation: the compiler validates the exact
    # declaration, not the reviewer's external authority or source truth.
    return checked, sha256(canonical_bytes([ledger["market"], receipt])).hexdigest(), _json(receipt)


def project_ledgers(ledgers, refs, built_at):
    """Validate exact declared rows then derive indexed SQL tuples.

    Never inspect drafts, evaluate a review, fetch a source or infer geography.
    A reviewed declaration is editorial provenance, not independent proof.
    """
    ceiling = _instant(built_at)
    sources, source_dates, claims, trends = {}, {}, {}, {}
    accepted, receipt_rows = {}, {}
    require(type(ledgers) is list and len(ledgers) <= 256, "reviewed ledger count")
    for ledger in ledgers:
        require(type(ledger) is dict and set(ledger) == {"schema_version", "status", "market", "sources", "claims", "trends", "review_receipt"}
                and type(ledger["schema_version"]) is int and ledger["schema_version"] == 1
                and ledger["status"] == "reviewed" and ledger["market"] in MARKETS
                and all(type(ledger[key]) is list for key in ("sources", "claims", "trends")),
                "invalid reviewed ledger")
        receipt_date, receipt_id, receipt_payload = _receipt(ledger, ceiling)
        require(receipt_id not in receipt_rows, "duplicate review receipt")
        receipt_rows[receipt_id] = (receipt_id, ledger["market"], ledger["review_receipt"]["reviewer"],
                                    receipt_date, receipt_payload)
        for source in ledger["sources"]:
            source_date = _source(source, ceiling)
            require(receipt_date >= source_date, "receipt predates source review")
            id_ = source["id"]
            require(id_.startswith("source:") and (id_ not in sources or sources[id_] == source),
                    "conflicting reviewed source")
            sources[id_] = source
            source_dates[id_] = min(receipt_date, source_dates.get(id_, receipt_date))
        for key, target in (("claims", claims), ("trends", trends)):
            for row in ledger[key]:
                require(type(row) is dict and _id(row.get("id")) and row["id"] not in target,
                        "duplicate or invalid reviewed identity")
                require(_instant(row.get("reviewed_at")) <= receipt_date, "receipt predates record review")
                target[row["id"]] = (ledger["market"], row)
                accepted[row["id"]] = receipt_date, receipt_id
        require(len(sources) <= V3_COUNT_LIMITS["source"] and len(claims) <= V3_COUNT_LIMITS["claim"]
                and len(trends) <= V3_COUNT_LIMITS["trend_snapshot"], "reviewed inventory limit")
    require(bool(receipt_rows) and bool(claims or trends), "reviewed v3 must contain accepted evidence")
    out = {table: [] for table in V3_TABLES}
    out["review_receipt"] = list(receipt_rows.values())
    compiled, superseded, used_sources = {}, {}, set()
    for id_, (market, row) in claims.items():
        cols, pairs, mask = _claim(row, market, refs, sources, source_dates, ceiling)
        starts = max(cols[4], accepted[id_][0])
        require(starts < cols[5], "claim expired before accepted review")
        compiled[id_] = (*cols[:4], starts, cols[5]), pairs, mask
        used_sources.update(row["source_ids"])
    seen = {}
    for id_, (market, row) in claims.items():
        cols, pairs, mask = compiled[id_]
        # A supersession must preserve canonical subject/predicate and scope;
        # chronology forbids a cycle, even across separately declared ledgers.
        for predecessor in row["supersedes"]:
            require(predecessor in compiled, "dangling claim supersession")
            old_cols = compiled[predecessor][0]
            old = claims[predecessor][1]
            require(cols[0:2] == old_cols[0:2] and market == old_cols[3]
                    and row["scope"] == old["scope"] and cols[4] >= old_cols[4]
                    and _instant(row["reviewed_at"]) > _instant(old["reviewed_at"])
                    and predecessor not in superseded, "invalid claim supersession")
            superseded[predecessor] = cols[4]
        # The same canonical proposition and scope must not have two active
        # copies. Different superseded records retain historical provenance.
        key = _json([cols[0], cols[1], cols[2], row["value"] if cols[2] is None else None,
                     market, row["scope"]])
        seen.setdefault(key, []).append(id_)
    require(all(sum(id_ not in superseded for id_ in ids) <= 1 for ids in seen.values()),
            "duplicate canonical reviewed proposition")
    for id_, (market, row) in claims.items():
        cols, pairs, mask = compiled[id_]
        out["claim"].append((id_, *cols, superseded.get(id_), accepted[id_][1], _json(row)))
        out["claim_source"].extend((id_, *pair) for pair in pairs)
        scope = row["scope"]
        out["claim_scope"].append((id_, scope["year"], mask, _json(scope["region_ids"]), _json(scope["conditions"])))
        if row["predicate"] in CONTEXT_PREDICATES:
            months = [m for m in range(1, 13) if mask & (1 << (m - 1))] if mask else [0]
            regions = scope["region_ids"] or [""]
            out["context_link"].extend((market, row["predicate"], month, region, id_, cols[2] or cols[0])
                                       for month in months for region in regions)
            require(len(out["context_link"]) <= V3_COUNT_LIMITS["context_link"], "context projection limit")
    for id_, (market, row) in trends.items():
        cols, pairs = _trend(row, market, refs, sources, source_dates, ceiling)
        starts = max(cols[4], accepted[id_][0])
        require(starts < cols[5], "trend expired before accepted review")
        out["trend_snapshot"].append((id_, *cols[:4], starts, cols[5], accepted[id_][1], _json(row)))
        out["trend_source"].extend((id_, *pair) for pair in pairs)
        used_sources.update(row["source_ids"])
    require(set(sources) == used_sources, "unreferenced reviewed source")
    out["source"] = [(id_, _json(row)) for id_, row in sources.items()]
    for table, rows in out.items():
        require(len(rows) <= V3_COUNT_LIMITS[table], "reviewed projection limit")
        rows.sort()
    return out


def insert_projection(db, rows):
    # FK-safe iteration order defined in V3_TABLES.
    for table in V3_TABLES:
        if rows[table]:
            db.executemany(f"INSERT INTO {table} VALUES(" + ",".join("?" for _ in rows[table][0]) + ")", rows[table])


def validate_projection(db, built_at):
    """Independently rederive projections from validated authored payloads."""
    refs = dict(db.execute("SELECT id,canonical_pk FROM ref"))
    sources = {id_: decode_json(raw) for id_, raw in db.execute("SELECT id,payload FROM source")}
    payloads = {"sources": sources}
    for key, table in (("claims", "claim"), ("trends", "trend_snapshot")):
        payloads[key] = {id_: decode_json(raw) for id_, raw in db.execute(f"SELECT id,payload FROM {table}")}
    ledgers = []
    for _, market, raw in db.execute("SELECT id,market,payload FROM review_receipt"):
        receipt = decode_json(raw)
        require(type(receipt) is dict and all(type(receipt.get(key)) is dict
                and set(receipt[key]) <= set(payloads[key]) for key in payloads),
                "review receipt references")
        ledger = {"schema_version": 1, "status": "reviewed", "market": market, "review_receipt": receipt}
        ledger.update({key: [payloads[key][id_] for id_ in receipt[key]] for key in payloads})
        ledgers.append(ledger)
    expected = project_ledgers(ledgers, refs, built_at)
    for table, order in V3_TABLES.items():
        require(list(db.execute(f"SELECT * FROM {table} ORDER BY {order}")) == expected[table],
                "reviewed projection mismatch")


@dataclass(frozen=True)
class ClaimEvidence:
    claim: dict
    canonical_subject: str
    canonical_object: str | None
    market: str
    sources: tuple[dict, ...]
    release_sha256: str
    receipt_sha256: str
    receipt_reviewer: str
    receipt_reviewed_at: str

    @property
    def scope(self):
        return self.claim["scope"]


@dataclass(frozen=True)
class TrendEvidence:
    trend: dict
    canonical_subject: str
    market: str
    sources: tuple[dict, ...]
    release_sha256: str
    receipt_sha256: str
    receipt_reviewer: str
    receipt_reviewed_at: str


def _query_args(catalog, market, as_of, limit):
    require(type(market) is str and market in MARKETS and type(limit) is int and 1 <= limit <= MAX_RESULTS,
            "invalid evidence query bounds")
    instant = _instant(as_of)
    # Honor preview revocation even on empty results; no local preview may
    # assert reviewed facts independently of the installed release.
    catalog._connection()
    return instant, catalog.trusted_reviewed_claims


def _hydrate(catalog, rows, *, trend=False):
    if not rows:
        return ()
    payloads = [decode_json(row[-1]) for row in rows]
    source_ids = sorted({key for p in payloads for key in p["source_ids"]})
    # Bounded by MAX_RESULTS * MAX_LINKS; split for SQLite builds with older
    # parameter ceilings. No read outside this selected candidate batch.
    sources = {}
    for base in range(0, len(source_ids), 256):
        chunk = source_ids[base:base + 256]
        sql = "SELECT id,payload FROM source WHERE id IN (" + ",".join("?" for _ in chunk) + ")"
        sources.update((key, decode_json(raw)) for key, raw in catalog._rows(sql, chunk))
    result = []
    for row, payload in zip(rows, payloads):
        linked = tuple(sources[key] for key in payload["source_ids"])
        if trend:
            result.append(TrendEvidence(payload, row[0], row[1], linked, catalog.db_sha256, *row[2:5]))
        else:
            result.append(ClaimEvidence(payload, row[0], row[1], row[2], linked, catalog.db_sha256, *row[3:6]))
    return tuple(result)


_CLAIM_SELECT = """SELECT entity.id,other.id,c.market,r.id,r.reviewer,r.reviewed_at,c.payload FROM claim c
    JOIN entity ON entity.pk=c.subject_pk LEFT JOIN entity other ON other.pk=c.object_pk
    JOIN review_receipt r ON r.id=c.receipt_id"""
_CURRENT = """c.valid_from<=? AND c.valid_until>? AND (c.superseded_at IS NULL OR c.superseded_at>?)"""


def read_claims(catalog, *, subject=None, predicate=None, object_id=None, market, as_of, limit=24):
    require(subject is not None or object_id is not None, "evidence lookup requires a canonical subject or object")
    require(all(key is None or _text(key, 180) for key in (subject, predicate, object_id)), "invalid evidence key")
    instant, trusted = _query_args(catalog, market, as_of, limit)
    if not trusted:
        return ()
    conditions, args = ["c.market=?", _CURRENT], [market, instant, instant, instant]
    # Resolve canonical keys directly via the existing indexed entity table;
    # an alias cannot silently become evidence for a different identity.
    for key, column in ((subject, "subject_pk"), (object_id, "object_pk")):
        if key is not None:
            conditions.append(f"c.{column}=(SELECT pk FROM entity WHERE id=?)")
            args.append(key)
    if predicate is not None:
        conditions.append("c.predicate=?")
        args.append(predicate)
    # Select IDs before loading authored payloads and receipt provenance.
    select = ("WITH selected AS (SELECT c.id FROM claim c WHERE " + " AND ".join(conditions)
              + " ORDER BY c.id LIMIT ?) " + _CLAIM_SELECT + " JOIN selected ON selected.id=c.id ORDER BY c.id")
    rows = catalog._rows(select, (*args, limit))
    return _hydrate(catalog, rows)


def read_context_claims(catalog, market, as_of, *, predicates=CONTEXT_PREDICATES[:2], month=None,
                        region_ids=(), year=None, limit=24):
    require(type(predicates) in (tuple, list) and 1 <= len(predicates) <= len(CONTEXT_PREDICATES)
            and all(p in CONTEXT_PREDICATES for p in predicates) and len(set(predicates)) == len(predicates)
            and (month is None or type(month) is int and 1 <= month <= 12)
            and (year is None or type(year) is int and 1900 <= year <= 2200)
            and type(region_ids) in (tuple, list) and len(region_ids) <= MAX_SCOPES
            and all(_region(region) for region in region_ids), "invalid context lookup")
    instant, trusted = _query_args(catalog, market, as_of, limit)
    if not trusted:
        return ()
    # Indexed region/month alternatives, then deduplicate IDs before hydrating
    # the bounded result batch. Empty scope is explicitly global within market.
    # A missing region/month/year never matches a restricted scope.
    regions = ("", *dict.fromkeys(region_ids))
    select = """WITH selected AS (
        SELECT DISTINCT x.claim_id FROM context_link x
        JOIN claim c ON c.id=x.claim_id JOIN claim_scope s ON s.claim_id=c.id
        WHERE x.market=? AND x.predicate IN (""" + ",".join("?" for _ in predicates) + """)
        AND x.month IN (0,?) AND x.region_id IN (""" + ",".join("?" for _ in regions) + """)
        AND (s.year IS NULL OR s.year=?) AND """ + _CURRENT + """
        ORDER BY x.claim_id LIMIT ?) """ + _CLAIM_SELECT + " JOIN selected ON selected.claim_id=c.id ORDER BY c.id"
    rows = catalog._rows(select, (market, *predicates, month or 0, *regions, year, instant, instant, instant, limit))
    return _hydrate(catalog, rows)


def read_trends(catalog, market, as_of, *, region_id=None, limit=12):
    require(region_id is None or _region(region_id), "invalid trend scope")
    instant, trusted = _query_args(catalog, market, as_of, limit)
    if not trusted:
        return ()
    # Market-wide observations do not inherit a city's name. Caller sees the
    # exact region scope, and can explicitly request matching local records.
    rows = catalog._rows("""SELECT e.id,t.market,r.id,r.reviewer,r.reviewed_at,t.payload FROM trend_snapshot t
        JOIN entity e ON e.pk=t.entity_pk JOIN review_receipt r ON r.id=t.receipt_id WHERE t.market=? AND t.region_id IN ('',?)
        AND t.valid_from<=? AND t.expires_at>? ORDER BY t.id LIMIT ?""",
        (market, region_id or "", instant, instant, limit))
    return _hydrate(catalog, rows, trend=True)
