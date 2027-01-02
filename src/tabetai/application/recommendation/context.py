"""A default evidence-bearing context component for the ordinary recommender.

The context is local, read once, and never determines a directory query or
represents a restaurant fact. No review, venue or personal-history read is
introduced here. A missing reviewed release leaves the ordinary score alone.
"""
from datetime import date, datetime, timezone
from math import isfinite
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo

from tabetai.application.food.request import FoodError, load_context
from tabetai.domain.context_fit import CAP, _slot, context_bonus
from tabetai.domain.destination import context_scope_id
from tabetai.domain.food import parse_instant
from tabetai.domain.food_hours import restaurant_visit, contradicts_seat
from tabetai.domain.ranking import _genre_tokens, printed_labels
from tabetai.domain.signals import _allergy_list, _avoid_list, _no_raw, _pref_list
from tabetai.domain.venue import identity_conflict
from tabetai.knowledge.db_schema import CatalogError, normalize
from tabetai.storage.food_knowledge import decode, validate_record
from tabetai.storage.food_repository import FoodRepository, _forms


MAX_INPUT = 1024 * 1024
MAX_SIGNAL_POINTS = 2.0
_PROVISIONAL_NOTE = "Provisional food context only; not reviewed, menu, inventory or dietary-safety confirmation."
_CATALOG_ERRORS = (CatalogError, sqlite3.Error, OSError)


def _invalid(message):
    return FoodError("invalid_context", message, fallback="recommend")


def _read_context(path):
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            raise ValueError
        value = decode(raw.decode("utf-8"))
    except (OSError, UnicodeError, ValueError, RecursionError):
        raise _invalid("Expected a local meal-context JSON file of at most 1 MiB") from None
    if not isinstance(value, dict) or value.get("schema_version") != 2:
        raise _invalid("Expected a v2 meal-context, not a legacy food plan")
    return value


class _EntityMembership:
    """The existing context validator needs only entity-ID membership."""
    def __init__(self, repository):
        self.repository = repository
        self.entities = self

    def __contains__(self, key):
        return bool(self.repository.catalog.by_ref(key) or self.repository.catalog.by_canonical(key))


def _explicit_food(args, context):
    return bool(any(getattr(args, key, None) for key in ("genre", "dish", "keyword")) or
                context.get("craving_entity_ids"))


def _existing_constraints(args):
    return bool(_allergy_list(args) or _avoid_list(args) or _no_raw(args) or
                _pref_list(args) or getattr(args, "dietary_memory", None) or
                getattr(args, "ayce", None) in ("only", "exclude") or
                getattr(args, "wish", None))


def _meal_period(args):
    period = _slot(args)
    if period == "tea":
        return "afternoon"
    if period == "late":
        clock = getattr(args, "time", None)
        return "after_midnight" if clock and clock < "04:00" else "late_night"
    return period or "unknown"


def _ordinary_context(args, destination, scope):
    """Derive only facts the ordinary CLI already validated; never fill a query."""
    if not destination.get("market") or not destination.get("timezone"):
        return None
    # A timestamp only exists after the existing CLI's DST and local-day
    # validation (including --now). A bare time is not a calendar instant.
    visit = destination.get("visit_utc") or getattr(args, "visit_utc", None)
    if visit:
        visit = parse_instant(visit).isoformat()
    return {
        "schema_version": 2, "id": "context:ordinary", "intent": "recommend",
        "language": getattr(args, "lang", None) or "en",
        "market": destination["market"], "timezone": destination["timezone"],
        "destination_id": scope, "meal_at": visit,
        "meal_period": _meal_period(args),
        "party_size": None if getattr(args, "people_assumed", True) else getattr(args, "people", None),
        "budget": None, "max_travel_minutes": None, "max_wait_minutes": None,
        "preferences": [], "restriction_ids": [], "rejected_entity_ids": [], "recent_meal_ids": [],
        "occasion_ids": list(dict.fromkeys(getattr(args, "occasion_id", None) or ())),
    }


def _region_ids(market, scope):
    """The validated route establishes its market; only exact city IDs add scope."""
    return tuple(dict.fromkeys(x for x in (scope, "place:" + market.lower()) if x))


