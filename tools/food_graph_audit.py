"""Offline structural topology and pending evidence inventory for developers.

Keep canonical crosswalk rows, legacy reference edges, draft assertions, and
reviewed evidence in separate denominators. No graph metric grants authority.
"""
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json

from food_authoring_registry import MARKETS, load_authoring
from tabetai.storage.food_knowledge import _references, canonical, decode, validate_record
from tabetai.knowledge.record_schema import MAX_RECORDS


def _digest(row):
    return sha256(canonical(row).encode()).hexdigest()


def _counts(values):
    return dict(sorted(Counter(values).items()))


def _load_declared(inputs, path):
    name = path.relative_to(inputs.root).as_posix()
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != inputs.source_hashes[name]:
        raise ValueError("Authoring source changed during graph audit: " + name)
    return decode(raw.decode("utf-8"))


def weak_components(nodes, edges):
    """Count exact undirected reachability only; never infer a culinary community.

    Retain isolates as size-one components. The input edge direction is
    ignored for this structural statistic, not for any knowledge path.
    """
    adjacency = {node: set() for node in nodes}
    for a, b in edges:
        if a not in adjacency or b not in adjacency:
            raise ValueError("Component edge missing endpoint")
        if a != b:
            adjacency[a].add(b)
            adjacency[b].add(a)
    sizes, membership = [], {}
    for seed in sorted(adjacency):
        if seed in membership:
            continue
        membership[seed] = seed
        pending, size = [seed], 0
        while pending:
            node = pending.pop()
            size += 1
            for other in adjacency[node]:
                if other not in membership:
                    membership[other] = seed
                    pending.append(other)
        sizes.append(size)
    return {"scope": "undirected_structural_reachability_only",
            "components_including_isolates": len(sizes),
            "nontrivial_components": sum(size > 1 for size in sizes),
            "largest_component_nodes": max(sizes, default=0),
            "size_histogram": {str(size): n for size, n in sorted(Counter(sizes).items())}}, membership


def identity_projection(db):
    """Count only approved crosswalk edges, not aliases, parents or facts."""
    entities = dict(db.execute("SELECT id,tier FROM entity"))
    refs = dict(db.execute("SELECT r.id,e.id FROM ref r JOIN entity e ON e.pk=r.canonical_pk"))
    rows = db.execute("""SELECT e.id,o.id,rr.payload FROM relation rr
        JOIN entity e ON e.pk=rr.core_pk LEFT JOIN ref r ON r.pk=rr.old_ref_pk
        LEFT JOIN entity o ON o.pk=r.canonical_pk""")
    counts, edges, degree = Counter(), set(), Counter()
    self_rows = absent_rows = 0
    for src, dst, raw in rows:
        relation = json.loads(raw)["relation"]
        counts[relation] += 1
        if dst is None:
            if relation != "none":
                raise ValueError("Missing crosswalk endpoint")
            absent_rows += 1
        elif src == dst:
            if relation != "same":
                raise ValueError("Non-identity crosswalk self edge")
            self_rows += 1
        else:
            if relation not in {"broader", "narrower", "related"} or (src, dst, relation) in edges:
                raise ValueError("Invalid non-self crosswalk edge")
            edges.add((src, dst, relation))
            degree.update((src, dst))
    components, membership = weak_components(entities, ((a,b) for a,b,_ in edges))
    markets = {}
    for market, raw in db.execute("SELECT id, config FROM market ORDER BY id"):
        picks = set(json.loads(raw)["picks"])
        if not picks <= entities.keys():
            raise ValueError("Market pick without identity")
        induced = {(a,b,r) for a,b,r in edges if a in picks and b in picks}
        by_pick, _ = weak_components(picks, ((a,b) for a,b,_ in induced))
        markets[market] = {"configured_guide_picks": len(picks),
                           "crosswalk_connected_picks": len(picks & degree.keys()),
                           "crosswalk_isolated_picks": len(picks - degree.keys()),
                           "global_weak_components_touched_by_picks": len({membership[key] for key in picks}),
                           "induced_pick_nonself_edges": len(induced),
                           "induced_pick_weak_components": by_pick}
    return {"scope": "canonical_crosswalk_only", "nodes": len(entities), "node_tiers": _counts(entities.values()),
            "reference_rows": len(refs), "crosswalk_rows": sum(counts.values()),
            "crosswalk_relation_rows": dict(sorted(counts.items())), "same_self_rows": self_rows,
            "none_rows": absent_rows, "nonself_edges": len(edges), "connected_nodes": len(degree),
            "isolate_nodes": len(entities) - len(degree),
            "connected_node_tiers": _counts(entities[key] for key in degree),
            "weak_components": components,
            "edge_counts": _counts(rel for _, _, rel in edges),
            "top_degree": [{"id": key, "degree": n} for key, n in
                           sorted(degree.items(), key=lambda pair: (-pair[1], pair[0]))[:10]],
            "guide_pick_crosswalk_by_market": markets}


