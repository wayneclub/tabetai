"""Bounded, non-authoritative access to independently admitted cultural observations.

The optional context partition is shared by physical schemas 2 and 3. It is
not part of the reviewed SQL evidence tables, never issues a review receipt,
and never promotes a source's rights status or a draft's review status.
Only installed release bytes can expose it. Neither callers nor local
previews can grant themselves this authority.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from urllib.parse import urlsplit

from tabetai.knowledge.claims import (
    CONTEXT_PREDICATES, MAX_RESULTS, MAX_SCOPES, _id, _instant, _region, _record,
    _text, _links,
)
from tabetai.knowledge.db_schema import (
    MARKETS, MAX_PAYLOAD_BYTES, PROVISIONAL_CONTEXT_PREFIX, canonical_bytes,
    decode_json, require,
)

MAX_RECORDS = 64  # per market; at most one small, bounded context row per market
MAX_ADMISSION_AGE = timedelta(days=366)
FOOD_TYPES = frozenset(("dish_family", "dish_variant", "ingredient", "ingredient_variant"))
CONCEPTS = frozenset("context_concept:" + concept for concept in (
    "rain", "summer", "winter", "spring", "autumn", "hot", "cold", "humid", "dry",
))
# Only explicit user context or a separately verified dated holiday can match
# an occasion. These are context IDs, not new lexical food identities.
OCCASIONS = frozenset("occasion:" + name for name in (
    "new_year", "kr_boknal", "kr_seollal", "kr_chuseok", "tw_lunar_new_year",
    "tw_lantern", "tw_dragon_boat", "tw_mid_autumn",
    "jp_new_year", "us_thanksgiving", "thanksgiving",
))
RIGHTS_BASES = frozenset(("open_license", "public_domain", "independent_factual_observation"))
ADMISSION_FIELDS = frozenset(("claim_id", "claim_sha256", "source_sha256", "checked_at", "valid_until", "rights"))


def _digest(row):
    return sha256(canonical_bytes(row)).hexdigest()


def _https(value):
    if not _text(value, 2000):
        return False
    parts = urlsplit(value)
    return parts.scheme == "https" and bool(parts.hostname) and not parts.username and not parts.password


def _date(value):
    # Exact timezone-aware date from the existing evidence validator.
    return datetime.fromisoformat(_instant(value))


def _admission(admission, claim, sources, built_at):
    require(type(admission) is dict and set(admission) == ADMISSION_FIELDS
            and admission["claim_id"] == claim["id"]
            and admission["claim_sha256"] == _digest(claim)
            and type(admission["source_sha256"]) is dict
            and admission["source_sha256"] == {key: _digest(source) for key, source in sources.items()},
            "provisional admission exact row digest mismatch")
    checked, deadline, build = (_date(admission["checked_at"]), _date(admission["valid_until"]), _date(built_at))
    require(checked <= build < deadline <= checked + MAX_ADMISSION_AGE,
            "provisional admission validity window")
    rights = admission["rights"]
    require(type(rights) is list and len(rights) == len(sources) and all(
        type(row) is dict and set(row) == {"source_id", "basis", "terms_url", "evidence"}
        and row["source_id"] in sources and row["basis"] in RIGHTS_BASES
        and _https(row["terms_url"]) and _text(row["evidence"], 1000) for row in rights)
        and {row["source_id"] for row in rights} == set(sources),
        "provisional explicit rights declaration required")
    for row in rights:
        source = sources[row["source_id"]]
        _record("source", source)
        actual = source["rights"]
        require(source["kind"] == "official" and _https(source["url"]) and _text(source["publisher"])
                and actual["status"] in ("reference_only", "redistribution_approved")
                and actual["terms_url"] == row["terms_url"] and actual["checked_at"] is not None
                and _date(actual["checked_at"]) <= checked and _date(source["retrieved_at"]) <= checked
                and (source["published_at"] is None or _date(source["published_at"]) <= _date(source["retrieved_at"])),
                "provisional primary source/rights provenance")
    # This attests a selected independent factual observation, not a grant
    # to redistribute the original source, and never a human review receipt.
    return checked, deadline


def _months(claim):
    scope = claim["scope"]
    months = set(scope["months"])
    if claim["value"]["kind"] == "season":
        months = (months & set(claim["value"]["months"])) if months else set(claim["value"]["months"])
        require(bool(months), "provisional season month intersection")
    return months


def _project(claim, sources, admission, refs, market, built_at):
    _record("claim", claim)
    require(claim["id"].startswith("claim:") and claim["predicate"] in CONTEXT_PREDICATES
            and claim["basis"] == "source_statement" and claim["assertion"] in ("documented", "typical")
            and claim["confidence"] in ("tentative", "supported") and claim["review_status"] == "draft"
            and claim["reviewed_at"] is None and claim["reviewer"] is None
            and claim["legacy"] is None and not claim["supersedes"]
            and (claim["freshness"]["layer"] == "static" or
                 claim["predicate"] == "seasonal_window" and claim["freshness"]["layer"] == "slow_changing"),
            "provisional must remain a non-disputed source-statement draft")
    require(claim["subject"].split(":", 1)[0] in FOOD_TYPES and claim["subject"] in refs,
            "provisional subject requires existing approved food identity")
    pairs = _links(claim, sources)
    require(set(sources) == {key for key, _ in pairs}, "provisional sources mismatch")
    checked, deadline = _admission(admission, claim, sources, built_at)
    require(claim["verified_at"] is None or _date(claim["verified_at"]) <= checked,
            "provisional verification from future")
    require(all(claim["freshness"][key] is None or deadline <= _date(claim["freshness"][key])
                for key in ("expires_at", "next_review_at")), "provisional exceeds authored freshness")
    scope, value = claim["scope"], claim["value"]
    require(1 <= len(scope["region_ids"]) <= MAX_SCOPES
            and all(_region(region) and (region == "place:" + market.lower()
                                         or region.startswith("place:" + market.lower() + ":"))
                    for region in scope["region_ids"])
            and len(scope["conditions"]) <= MAX_SCOPES and len(claim["exceptions"]) <= MAX_SCOPES,
            "provisional region must bind exact market scope")
    obj = None
    if claim["predicate"] == "seasonal_window":
        require(value["kind"] == "season" and bool(_months(claim)), "provisional season requires explicit months")
    else:
        require(value["kind"] == "entity_ref", "provisional context requires typed object")
        obj = value["entity_id"]
        if claim["predicate"] == "associated_with_place":
            require(obj in scope["region_ids"], "provisional place association must match exact scope")
        else:
            require(obj in OCCASIONS or obj in CONCEPTS, "unknown provisional occasion or context ID")
            require(obj in OCCASIONS or bool(scope["conditions"] or scope["months"] or scope["year"]),
                    "provisional context concept requires explicit conditions or months")
    # The concept/place/occasion object is an explicit context key only.
    # It does not gain a lexical identity, food classification, or rank role.
    return {"claim": claim, "canonical_subject": refs[claim["subject"]],
            "canonical_object": obj, "sources": [sources[k] for k in claim["source_ids"]], "admission": admission}


def project_ledgers(ledgers, regional, refs, built_at):
    """Project only exact explicitly admitted rows, preserving draft bytes."""
    require(type(ledgers) is list and len(ledgers) <= len(MARKETS), "provisional ledger count")
    out = {}
    for ledger in ledgers:
        require(type(ledger) is dict and set(ledger) == {"schema_version", "status", "market", "claims"}
                and type(ledger["schema_version"]) is int and ledger["schema_version"] == 1
                and ledger["status"] == "provisional" and ledger["market"] in MARKETS,
                "provisional ledger declaration")
        market, admissions = ledger["market"], ledger["claims"]
        key = PROVISIONAL_CONTEXT_PREFIX + market
        require(key not in out and type(admissions) is list and 1 <= len(admissions) <= MAX_RECORDS,
                "provisional ledger bounds")
        base = regional[market]
        claims = {row["id"]: row for row in base["claims"]}
        sources = {row["id"]: row for row in base["sources"]}
        records = []
        for admission in admissions:
            require(type(admission) is dict and admission.get("claim_id") in claims
                    and type(admission.get("source_sha256")) is dict
                    and set(admission["source_sha256"]) <= set(sources),
                    "provisional admission references missing")
            claim = claims[admission["claim_id"]]
            linked = {id_: sources[id_] for id_ in admission["source_sha256"]}
            records.append(_project(claim, linked, admission, refs, market, built_at))
        payload = {"schema_version": 1, "status": "provisional", "market": market,
                   "records": sorted(records, key=lambda record: record["claim"]["id"])}
        validate_payload(payload, refs, market, built_at)
        require(len(canonical_bytes(payload)) <= MAX_PAYLOAD_BYTES, "provisional context byte limit")
        out[key] = payload
    return out


def validate_payload(payload, refs, market, built_at):
    """Re-derive the entire optional partition from exact embedded rows."""
    require(type(payload) is dict and set(payload) == {"schema_version", "status", "market", "records"}
            and type(payload["schema_version"]) is int and payload["schema_version"] == 1
            and payload["status"] == "provisional" and payload["market"] == market and market in MARKETS
            and type(payload["records"]) is list and 1 <= len(payload["records"]) <= MAX_RECORDS,
            "malformed provisional context payload")
    ids, propositions = set(), set()
    for row in payload["records"]:
        require(type(row) is dict and set(row) == {"claim", "canonical_subject", "canonical_object", "sources", "admission"}
                and type(row["sources"]) is list and all(type(src) is dict and _id(src.get("id")) for src in row["sources"])
                and len({src["id"] for src in row["sources"]}) == len(row["sources"]),
                "malformed provisional context row")
        claim = row["claim"]
        projected = _project(claim, {src["id"]: src for src in row["sources"]}, row["admission"], refs, market, built_at)
        require(row == projected and claim["id"] not in ids, "provisional projection or duplicate identity")
        proposition = canonical_bytes([row["canonical_subject"], claim["predicate"], claim["value"], claim["scope"]])
        require(proposition not in propositions, "duplicate provisional proposition")
        ids.add(claim["id"])
        propositions.add(proposition)
    require([row["claim"]["id"] for row in payload["records"]] == sorted(ids), "provisional order mismatch")


@dataclass(frozen=True)
class ProvisionalEvidence:
    claim: dict
    canonical_subject: str
    canonical_object: str | None
    market: str
    sources: tuple[dict, ...]
    release_sha256: str
    admission: dict
    evidence_tier: str = "provisional"


def read_context_claims(catalog, market, as_of, *, predicates=CONTEXT_PREDICATES, month=None,
                        region_ids=(), year=None, limit=24):
    require(type(market) is str and market in MARKETS
            and type(limit) is int and 1 <= limit <= MAX_RESULTS
            and type(predicates) in (tuple, list) and 1 <= len(predicates) <= len(CONTEXT_PREDICATES)
            and all(p in CONTEXT_PREDICATES for p in predicates) and len(set(predicates)) == len(predicates)
            and (month is None or type(month) is int and 1 <= month <= 12)
            and (year is None or type(year) is int and 1900 <= year <= 2200)
            and type(region_ids) in (tuple, list) and len(region_ids) <= MAX_SCOPES
            and all(_region(region) for region in region_ids), "invalid provisional context lookup")
    now = _date(as_of)
    catalog._connection()
    if not catalog.trusted_provisional_claims:
        return ()
    found = catalog._one("SELECT payload FROM context WHERE name=?", (PROVISIONAL_CONTEXT_PREFIX + market,))
    if found is None:
        return ()
    result = []
    for row in decode_json(found[0])["records"]:
        claim, admission = row["claim"], row["admission"]
        scope, months = claim["scope"], _months(claim)
        if not (_date(admission["checked_at"]) <= now < _date(admission["valid_until"])):
            continue
        if claim["predicate"] not in predicates or not set(scope["region_ids"]) & set(region_ids):
            continue
        if (months and month not in months) or (scope["year"] is not None and scope["year"] != year):
            continue
        result.append(ProvisionalEvidence(claim, row["canonical_subject"], row["canonical_object"], market,
                                          tuple(row["sources"]), catalog.db_sha256, admission))
        if len(result) == limit:
            break
    return tuple(result)