def _match_intent(args, context, destination, scope):
    if context["intent"] not in ("recommend", "explore", "revise"):
        raise _invalid("The meal context must request restaurant recommendations")
    if context["market"] != destination.get("market") or context["timezone"] != destination.get("timezone"):
        raise _invalid("The meal context and recommendation destination must agree")
    if context.get("destination_id") and context["destination_id"] != scope:
        raise _invalid("The meal context destination must identify the resolved city")
    explicit_occasions = getattr(args, "occasion_id", None) or ()
    if explicit_occasions and set(context.get("occasion_ids", ())) != set(explicit_occasions):
        raise _invalid("The meal context and explicit occasions must agree")
    meal_at = context.get("meal_at")
    day, clock = getattr(args, "date", None), getattr(args, "time", None)
    if meal_at:
        meal = parse_instant(meal_at).astimezone(ZoneInfo(context["timezone"]))
        if day != meal.date().isoformat() or clock != meal.strftime("%H:%M"):
            raise _invalid("The meal context and explicit recommendation date/time must agree")
        if expected := destination.get("visit_utc"):
            if parse_instant(meal_at) != parse_instant(expected):
                raise _invalid("The meal context and explicit visit instant must agree")
    if context.get("party_size") is not None and (
        getattr(args, "people_assumed", False) or context["party_size"] != getattr(args, "people", None)
    ):
        raise _invalid("The meal context and explicit recommendation party size must agree")
    given_period = context.get("meal_period")
    if given_period != "unknown":
        ordinary_period = _meal_period(args)
        if ordinary_period != "unknown" and given_period != ordinary_period:
            raise _invalid("The meal context and explicit meal period must agree")
        if getattr(args, "meal", None) and given_period != args.meal:
            raise _invalid("The meal context and explicit meal period must agree")
    # This sidecar is an affinity hint, not a second constraint API. A
    # constraint that the ordinary CLI cannot prove/express is refused rather
    # than changing its meaning or silently dropping it.
    if (context.get("restriction_ids") or context.get("rejected_entity_ids") or
            context.get("craving_entity_ids") and not any(getattr(args, k, None) for k in ("genre", "dish", "keyword")) or
            any(event.get("hard") or event.get("direction") == "avoid"
                for event in context.get("preferences", ())) or
            any(context.get(key) is not None for key in (
                "max_travel_minutes", "max_wait_minutes", "departure_deadline"))):
        raise _invalid("Use ordinary recommendation options for explicit restrictions, or the legacy validated offer-plan workflow")
    if (budget := context.get("budget")) is not None:
        if (budget["hard"] or not budget["per_person"] or budget["includes_fees"] is not None or
                budget["amount_jpy"] != getattr(args, "budget", None)):
            raise _invalid("The context budget must match an ordinary per-person recommendation budget")


def _source(row, info):
    """A mismatched or stale page cannot add a context signal."""
    info = info or {}
    if (identity_conflict(row, info) or any(value.get(key) for value in (row, info)
            for key in ("link_status", "_enrich_failed", "identity_conflict", "_identity_conflict", "category_unclear"))):
        return False
    for key in ("provider", "id", "branch_id", "provider_id", "url"):
        if row.get(key) and info.get(key) and str(row[key]) != str(info[key]):
            return False
    return bool(row.get("url") and row.get("id"))


def _actual_regions(row, info, resolver, market):
    """Use only named locality fields of this branch; do not use its query.

    A different known locality in ANY field (including a second page) defeats
    a matching city. Unrecognized text cannot establish or override a scope.
    """
    if resolver is None:
        return set()
    found = set()
    for entry in (row, info or {}):
        if entry.get("market") not in (None, "", market):
            return set()
        for field in ("city", "area", "locality", "district", "ward"):
            label = entry.get(field)
            if isinstance(label, str) and label:
                key = resolver(label, market)
                if key:
                    found.add(key)
                # A known city of a different market is contradictory even
                # when its resolver refuses the requested market.
                foreign = resolver(label, None)
                if foreign and not foreign.startswith("place:" + market.lower() + ":"):
                    return set()
                if not key and not foreign and re.search(r"[,、/]", label):
                    # An unresolved compound locality containing known named
                    # places is conflicting or ambiguous, not neutral text.
                    if any(resolver(part.strip(), None) for part in re.split(r"[,、/]", label)):
                        return set()
    return found if len(found) == 1 else set()