def legacy_projection(topology):
    """Legacy Japanese topology is reference material, not reviewed SQLite edges."""
    nodes = {row["id"]: row["type"] for row in topology["nodes"]}
    if len(nodes) != len(topology["nodes"]):
        raise ValueError("Duplicate legacy node ID")
    triples = {(edge["from"], edge["to"], edge["rel"]) for edge in topology["edges"]}
    endpoints = {key for source, target, _ in triples for key in (source, target)}
    if not endpoints <= nodes.keys():
        raise ValueError("Legacy topology missing endpoint")
    components, _ = weak_components(nodes, ((a,b) for a,b,_ in triples))
    return {"scope": "legacy_reference_only", "market": "JP", "nodes": len(nodes),
            "node_types": _counts(nodes.values()), "raw_edges": len(topology["edges"]),
            "unique_triples": len(triples), "duplicate_triple_rows": len(topology["edges"]) - len(triples),
            "connected_nodes": len(endpoints), "isolate_nodes": len(nodes) - len(endpoints),
            "weak_components": components,
            "edge_counts": _counts(rel for _, _, rel in triples)}


def _sources_and_claims(ledgers):
    """Use the existing record schema; this cannot accept or mint a receipt."""
    ids, result = set(), []
    for ledger, digest in ledgers:
        market = ledger["market"]
        if market not in MARKETS or ledger["status"] != "draft" or ledger["schema_version"] != 1:
            raise ValueError("Not a registered draft ledger")
        sources = {}
        for kind in ("source", "claim"):
            for row in ledger[kind + "s"]:
                if len(ids) >= MAX_RECORDS or validate_record(kind, row) or row["id"] in ids:
                    raise ValueError("Malformed or duplicate regional record")
                ids.add(row["id"])
                if kind == "source":
                    sources[row["id"]] = row
        for row in ledger["claims"]:
            source_ids = set(row["source_ids"])
            if (row["review_status"] != "draft" or any(row[field] is not None for field in (
                    "reviewer", "reviewed_at", "verified_at")) or not source_ids
                    or source_ids != {edge["source_id"] for edge in row["evidence"]}
                    or not source_ids <= sources.keys()):
                raise ValueError("Candidate evidence boundary violated")
            if any(sources[key]["rights"]["status"] == "redistribution_approved"
                   and not sources[key]["content_hash"] for key in source_ids):
                raise ValueError("Catalogue metadata is not acquired evidence")
        result.append((market, digest, sources, ledger["claims"]))
    if {entry[0] for entry in result} != set(MARKETS) or len(result) != len(MARKETS):
        raise ValueError("Regional review inventory mismatch")
    return result


