"""One local, release-pinned context advice read for guide and recommend.

Evidence supplies a possible search direction, not a venue, dish availability,
price, ingredient-safety assurance or permission to change ordinary rank.
"""
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import sqlite3

from tabetai.domain.destination import context_scope_id
from tabetai.domain.meal_context import ContextClaim, ContextInference, MealContext, infer_context
from tabetai.knowledge.db_schema import CatalogError
from tabetai.knowledge.language import canonical_locale

NOTE = "Contextual food guidance only; verify the actual menu. Provisional evidence is not reviewed, dietary-safety, inventory or pricing confirmation."
_CATALOG_ERRORS = (CatalogError, sqlite3.Error, OSError)
_FOOD = frozenset({"dish_family", "dish_variant", "ingredient", "ingredient_variant"})


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def context_scope(area, destination, *, scope_resolver):
    """Match the validated routing city; never infer a city from free text."""
    market = (destination or {}).get("market")
    scope = context_scope_id(destination)
    if not scope or not scope_resolver or scope_resolver(area, market) != scope:
        scope = None
    regions = tuple(dict.fromkeys(x for x in (scope, "place:" + market.lower() if market else None) if x))
    return scope, regions


def exact_subject(repository, term):
    """Resolve one stored identity for an explicit food or selected query."""
    if not isinstance(term, str) or not term.strip() or len(term) > 180:
        return None
    hits = repository.resolve_identity(term, folded=False)
    return hits[0]["id"] if len(hits) == 1 else None


@dataclass(frozen=True)
class ContextGuidance:
    inference: ContextInference
    directions: tuple[dict, ...] = ()
    enabled: bool = True
    release_sha256: str | None = None
    advisory_signals: tuple = ()

    @property
    def unknowns(self):
        return self.inference.unknowns

    def summary(self):
        return {
            "status": "contextual" if self.directions else "fallback",
            "enabled": self.enabled, "unknowns": list(self.unknowns),
            "reviewed_directions": sum(d["evidence_tier"] == "reviewed" for d in self.directions),
            "provisional_directions": sum(d["evidence_tier"] == "provisional" for d in self.directions),
            "rank_impact": "none",
            **({"release_sha256": self.release_sha256} if self.release_sha256 else {}),
        }


def no_guidance(reason, *, enabled=False, release_sha256=None):
    return ContextGuidance(ContextInference((), (reason,)), enabled=enabled,
                           release_sha256=release_sha256)


def public_signal(signal):
    """Convert only curated public evidence metadata to a JSON-safe record."""
    details = []
    for value in signal.source_details:
        item = {k: value[k] for k in (
            "id", "source_id", "url", "publisher", "kind", "retrieved_at", "published_at", "rights_status")
            if isinstance(value.get(k), str)}
        if locators := value.get("locators"):
            item["locators"] = [v for v in locators if isinstance(v, str)]
        details.append(item)
    return {
        "subject_id": signal.subject_id, "concept_id": signal.concept_id,
        "channel": signal.channel, "predicate": signal.predicate, "claim_id": signal.claim_id,
        "source_ids": list(signal.source_ids), "source_details": details,
        "release_sha256": signal.release_sha256, "evidence_tier": signal.evidence_tier,
        "confidence": signal.confidence, "review_status": signal.review_status, "basis": signal.basis,
        "exceptions": list(signal.exceptions), "scope_region_ids": list(signal.scope_region_ids),
        "months": list(signal.months), "year": signal.year,
        **{k: value for k in ("occasion_basis", "occasion_source_id", "occasion_source_url",
                             "occasion_date", "season_type", "season_supply")
           if isinstance(value := getattr(signal, k, None), str)},
    }


def _direction(repository, signal, *, record, language, native_language):
    kind = record.claim["subject"].partition(":")[0]
    try:
        label = repository.display_label(signal.subject_id, language)
    except ValueError:
        return None
    result = {
        **public_signal(signal), **label, "subject_kind": kind,
        "evidence": "contextual_search_lead", "requires_menu_check": True,
        "dietary_status": "unverified", "rank_impact": "none", "note": NOTE,
        # A cultural association is not a verified full meal or dish role.
        # Ingredient and names-only directions must never become automatic
        # replacements for a named cuisine, lunch or dinner.
        "search_role": "explicit_choice_only",
    }
    if kind in _FOOD and native_language:
        try:
            native = repository.display_label(signal.subject_id, native_language)
        except ValueError:
            return result
        if (not native["name_fallback"] and native["name_language"] == canonical_locale(native_language)
                and exact_subject(repository, native["name"]) == signal.subject_id):
            result.update(search=native["name"], search_language=native["name_language"],
                          search_source=native["name_source"])
    return result