def _identity_labels(repository, signals):
    """Pin exact unique aliases before ranking; no SQLite reads mid-slate."""
    subjects = sorted({signal.subject_id for signal in signals})
    labels = {}
    checked = set()
    for subject in subjects[:48]:
        for ref in repository.catalog.by_canonical(subject):
            for _, label, _ in _forms(ref):
                form = normalize(label)
                if not form or len(label) > 180 or form in checked:
                    continue
                if len(checked) >= 1024:
                    return labels
                checked.add(form)
                hits = repository.resolve_identity(label, folded=False)
                if len(hits) == 1 and hits[0]["id"] == subject:
                    labels[form] = subject
    return labels


class ContextRanking:
    def __init__(self, args, repository, *, mode, signals=(), provisional_signals=(), scope=None, resolver=None,
                 enabled=True, unknowns=(), origin="sidecar", identity_labels=None):
        self.args, self.repository, self.mode = args, repository, mode
        self.signals, self.scope, self.resolver = tuple(signals), scope, resolver
        self.enabled, self.unknowns = enabled, tuple(unknowns)
        self.provisional_signals = tuple(provisional_signals)
        self.origin = origin
        self._unavailable = False
        self._identities = {}
        self._identity_labels = identity_labels
        self._observed, self._applied = set(), {}

    def _canonical(self, value):
        if not isinstance(value, str) or not value.strip() or len(value) > 180:
            return None
        if self._identity_labels is not None:
            return self._identity_labels.get(normalize(value))
        if value not in self._identities:
            # A lookup failure is not negative evidence. Preserve everything
            # already ranked by the ordinary caller; never add uncertain points.
            try:
                hits = self.repository.resolve_identity(value, folded=False)
            except _CATALOG_ERRORS:
                self._unavailable = True
                return None
            self._identities[value] = hits[0]["id"] if len(hits) == 1 else None
        return self._identities[value]

    def _matches(self, row, info, course, *, signals=None):
        signals = self.signals if signals is None else signals
        if not self.enabled or self._unavailable or not signals or not _source(row, info):
            return ()
        info = info or {}
        if any(entry.get("market") not in (None, "", getattr(self.args, "market", None)) for entry in (row, info)):
            return ()
        day, clock = getattr(self.args, "date", None), getattr(self.args, "time", None)
        visit = restaurant_visit(row, info, day, clock, getattr(self.args, "destination", None))
        if visit and (visit.get("status") == "closed" or contradicts_seat(visit)):
            return ()
        if day and clock:
            # A name/category alone cannot prove that a timed meal can happen.
            # Reuse existing same-date slots/hours, never probe for a hint.
            if not ((visit and visit.get("status") == "open") or
                    clock in (row.get("available_times") or ()) and not contradicts_seat(visit or {})):
                return ()
        labels = printed_labels(row, info)
        # Bare genre is source evidence, not the restaurant's name, translated
        # review text, category substring or a guessed recommendation.
        basis = {key: "provider_category" for label in labels if (key := self._canonical(label))}
        # Actual source menu items can support affinity, but not a generic
        # section header, popular-dish hint, review, unavailable or delivery item.
        menus = not (info.get("_menu_failed") or info.get("menu_hints_only") or
                    info.get("menu_source") == "popular_dishes" or
                    info.get("menu_provider") not in (None, row.get("provider"), "official"))
        if menus:
            from tabetai.domain.course_rules import exclusion
            from tabetai.domain.ranking import course_meal
            forbidden = {"review", "dish_hint", "delivery", "pickup", "section", "menu_link", "option",
                         "menu_file", "document", "booking_upgrade", "order_menu"}
            def available(item):
                if (not isinstance(item, dict) or item.get("source") in forbidden or
                        item.get("sold_out") or item.get("serving") is False or
                        exclusion(item, day, clock, getattr(self.args, "people", None),
                                  market=getattr(self.args, "destination", None))):
                    return False
                meal = item.get("meal") or course_meal(item.get("name") or "")
                return not (getattr(self.args, "meal", None) and meal in ("lunch", "dinner") and meal != self.args.meal)
            ordinary = set()
            # Keep a bounded local scan; lookups are memoized per request.
            # The selected item receives the strongest source basis.
            for field in ("menu", "lunch_menu"):
                if field == "lunch_menu" and (getattr(self.args, "meal", None) == "dinner" or clock and clock >= "16:00"):
                    continue
                for item in (info.get(field) or ())[:180]:
                    if available(item):
                        for name in (item.get("name_original"), item.get("name")):
                            if key := self._canonical(name):
                                ordinary.add(key)
                                basis[key] = "provider_menu_item"
            if course and available(course):
                for name in (course.get("name_original"), course.get("name")):
                    if (key := self._canonical(name)) and (course.get("source") != "menu_fallback" or key in ordinary):
                        basis[key] = "selected_menu_item"
        regions = _actual_regions(row, info, self.resolver, getattr(self.args, "market", None) or "JP")
        if self._unavailable:
            return ()
        # A recognized actual branch locality establishes its containing
        # market scope. Query-derived area_genre and raw address do not.
        if regions:
            regions.add("place:" + (getattr(self.args, "market", None) or "JP").lower())
        output = []
        for signal in signals:
            if signal.channel not in ("taste", "access") or signal.subject_id not in basis:
                continue
            proof = basis[signal.subject_id]
            if signal.channel == "access":
                if proof != "provider_category":
                    continue
                proof = "provider_format"
            scoped = set(signal.scope_region_ids)
            if scoped and not scoped.intersection(regions):
                continue
            if signal.weather_source_id and (not self.scope or self.scope not in regions):
                continue
            output.append((signal, proof))
        return tuple(output)

    def _measure(self, row, info=None, course=None):
        legacy = context_bonus(_genre_tokens(row, info), self.args)
        matches = tuple((signal, basis) for signal, basis in self._matches(row, info, course)
                        if getattr(signal, "evidence_tier", "reviewed") == "reviewed")
        ident = (row.get("provider"), str(row.get("id") or row.get("url")))
        key = (info is not None, ident)
        if not matches:
            self._observed.discard(key)
            self._applied.pop(key, None)
            return legacy, 0.0, ()
        self._observed.add(key)
        # Replace the small legacy term only when reviewed support raises a
        # weaker component. No additive stacking; at most two added points,
        # including when the legacy component was negative.
        proposed = (min(CAP, max(legacy, min(MAX_SIGNAL_POINTS, legacy + MAX_SIGNAL_POINTS)))
                    if any(signal.channel == "taste" for signal, _ in matches) else legacy)
        delta = round(proposed - legacy, 2) if self.mode == "apply" else 0.0
        if delta > 0:
            self._applied[key] = delta
        else:
            self._applied.pop(key, None)
        return legacy, delta, matches

    def assess(self, row, info=None, course=None):
        _, delta, matches = self._measure(row, info, course)
        if not matches:
            return None
        return {"mode": self.mode, "basis": "context_direction_not_menu_or_seat_confirmation",
                "detail_context_delta": delta if info is not None else 0.0,
                "matches": [{"subject_id": signal.subject_id, "channel": signal.channel,
                             "basis": basis, "claim_id": signal.claim_id,
                             "source_ids": list(signal.source_ids), "release_sha256": signal.release_sha256}
                            for signal, basis in matches[:8]]}

    def points(self, row, info=None, course=None, *, assessment=None):
        # Reuse the measured term on the detail path, keep the ordinary
        # component for shadow, never compare against a second rank engine.
        if assessment is not None and info is not None:
            base = context_bonus(_genre_tokens(row, info), self.args)
            return min(CAP, base + assessment["detail_context_delta"])
        base, delta, _ = self._measure(row, info, course)
        return min(CAP, base + delta)

    @staticmethod
    def _provisional_public(signal):
        # Only curated public provenance, not private intent/weather records,
        # raw claims or source text. No proof of venue menu or dietary safety.
        details = []
        for value in getattr(signal, "source_details", ()):
            if hasattr(value, "get"):
                item = {k: value[k] for k in (
                    "id", "source_id", "url", "publisher", "kind", "retrieved_at", "published_at", "rights_status")
                    if isinstance(value.get(k), str)}
                if locators := value.get("locators"):
                    item["locators"] = [v for v in locators if isinstance(v, str)]
                details.append(item)
        return {
            "subject_id": signal.subject_id, "concept_id": signal.concept_id,
            "channel": signal.channel, "predicate": getattr(signal, "predicate", None),
            "claim_id": signal.claim_id, "source_ids": list(signal.source_ids),
            "source_details": details, "release_sha256": signal.release_sha256,
            "evidence_tier": "provisional", "confidence": getattr(signal, "confidence", None),
            "review_status": getattr(signal, "review_status", None),
            "exceptions": list(getattr(signal, "exceptions", ())),
            "scope_region_ids": list(signal.scope_region_ids), "months": list(signal.months),
            **{k: value for k in ("occasion_basis", "occasion_source_id", "occasion_source_url",
                                 "occasion_date", "season_type", "season_supply")
               if isinstance(value := getattr(signal, k, None), str)},
        }

    def provisional_for(self, row, info, course):
        """Final source-matched context only, never a rank component or host choice."""
        if self.mode != "apply":
            return None
        matches = [{**self._provisional_public(signal), "candidate_basis": basis}
                   for signal, basis in self._matches(row, info, course, signals=self.provisional_signals)
                   if getattr(signal, "evidence_tier", None) == "provisional"]
        if not matches:
            return None
        return {"basis": "provisional_context_direction_not_menu_or_seat_confirmation",
                "matches": matches[:8], "note": _PROVISIONAL_NOTE}

    def summary(self):
        detail_count = sum(detail for detail, _ in self._observed)
        detail_changes = sum(detail for detail, _ in self._applied)
        status = ("off" if self.mode == "off" else
                  "fallback" if not self.enabled or not self.signals else
                  "shadow" if self.mode == "shadow" else
                  "applied" if self._applied else "reviewed_no_change")
        unknowns = set(self.unknowns)
        if self._unavailable:
            unknowns.add("context_catalog_unavailable")
        provisional = [self._provisional_public(signal) for signal in self.provisional_signals
                       if getattr(signal, "evidence_tier", None) == "provisional"] if self.enabled and not self._unavailable else []
        if status == "fallback" and provisional:
            status = "provisional_only" if self.mode == "apply" else "shadow"
        return {"mode": self.mode, "status": status, "origin": self.origin,
                "rank_mode": "reviewed" if self._applied else "ordinary",
                "reviewed_signals": len(self.signals) if self.enabled else 0,
                "listing_matches": len(self._observed) - detail_count, "detail_matches": detail_count,
                "points_changed_candidates": len({ident for _, ident in self._applied}),
                "detail_points_changed_candidates": detail_changes, "unknowns": sorted(unknowns),
                "provisional_signals": len(provisional),
                **({"provisional_directions": provisional[:8], "provisional_note": _PROVISIONAL_NOTE} if provisional else {})}


