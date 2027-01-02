"""Release-pinned, read-only food evidence paths. No graph-derived menu facts.

This is an opt-in shadow read, not a ranking or recommendation engine.
Only a tiny set of directional, typed paths can be assembled. Every edge
retains its original claim, scope and source provenance, never a new claim.
"""
from dataclasses import replace
import json
import sqlite3

from tabetai.application.food.context_guidance import read_context_guidance
from tabetai.domain.food import claim_readiness
from tabetai.domain.food_policy import DIMENSIONS, scope_state
from tabetai.knowledge.catalog import CatalogError

MAX_HOPS = 2
MAX_FANOUT = 6
MAX_VISITED = 32
MAX_PATHS = 3
MAX_BYTES = 12000
MAX_QUERIES = 24
DISH = frozenset(("dish_family", "dish_variant"))
INGREDIENT = frozenset(("ingredient", "ingredient_variant"))
SEEDS = DISH | INGREDIENT


def _bytes(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def _kind(identity):
    return identity.partition(":")[0] if identity else None


def _typed(row):
    """Check authored endpoint types, not the spelling of the canonical key."""
    claim = row.claim
    predicate, value = claim["predicate"], claim["value"]
    subject_kind = _kind(claim["subject"])
    object_kind = _kind(value.get("entity_id"))
    if predicate == "variant_of":
        return subject_kind == "dish_variant" and object_kind in DISH
    if predicate == "uses_ingredient":
        return subject_kind in DISH and object_kind in INGREDIENT
    if predicate == "uses_technique":
        return subject_kind in DISH and object_kind == "technique"
    if predicate == "substitutable_for":
        return subject_kind in DISH and object_kind in DISH
    if predicate == "seasonal_window":
        return (subject_kind in SEEDS and value["kind"] == "season"
                and row.canonical_object is None and bool(claim["scope"]["region_ids"]))
    if predicate == "has_sensory_profile":
        return (subject_kind in DISH and value["kind"] == "sensory"
                and row.canonical_object is None)
    return False


def _applicable(row, context, release, unknowns):
    """Reuse the scoped policy and the catalog's reviewed/rights/time gates.

    Conditional generalized graph paths are intentionally withheld in v1;
    the established context advice engine owns weather/occasion conditions.
    """
    c = row.claim
    if row.market != context.market or row.release_sha256 != release:
        unknowns.add("graph_release_or_market_mismatch")
        return False
    source_map = {source["id"]: source for source in row.sources}
    if (c.get("legacy") is not None or c["basis"] not in ("source_statement", "expert_description")
            or c["assertion"] not in ("documented", "typical")
            or c["confidence"] not in ("strong", "supported")
            or not row.receipt_sha256
            or not all(source["rights"]["status"] == "redistribution_approved" for source in row.sources)
            or set(c["source_ids"]) != set(source_map)
            or claim_readiness(c, source_map, as_of=context.as_of.isoformat())["status"] != "evidence_current"):
        unknowns.add("graph_evidence_not_current_reviewed")
        return False
    if c["exceptions"] or c["scope"]["conditions"]:
        unknowns.add("graph_conditional_or_exception_withheld")
        return False
    if not _typed(row):
        unknowns.add("graph_unsupported_edge_type")
        return False
    if row.canonical_object == row.canonical_subject:
        unknowns.add("graph_self_cycle")
        return False
    day = context.local_date
    scope_state_ = scope_state(c["scope"], context.scope_facts(), set(context.region_ids),
                               day.month if day else None, day.year if day else None)
    if scope_state_ != "applies":
        if scope_state_ == "unknown":
            unknowns.add("graph_scope_unknown")
        return False
    if c["predicate"] == "seasonal_window":
        if not day:
            unknowns.add("graph_scope_unknown")
            return False
        if c["value"]["regional_offset_days"] not in (0, None):
            unknowns.add("graph_season_offset_unresolved")
            return False
        if day.month not in c["value"]["months"]:
            return False
    return True


def _edge(row, direction, *, dimension=None):
    """Keep authored direction even when a query walks an inverse edge."""
    c = row.claim
    source_map = {source["id"]: source for source in row.sources}
    sources = []
    for id_ in sorted(c["source_ids"]):
        s = source_map[id_]
        sources.append({"id": id_, "url": s["url"], "publisher": s["publisher"],
                        "locators": sorted(e["locator"] for e in c["evidence"] if e["source_id"] == id_),
                        "rights_status": s["rights"]["status"],
                        "retrieved_at": s["retrieved_at"], "content_sha256": s["content_hash"]})
    output = {
        "claim_id": c["id"], "subject_id": row.canonical_subject, "object_id": row.canonical_object,
        "authored_subject_id": c["subject"], "authored_object_id": c["value"].get("entity_id"),
        "predicate": c["predicate"], "direction": direction, "evidence_tier": "reviewed",
        "review_status": "reviewed", "assertion": c["assertion"], "confidence": c["confidence"],
        "scope": c["scope"], "verified_at": c["verified_at"], "freshness": c["freshness"],
        "receipt_sha256": row.receipt_sha256, "release_sha256": row.release_sha256, "sources": sources,
    }
    if c["predicate"] == "seasonal_window":
        # Never project a culinary season into a supply or availability fact.
        output["season"] = {k: c["value"][k] for k in ("months", "season_type")}
    if dimension:
        output["sensory"] = {"dimension": dimension, "interval": c["value"]["dimensions"][dimension]}
    return output


class _Walker:
    def __init__(self, repository, context, language, result):
        self.repository, self.context, self.language = repository, context, language
        self.result = result
        self.unknowns = set()
        self.visited = set()
        self.fanout = {}
        self.cache = {}
        self.queries = 0

    def _cut(self):
        self.result["budget"]["truncated"] = True

    def get(self, key, predicate, *, inverse=False, complete=False):
        """Bound indexed reads and expansion. No whole-graph scan or broad query.

        A sensory cohort must be complete to check conflicting ranges;
        when an extra row exists, withhold rather than hide a contradiction.
        """
        lookup = (key, predicate, inverse)
        if lookup not in self.cache:
            if self.queries >= MAX_QUERIES:
                self._cut()
                return ()
            self.queries += 1
            rows = self.repository.claims(**({"object_id": key} if inverse else {"subject": key}),
                predicate=predicate, market=self.context.market, as_of=self.context.as_of.isoformat(),
                limit=MAX_FANOUT + 1)
            self.cache[lookup] = rows
        rows = self.cache[lookup]
        if len(rows) > MAX_FANOUT:
            self._cut()
            if complete:
                self.unknowns.add("graph_conflict_check_incomplete")
                return ()
        rejected = set()
        accepted = tuple(row for row in rows[:MAX_FANOUT] if _applicable(
            row, self.context, self.result["knowledge"]["db_sha256"], rejected))
        self.unknowns.update(rejected)
        if complete and rejected:
            self.unknowns.add("graph_conflict_check_incomplete")
            return ()
        return accepted

    def visit(self, origin, target, claim_id, path):
        if target in path:
            self.unknowns.add("graph_cycle_withheld")
            return False
        keys = self.fanout.setdefault(origin, set())
        if (claim_id not in keys and len(keys) >= MAX_FANOUT
                or target not in self.visited and len(self.visited) >= MAX_VISITED):
            self._cut()
            return False
        keys.add(claim_id)
        self.visited.add(target)
        return True

    def node(self, id_, kind):
        label = self.repository.display_label(id_, self.language)
        return {"id": id_, "kind": kind, "label": label["name"],
                "label_language": label["name_language"], "label_fallback": label["name_fallback"]}

    def add(self, kind, nodes, edges):
        if len(self.result["paths"]) >= MAX_PATHS:
            self._cut()
            return False
        row = {"kind": kind, "nodes": nodes, "edges": edges, "result": "search_or_explanation_only"}
        if row in self.result["paths"]:
            return False
        proposal = [*self.result["paths"], row]
        # Reserve room for budget/unknowns, wrapper metadata and exact seed.
        if _bytes({**self.result, "paths": proposal}) > MAX_BYTES - 1024:
            self._cut()
            self.unknowns.add("graph_evidence_packet_limit")
            return False
        self.result["paths"].append(row)
        return True

    def explain(self, seed):
        key = seed["id"]
        for predicate in ("variant_of", "uses_ingredient", "uses_technique"):
            for row in self.get(key, predicate):
                target = row.canonical_object
                if target is None or not self.visit(key, target, row.claim["id"], [key]):
                    continue
                object_node = self.node(target, _kind(row.claim["value"]["entity_id"]))
                edge = _edge(row, "forward")
                self.add("identity_description", [seed, object_node], [edge])
                if predicate != "variant_of":
                    continue
                # The parent is a separate entity: never inherit its traits.
                for p2 in ("variant_of", "uses_ingredient", "uses_technique"):
                    for following in self.get(target, p2):
                        other = following.canonical_object
                        if other is None or not self.visit(target, other, following.claim["id"], [key, target]):
                            continue
                        self.add("parent_description_not_inherited", [seed, object_node,
                            self.node(other, _kind(following.claim["value"]["entity_id"]))],
                            [edge, _edge(following, "forward")])

    def seasonal(self, seed):
        key = seed["id"]
        for season in self.get(key, "seasonal_window", complete=True):
            first = _edge(season, "attribute")
            self.add("local_season", [seed], [first])
            if seed["kind"] not in INGREDIENT:
                continue
            # Given an exact ingredient, look for dishes with a separately
            # reviewed typical/documented ingredient link. Not a dish season.
            for link in self.get(key, "uses_ingredient", inverse=True):
                dish = link.canonical_subject
                if not self.visit(key, dish, link.claim["id"], [key]):
                    continue
                self.add("seasonal_ingredient_search_lead",
                         [seed, self.node(dish, _kind(link.claim["subject"]))],
                         [first, _edge(link, "inverse")])

    def alternative(self, seed, dimension, maximum):
        key = seed["id"]
        # A substitutes for B: when the seed is B, inspect incoming edges.
        # Do not infer that B is interchangeable with A.
        for link in self.get(key, "substitutable_for", inverse=True):
            other = link.canonical_subject
            if other is None or not self.visit(key, other, link.claim["id"], [key]):
                continue
            # Explicit forward relation only; contrast is not a substitution.
            cohort = self.get(other, "has_sensory_profile", complete=True)
            values = [(row, row.claim["value"]["dimensions"].get(dimension)) for row in cohort]
            if not values or any(interval is None for _, interval in values):
                self.unknowns.add("graph_preference_evidence_missing")
                continue
            if max(interval[0] for _, interval in values) > min(interval[1] for _, interval in values):
                self.unknowns.add("graph_preference_conflict")
                continue
            if any(interval[1] > maximum for _, interval in values):
                self.unknowns.add("graph_preference_not_established")
                continue
            # Two-hop ceiling: we only display a preference match when there
            # is a single sufficient profile. Multiple current profiles may
            # conflict in unrepresented details; avoid choosing one silently.
            if len(values) != 1:
                self.unknowns.add("graph_multiple_preference_profiles")
                continue
            profile, _ = values[0]
            self.add("soft_preference_alternative",
                     [seed, self.node(other, _kind(link.claim["subject"]))],
                     [_edge(link, "inverse"), _edge(profile, "attribute", dimension=dimension)])


def paths(repository, *, context, term, intent, language, dimension=None, maximum=None):
    """Exact-seed shadow path API used by the offline CLI.

    Caller supplies validated destination/date/market context. No memory,
    venue, availability, menu safety, price or live service reads.
    """
    catalog = repository.catalog
    result = {
        "schema_version": 1, "operation": "paths", "mode": "shadow", "rank_impact": "none",
        "intent": intent, "status": "insufficient_evidence", "seed": None,
        "scope": {"market": context.market, "region_ids": sorted(context.region_ids),
                  "local_date": context.local_date.isoformat() if context.local_date else None,
                  "as_of": context.as_of.isoformat()},
        "knowledge": {"schema_version": catalog.schema_version, "revision": catalog.revision,
                      "db_sha256": catalog.db_sha256},
        "paths": [], "provisional_directions": [], "unknowns": [],
        "budget": {"max_hops": MAX_HOPS, "max_fanout": MAX_FANOUT, "max_visited": MAX_VISITED,
                   "max_paths": MAX_PATHS, "max_query_batches": MAX_QUERIES, "max_compact_bytes": MAX_BYTES,
                   "truncated": False, "visited": 0, "queries": 0},
        "limitations": ["No ranking impact", "No inferred menu supply, availability, price or dietary safety",
                        "Local typed evidence only; no automatic substitution or search"],
    }
    if intent not in ("explain", "seasonal", "alternative"):
        return {**result, "status": "unsupported", "unknowns": ["graph_intent_unsupported"]}
    if intent == "alternative":
        if dimension not in DIMENSIONS or type(maximum) is not int or not 0 <= maximum <= 4:
            return {**result, "status": "unsupported", "unknowns": ["graph_soft_preference_required"]}
        result["soft_preference"] = {"dimension": dimension, "maximum": maximum}
    elif dimension is not None or maximum is not None:
        return {**result, "status": "unsupported", "unknowns": ["graph_soft_preference_not_applicable"]}
    if context.preferences or context.restriction_ids or context.rejected_entity_ids:
        return {**result, "status": "unsupported", "unknowns": ["graph_constraint_aware_paths_unsupported"]}
    if type(term) is not str or not term.strip() or len(term) > 180:
        return {**result, "status": "unknown_seed", "unknowns": ["graph_seed_invalid"]}
    walker = _Walker(repository, context, language, result)
    try:
        hits = repository.resolve_identity(term, folded=False)
        if not hits:
            return {**result, "status": "unknown_seed", "unknowns": ["graph_exact_seed_not_found"]}
        if len(hits) > 1:
            # Only bounded labels/IDs: never select one ambiguously.
            result["ambiguity"] = {"count": len(hits), "ids": [hit["id"] for hit in hits[:MAX_FANOUT]]}
            result["budget"]["truncated"] = len(hits) > MAX_FANOUT
            return {**result, "status": "ambiguous_seed", "unknowns": ["graph_exact_seed_ambiguous"]}
        hit = hits[0]
        if hit["kind"] not in SEEDS or intent in ("explain", "alternative") and hit["kind"] not in DISH:
            return {**result, "status": "unsupported_seed", "unknowns": ["graph_seed_kind_unsupported"]}
        seed = walker.node(hit["id"], hit["kind"])
        result["seed"] = {**seed, "identity_evidence": hit["evidence"]}
        walker.visited.add(seed["id"])
        if catalog.trusted_reviewed_claims:
            if intent == "alternative":
                walker.alternative(seed, dimension, maximum)
            else:
                getattr(walker, intent)(seed)
        else:
            walker.unknowns.add("graph_reviewed_catalog_unavailable")
        # Reuse the existing exact-subject guidance; the provisional tier is
        # never a bridge, a path or a substitute for reviewed knowledge.
        if intent == "seasonal" and catalog.trusted_provisional_claims:
            guide = read_context_guidance(repository, context=replace(context, explicit_food=True),
                                          language=language, subject_filter=(seed["id"],))
            for row in guide.directions:
                if row.get("evidence_tier") != "provisional":
                    continue
                row = {k: v for k, v in row.items() if k != "season_supply"}
                proposed = [*result["provisional_directions"], row]
                if (len(proposed) + len(result["paths"]) > MAX_PATHS
                        or _bytes({**result, "provisional_directions": proposed}) > MAX_BYTES - 1024):
                    walker._cut()
                    break
                result["provisional_directions"].append(row)
            if not result["provisional_directions"]:
                walker.unknowns.add("graph_provisional_context_missing")
    except (CatalogError, sqlite3.Error, OSError, ValueError):
        # The pinned release failed. Do not retain partial paths as valid.
        result.update(paths=[], provisional_directions=[], status="catalog_unavailable",
                      unknowns=["graph_catalog_unavailable"])
        return result
    if result["paths"]:
        result["status"] = "reviewed_paths"
    elif result["provisional_directions"]:
        result["status"] = "provisional_only"
    else:
        walker.unknowns.add("graph_no_reviewed_path")
    result["unknowns"] = sorted(walker.unknowns)
    result["budget"].update(visited=len(walker.visited), queries=walker.queries)
    if _bytes(result) > MAX_BYTES:
        result.update(paths=[], provisional_directions=[], status="insufficient_evidence",
                      unknowns=["graph_evidence_packet_limit"])
        result["budget"]["truncated"] = True
    return result