def read_context_guidance(repository, *, context: MealContext, language: str, subject_filter=None):
    """Read both trusted evidence tiers once and return distinct advice/signals.

    A filter is a canonical selection from explicit user food, resolved by
    the caller against this same repository; it narrows trusted rows, never
    grants authority. A selected exact user food can receive source-backed
    contextual advice without changing its ordinary query or any reviewed
    ranking component. Unknown/ambiguous filters and constraints abstain.
    Neither raw host claims nor a provisional row can grant trust.
    """
    if context.preferences or context.restriction_ids:
        return no_guidance("explicit_constraints_preserved")
    wanted = frozenset(subject_filter or ())
    if (context.explicit_food and not wanted) or subject_filter is not None and not wanted:
        return no_guidance("explicit_intent_preserved")
    if not context.market or not context.region_ids:
        return no_guidance("context_destination_unknown")
    day, as_of = context.local_date, context.as_of.isoformat()
    query = dict(month=day.month if day else None, region_ids=tuple(sorted(context.region_ids)),
                 year=day.year if day else None)
    try:
        reviewed = repository.context_claims(context.market, as_of, **query)
        read_provisional = getattr(repository, "provisional_context_claims", None)
        provisional = read_provisional(context.market, as_of, **query) if callable(read_provisional) else ()
        records = []
        for tier, rows in (("reviewed", reviewed), ("provisional", provisional)):
            for row in rows:
                if getattr(row, "evidence_tier", tier) != tier or (
                        subject_filter is not None and row.canonical_subject not in wanted) or (
                        context.craving_entity_ids and not {
                            row.canonical_subject, row.claim["subject"]}.intersection(context.craving_entity_ids)):
                    continue
                claim = row.claim
                mapping = {claim["subject"]: row.canonical_subject}
                if claim["value"]["kind"] == "entity_ref":
                    mapping[claim["value"]["entity_id"]] = row.canonical_object
                records.append(ContextClaim(
                    row.market, claim, {s["id"]: s for s in row.sources}, row.release_sha256,
                    row.canonical_subject, row.canonical_object, approved_identities=mapping,
                    **({"evidence_tier": "provisional", "admission": row.admission}
                       if tier == "provisional" else {})))
        named = {key for record in records if record.claim["value"]["kind"] == "entity_ref"
                 for key in (record.claim["value"]["entity_id"], record.object_id)
                 if isinstance(key, str) and key.startswith("occasion:")}
        meal = replace(context, validated_occasion_ids=tuple(sorted(named.intersection(context.occasion_ids))),
                       explicit_food=False if context.explicit_food and wanted else context.explicit_food)
        inference = infer_context(meal, records)
        release_sha = repository.catalog.db_sha256
        config = repository.catalog.market_config(context.market) or {}
        native = config.get("language")
        by_claim = {(r.evidence_tier, r.claim["id"]): r for r in records}
        directions, unknowns = [], set(inference.unknowns)
        for signal in (*inference.signals, *inference.provisional_signals):
            record = by_claim[(signal.evidence_tier, signal.claim_id)]
            direction = _direction(repository, signal, record=record, language=language, native_language=native)
            if direction is None:
                unknowns.add("context_label_unavailable")
                continue
            directions.append(direction)
        # Source-linked directions may be useful for an exact explicit food,
        # but reviewed numeric score remains unchanged for that request.
        output = ContextInference(() if context.explicit_food else inference.signals,
                                  tuple(sorted(unknowns)), inference.provisional_signals)
        return ContextGuidance(output, tuple(directions), release_sha256=release_sha,
                               advisory_signals=(*inference.signals, *inference.provisional_signals))
    except _CATALOG_ERRORS:
        return no_guidance("context_catalog_unavailable")
    except (ValueError, TypeError, KeyError, AttributeError):
        return no_guidance("context_unavailable")