def prepare_context(args, *, repository=None, scope_resolver=None, as_of=None):
    """One validated request and pinned data read for the existing recommendation."""
    path = getattr(args, "meal_context", None)
    mode = getattr(args, "context_mode", None) or "apply"
    weather_label = getattr(args, "context_weather_area", None)
    precip = getattr(args, "context_precipitation_mm", None)
    origin = "sidecar" if path else "ordinary"
    def fallback(reason, *, mode=mode):
        return ContextRanking(args, None, mode=mode, enabled=False, unknowns=(reason,), origin=origin)
    if mode not in ("off", "shadow", "apply"):
        raise _invalid("Unknown context mode")
    if mode == "off":
        if path or weather_label or precip is not None or getattr(args, "occasion_id", None):
            raise _invalid("Remove the meal-context, occasion and weather options when using --context-mode off")
        return fallback("context_disabled", mode="off")
    if not path and (weather_label or precip is not None):
        raise _invalid("Weather provenance options require --meal-context")
    destination = getattr(args, "destination", None) or {}
    scope = context_scope_id(destination)
    if not scope_resolver or scope_resolver(getattr(args, "area", None), destination.get("market")) != scope:
        scope = None
    try:
        supplied = _read_context(path) if path else _ordinary_context(args, destination, scope)
        if supplied is None:
            return fallback("context_destination_unknown")
        # Validate its restrictions and intent before any database access. A
        # malformed/contradictory explicit sidecar never falls back invisibly.
        if validate_record("context", supplied):
            raise _invalid("Meal-context validation failed")
        _match_intent(args, supplied, destination, scope)
    except (FoodError, ValueError, TypeError):
        if path:
            raise
        return fallback("context_intent_unknown")
    # A verified canonical route ID and independently resolved locality label
    # are equivalent, never evidence for broader or guessed geography.
    weather_scope = (scope if scope and weather_label == scope else
                     scope_resolver(weather_label, destination["market"])
                     if weather_label and scope_resolver else None)
    weather_scopes = (scope,) if scope and weather_scope == scope else ()
    if precip is not None and (not weather_scopes or not supplied.get("weather") or
                               type(precip) not in (float, int) or not isfinite(precip) or not 0 <= precip <= 10000):
        raise _invalid("Precipitation requires a valid amount and weather at the resolved meal locality")
    explicit = _explicit_food(args, supplied)
    constrained = bool(_existing_constraints(args) or supplied.get("preferences"))
    if explicit or constrained:
        # Preserve validated explicit cuisine and duty-of-care constraints.
        # Do not read an unrelated advisory corpus or influence eligibility.
        if path and supplied.get("preferences"):
            try:
                load_context(supplied, _EntityMembership(repository or FoodRepository()))
            except FoodError:
                raise _invalid("Meal-context validation failed") from None
            except _CATALOG_ERRORS:
                raise _invalid("Explicit context preferences require a validated food catalog") from None
        return fallback("explicit_intent_preserved" if explicit else "explicit_constraints_preserved")
    from tabetai.domain.meal_context import ContextClaim, MealContext, infer_context
    repository = repository or FoodRepository()
    as_of = as_of or datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    local_date = date.fromisoformat(args.date) if getattr(args, "date", None) else None
    region_ids = _region_ids(destination["market"], scope)
    try:
        query = dict(month=local_date.month if local_date else None,
                     region_ids=region_ids, year=local_date.year if local_date else None)
        reviewed = repository.context_claims(destination["market"], as_of, **query)
        # Older bundled v2 releases cannot provide the provisional projection.
        read_provisional = getattr(repository, "provisional_context_claims", None)
        provisional = read_provisional(destination["market"], as_of, **query) if callable(read_provisional) else ()
        records = []
        for tier, rows in (("reviewed", reviewed), ("provisional", provisional)):
            for row in rows:
                if getattr(row, "evidence_tier", tier) != tier:
                    continue
                mapping = {row.claim["subject"]: row.canonical_subject}
                if row.claim["value"]["kind"] == "entity_ref":
                    mapping[row.claim["value"]["entity_id"]] = row.canonical_object
                kw = dict(evidence_tier="provisional", admission=row.admission) if tier == "provisional" else {}
                records.append(ContextClaim(row.market, row.claim, {s["id"]: s for s in row.sources},
                    row.release_sha256, row.canonical_subject, row.canonical_object, approved_identities=mapping, **kw))
        named = {key for record in records if record.claim["value"]["kind"] == "entity_ref"
                 for key in (record.claim["value"]["entity_id"], record.object_id)
                 if isinstance(key, str) and key.startswith("occasion:")}
        meal = MealContext.from_validated(supplied, as_of=as_of, region_ids=region_ids,
            weather_scope_ids=weather_scopes, precipitation_mm=precip, explicit_food=explicit,
            local_date=local_date, validated_occasion_ids=named)
        inference = infer_context(meal, records)
        provisional_signals = tuple(getattr(inference, "provisional_signals", ()))
        identities = _identity_labels(repository, (*inference.signals, *provisional_signals))
    except _CATALOG_ERRORS:
        return fallback("context_catalog_unavailable")
    except (ValueError, TypeError):
        if not path:
            return fallback("context_unavailable")
        raise _invalid("Meal context could not be safely assessed") from None
    return ContextRanking(args, repository, mode=mode, scope=scope, resolver=scope_resolver,
                          signals=inference.signals, unknowns=inference.unknowns, origin=origin,
                          provisional_signals=provisional_signals, identity_labels=identities)
