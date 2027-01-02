"""An optional, evidence-bearing context component for the ordinary recommender.

The context is local, read once, and never determines a directory query or
represents a restaurant fact. No review, venue or personal-history read is
introduced here. A missing reviewed release leaves the ordinary score alone.
"""
from datetime import date, datetime, timezone
from math import isfinite
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from tabetai.application.food.request import FoodError, load_context
from tabetai.domain.context_fit import CAP, _slot, context_bonus
from tabetai.domain.destination import context_scope_id
from tabetai.domain.food import parse_instant
from tabetai.domain.food_hours import restaurant_visit, contradicts_seat
from tabetai.domain.ranking import _genre_tokens, printed_labels
from tabetai.domain.signals import _allergy_list, _avoid_list, _no_raw, _pref_list
from tabetai.domain.venue import identity_conflict
from tabetai.storage.food_knowledge import decode
from tabetai.storage.food_repository import FoodRepository


MAX_INPUT = 1024 * 1024
MAX_SIGNAL_POINTS = 2.0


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


def _match_intent(args, context, destination, scope):
    if context["intent"] not in ("recommend", "explore", "revise"):
        raise _invalid("The meal context must request restaurant recommendations")
    if context["market"] != destination.get("market") or context["timezone"] != destination.get("timezone"):
        raise _invalid("The meal context and recommendation destination must agree")
    if context.get("destination_id") and context["destination_id"] != scope:
        raise _invalid("The meal context destination must identify the resolved city")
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
        ordinary_period = _slot(args)
        if ordinary_period == "tea":
            ordinary_period = "afternoon"
        elif ordinary_period == "late":
            ordinary_period = "after_midnight" if clock and clock < "04:00" else "late_night"
        if ordinary_period and given_period != ordinary_period:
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


class ContextRanking:
    def __init__(self, args, repository, *, mode, signals=(), scope=None, resolver=None, enabled=True, unknowns=()):
        self.args, self.repository, self.mode = args, repository, mode
        self.signals, self.scope, self.resolver = tuple(signals), scope, resolver
        self.enabled, self.unknowns = enabled, tuple(unknowns)
        self._identities = {}
        self._observed, self._applied = set(), {}

    def _canonical(self, value):
        if not isinstance(value, str) or not value.strip() or len(value) > 180:
            return None
        if value not in self._identities:
            hits = self.repository.resolve_identity(value, folded=False)
            self._identities[value] = hits[0]["id"] if len(hits) == 1 else None
        return self._identities[value]

    def _matches(self, row, info, course):
        if not self.enabled or not self.signals or not _source(row, info):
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
        output = []
        for signal in self.signals:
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
        matches = self._matches(row, info, course)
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

    def summary(self):
        detail_count = sum(detail for detail, _ in self._observed)
        detail_changes = sum(detail for detail, _ in self._applied)
        status = ("fallback" if not self.enabled or not self.signals else
                  "shadow" if self.mode == "shadow" else
                  "applied" if self._applied else "reviewed_no_change")
        return {"mode": self.mode, "status": status, "reviewed_signals": len(self.signals) if self.enabled else 0,
                "listing_matches": len(self._observed) - detail_count, "detail_matches": detail_count,
                "points_changed_candidates": len({ident for _, ident in self._applied}),
                "detail_points_changed_candidates": detail_changes, "unknowns": list(self.unknowns)}


def prepare_context(args, *, repository=None, scope_resolver=None, as_of=None):
    """Validate before provider construction; no inference on draft inputs."""
    path = getattr(args, "meal_context", None)
    if not path:
        if any(getattr(args, key, None) is not None for key in (
            "context_mode", "context_weather_area", "context_precipitation_mm")):
            raise _invalid("Context options require --meal-context")
        return None
    from tabetai.domain.meal_context import ContextClaim, MealContext, infer_context
    repository = repository or FoodRepository()
    # No user-provided database/claim/source paths. Only the pinned runtime
    # repository can admit evidence; schema validation does not grant trust.
    supplied = _read_context(path)
    try:
        context = load_context(supplied, _EntityMembership(repository))
    except FoodError:
        raise _invalid("Meal-context validation failed") from None
    destination = getattr(args, "destination", None) or {}
    scope = context_scope_id(destination)
    if not scope_resolver or scope_resolver(getattr(args, "area", None), destination.get("market")) != scope:
        scope = None
    _match_intent(args, context, destination, scope)
    mode = getattr(args, "context_mode", None) or "shadow"
    if mode not in ("shadow", "apply"):
        raise _invalid("Unknown context mode")
    weather_label = getattr(args, "context_weather_area", None)
    # A verified canonical route ID and its independently resolved exact
    # locality label are equivalent. Never infer any broader geography.
    weather_scope = (scope if scope and weather_label == scope else
                     scope_resolver(weather_label, destination["market"])
                     if weather_label and scope_resolver else None)
    weather_scopes = (scope,) if scope and weather_scope == scope else ()
    precip = getattr(args, "context_precipitation_mm", None)
    if precip is not None and (not weather_scopes or not context.get("weather") or
                               type(precip) not in (float, int) or not isfinite(precip) or not 0 <= precip <= 10000):
        raise _invalid("Precipitation requires a valid amount and weather at the resolved meal locality")
    as_of = as_of or datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    local_date = date.fromisoformat(args.date) if getattr(args, "date", None) else None
    explicit = _explicit_food(args, context)
    try:
        meal = MealContext.from_validated(context, as_of=as_of,
            region_ids=(scope,) if scope else (), weather_scope_ids=weather_scopes,
            precipitation_mm=precip, explicit_food=explicit, local_date=local_date)
        claims = repository.context_claims(destination["market"], as_of,
            month=local_date.month if local_date else None,
            region_ids=(scope,) if scope else (), year=local_date.year if local_date else None)
        records = []
        for row in claims:
            mapping = {row.claim["subject"]: row.canonical_subject}
            if row.claim["value"]["kind"] == "entity_ref":
                mapping[row.claim["value"]["entity_id"]] = row.canonical_object
            records.append(ContextClaim(row.market, row.claim, {s["id"]: s for s in row.sources},
                row.release_sha256, row.canonical_subject, row.canonical_object, approved_identities=mapping))
        inference = infer_context(meal, records)
    except (ValueError, TypeError):
        # Bad sidecar values must not execute a search; unavailable reviewed
        # release is represented by an empty repository result, not exception.
        raise _invalid("Meal context could not be safely assessed") from None
    return ContextRanking(args, repository, mode=mode, scope=scope, resolver=scope_resolver,
                          enabled=not explicit and not _existing_constraints(args) and not context.get("preferences"),
                          signals=inference.signals, unknowns=inference.unknowns)