def claim_review_queue(db, ledgers, *, as_of, limit=0, offset=0, priority_claims=()):
    if (type(limit) is not int or type(offset) is not int or not 0 <= limit <= 40
            or not 0 <= offset <= MAX_RECORDS or (offset and not limit)):
        raise ValueError("Invalid bounded claim review page")
    if not isinstance(as_of, datetime) or as_of.tzinfo is None:
        raise ValueError("Claim review requires an offset-aware audit instant")
    refs = dict(db.execute("SELECT r.id,e.id FROM ref r JOIN entity e ON e.pk=r.canonical_pk"))
    # The installed v3 tier can eventually contain a separately accepted
    # counterpart. A shared ID is not proof of the same source/scope/receipt.
    has_claims = db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='claim'").fetchone()
    reviewed_ids = {row[0] for row in db.execute("SELECT id FROM claim")} if has_claims else set()
    queue, all_sources, referenced_sources, blocker_counts, market_stats = [], {}, set(), Counter(), {}
    priorities = set(priority_claims)
    for market, ledger_sha, sources, claims in _sources_and_claims(ledgers):
        all_sources.update(sources)
        by_market = []
        for claim in claims:
            key = claim["id"]
            used = set(claim["source_ids"])
            referenced_sources.update(used)
            # Unlike value refs, scope region identifiers are scoped strings in
            # claim_scope. Their absence from v2 ref is not a failed FK.
            endpoints = {claim["subject"], *_references(claim["value"])}
            unresolved = sorted(endpoints - refs.keys())
            blockers = ["independent_review_receipt_required"]
            if unresolved:
                blockers.append("unresolved_exact_catalog_reference")
            if key in reviewed_ids:
                blockers.append("reviewed_counterpart_requires_reconciliation")
            if claim["confidence"] not in {"supported", "strong"}:
                blockers.append("confidence_review_required")
            deadlines = [datetime.fromisoformat(claim["freshness"][field].replace("Z", "+00:00"))
                         for field in ("expires_at", "next_review_at") if claim["freshness"][field] is not None]
            if not deadlines or min(deadlines) <= as_of:
                blockers.append("reviewed_freshness_window_required")
            if any(sources[s]["rights"]["status"] != "redistribution_approved" for s in used):
                blockers.append("source_rights_review_required")
            if any(not sources[s]["content_hash"] for s in used):
                blockers.append("source_content_digest_missing")
            if not claim["scope"]["region_ids"]:
                blockers.append("scope_review_required")
            if claim["assertion"] in {"possible", "disputed"} or claim["basis"] != "source_statement":
                blockers.append("interpretation_review_required")
            if claim["predicate"] in {"uses_ingredient", "may_use_ingredient", "contrasts_with"}:
                blockers.append("ingredient_or_contrast_requires_specific_variant_review")
            blocker_counts.update(blockers)
            # Prioritize a new source observation, then existing evidence of a
            # possible claim or variant. Stable market/ID order in each band.
            priority = (0 if key in priorities else 1 if claim["predicate"] in {
                "contextual_affinity", "seasonal_window", "variant_of", "contrasts_with"}
                else 2 if claim["subject"] in unresolved or claim["predicate"] in {
                    "uses_ingredient", "may_use_ingredient", "uses_technique"} else 3)
            row = {"market": market, "claim_id": key, "claim_sha256": _digest(claim), "ledger_sha256": ledger_sha,
                   "subject": claim["subject"], "predicate": claim["predicate"], "value_kind": claim["value"]["kind"],
                   "value": claim["value"], "scope": claim["scope"], "freshness": claim["freshness"],
                   "exceptions": claim["exceptions"],
                   "basis": claim["basis"], "assertion": claim["assertion"], "confidence": claim["confidence"],
                   "review_status": "draft", "receipt_status": ("counterpart_exists_not_compared" if key in reviewed_ids
                       else "not_reviewed"), "priority": priority,
                   "p5_frozen": ":p5-" in key, "unresolved_reference_ids": unresolved,
                   "scope_region_ids_without_catalog_ref": sorted(set(claim["scope"]["region_ids"]) - refs.keys()),
                   "canonical_ref_matches": {k: refs[k] for k in sorted(endpoints & refs.keys())},
                   "source_records": [{"id": s, "source_sha256": _digest(sources[s]),
                                       "url": sources[s]["url"], "publisher": sources[s]["publisher"],
                                       "rights_status": sources[s]["rights"]["status"],
                                       "recorded_content_sha256": sources[s]["content_hash"],
                                       "locators": sorted(e["locator"] for e in claim["evidence"] if e["source_id"] == s)}
                                      for s in sorted(used)],
                   "blockers": blockers, "runtime_admission": False}
            queue.append(row)
            by_market.append(row)
        market_stats[market] = {"draft_claims": len(by_market), "source_rows": len(sources),
                                "p5_frozen_claims": sum(row["p5_frozen"] for row in by_market),
                                "claims_with_unresolved_references": sum(bool(row["unresolved_reference_ids"])
                                                                          for row in by_market),
                                "predicate_counts": _counts(row["predicate"] for row in by_market)}
    queue.sort(key=lambda row: (row["priority"], row["market"], row["claim_id"]))
    return {"status": "candidate_only_not_reviewed", "scope": "registered_regional_draft_claims",
            "draft_claims": len(queue), "p5_frozen_claims": sum(row["p5_frozen"] for row in queue),
            "source_rows": len(all_sources), "referenced_source_rows": len(referenced_sources),
            "recorded_content_digest_source_rows": sum(bool(source["content_hash"]) for source in all_sources.values()),
            "source_rights_counts": _counts(source["rights"]["status"] for source in all_sources.values()),
            "basis_counts": _counts(row["basis"] for row in queue), "assertion_counts": _counts(row["assertion"] for row in queue),
            "confidence_counts": _counts(row["confidence"] for row in queue),
            "reviewed_claims": 0, "issued_review_receipts": 0, "runtime_admissions": 0,
            "reviewed_sql_counterpart_ids": sum(row["claim_id"] in reviewed_ids for row in queue),
            "as_of": as_of.isoformat(),
            "by_market": market_stats, "blocker_counts": dict(sorted(blocker_counts.items())),
            "queue_sha256": _digest(queue), "queue_offset": offset, "queue_limit": limit,
            "review_queue": queue[offset:offset + limit]}


def graph_learning_audit(db, *, as_of, limit=0, offset=0, priority_claims=()):
    inputs = load_authoring()
    topology = _load_declared(inputs, inputs.topology_path)
    ledgers = [(_load_declared(inputs, path), inputs.source_hashes[path.relative_to(inputs.root).as_posix()])
               for path in inputs.regional_paths]
    return {"scope": "structural_inventory_not_reasoning_quality", "authoring_sha256": inputs.source_digest,
            "identity_projection": identity_projection(db),
            "legacy_japan_reference": legacy_projection(topology)}, claim_review_queue(
                db, ledgers, as_of=as_of, limit=limit, offset=offset, priority_claims=priority_claims)
