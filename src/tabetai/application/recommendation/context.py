"""A default evidence-bearing context component for the ordinary recommender.

The context is local and read once. An explicitly selected, applicable
direction can supply a bounded ordinary search term, but never changes domain
constraints or establishes a restaurant fact. A missing reviewed release
leaves the ordinary score alone.
"""
from datetime import date, datetime, timezone
from math import isfinite
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

from tabetai.application.food.request import FoodError, load_context
from tabetai.domain.context_fit import CAP, _slot, context_bonus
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


def _request_food(args, context):
    """Split an explicit dish from a recognized venue-category filter."""
    from tabetai.application.search.dish import settle
    from tabetai.domain.market_food import known_genre
    raw = getattr(args,"requested_food",None)
    if raw is None:  # application callers that already supply normalized args
        raw = {k:getattr(args,k,None) for k in ("genre","dish","keyword")}
        if raw["dish"] or raw["keyword"]:
            raw["genre"] = None  # a normalized caller may have inferred it
    raw_genre = raw.get("genre")
    genre = None
    if isinstance(raw_genre,str) and raw_genre.strip():
        kind, terms = settle(raw_genre,None,market=getattr(args,"market",None) or "JP")
        if kind and not terms and known_genre(kind):
            genre = kind
    named = bool(raw.get("dish") or raw.get("keyword") or raw_genre and not genre
                 or context.get("craving_entity_ids"))
    return named, genre


def _compatible_genre(args, direction, genre):
    """A proven contrary category is not a flexible search hint.

    Names-only subjects may have no known category. An explicit recognized
    venue filter is then a real AND constraint on the observed branch, not
    an assertion that a dish belongs to a cuisine.
    """
    if not genre:
        return True
    from tabetai.application.search.dish import settle
    from tabetai.domain.cuisines import JAPANESE, WIDER
    from tabetai.domain.market_food import known_genre
    known,_ = settle(None,direction["search"],market=getattr(args,"market",None) or "JP")
    return (not known_genre(known) or known==genre or WIDER.get(known)==genre
            or genre=="washoku" and known in JAPANESE)


def _genre_evidence(row, info, genre):
    """Require a printed venue-category match; not a query-inferred genre."""
    if not genre:
        return True
    from tabetai.domain.cuisines import cuisine_id, JAPANESE, WIDER
    from tabetai.domain.market_food import matches_label
    labels = printed_labels(row,info)
    if not labels:
        return False
    for label in labels:
        label = label.removesuffix(" restaurant").strip()
        kind = cuisine_id(label)
        if (kind==genre or WIDER.get(kind)==genre or genre=="washoku" and kind in JAPANESE
                or matches_label(genre,label)):
            return True
    return False


def _explicit_subjects(args, context, repository):
    """A named request can receive matching context, never an unrelated suggestion.

    Parsed dish aliases are already curated; a unique exact identity is
    necessary. The inferred broad cuisine is not an additional requested dish.
    """
    terms = getattr(args, "dish", ()) or ()
    if isinstance(terms, str):
        terms = (terms,)
    if not terms:
        terms = (getattr(args, "keyword", None) or getattr(args, "genre", None),)
    from tabetai.application.food.context_guidance import exact_subject
    subjects = {subject for term in terms[:48] if (subject := exact_subject(repository, term))}
    # Multiple different identities from the parsed aliases are not a
    # reliable named target. A sidecar cannot broaden the explicit request.
    return frozenset(subjects) if len(subjects) == 1 else frozenset()


def _existing_constraints(args):
    # _check_options already loaded the memory. An empty/absent memory file
    # is not a dietary constraint; unreadable or companion needs remain a veto.
    return bool(_allergy_list(args) or _avoid_list(args) or _no_raw(args) or
                _pref_list(args) or getattr(args, "saved_needs", None) or
                (getattr(args, "dietary_memory", None) and not hasattr(args, "saved_needs")) or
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
    return bool(row.get("url") and (row.get("id") or row.get("provider_id")))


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
                 enabled=True, unknowns=(), origin="sidecar", identity_labels=None,
                 directions=(), advisory_signals=(), selection=None,
                 selection_source=None, required_genre=None, flexible=False):
        self.args, self.repository, self.mode = args, repository, mode
        self.signals, self.scope, self.resolver = tuple(signals), scope, resolver
        self.enabled, self.unknowns = enabled, tuple(unknowns)
        self.provisional_signals = tuple(provisional_signals)
        self.origin = origin
        self._unavailable = False
        self._identities = {}
        self._identity_labels = identity_labels
        self._observed, self._applied = set(), {}
        self.directions = tuple(directions)
        self.advisory_signals = tuple(advisory_signals)
        self.selection = selection
        self.selection_source = selection_source
        self.required_genre = required_genre
        self.flexible = flexible
        self._candidate_matches = set()
        self._candidate_coverage = {}
        self._candidate_stages = {}

    @property
    def selected(self):
        return self.selection is not None

    def selected_match(self, row, info, course=None):
        if not self.selected:
            return True
        chosen = self.selection["claim_id"]
        signals = tuple(s for s in self.advisory_signals if s.claim_id == chosen)
        return any(s.claim_id == chosen and (s.channel == "access" or proof != "provider_category")
                   for s, proof in self._matches(
                       row, info, course, signals=signals, allow_mentions=True))

    def general_alternative(self, row, info, course=None):
        """An ordinary same-city lead from a bounded, assessed pool, not dish proof.

        Explicit flexible permission is required. Never include a known
        conflicting branch, incompatible cuisine or unconfirmed timed visit.
        No further directory/detail request is initiated here.
        """
        if not self.selected or not self.flexible or not _source(row,info):
            return None
        if any(entry.get("market") not in (None,"",getattr(self.args,"market",None)) for entry in (row,info)):
            return None
        from tabetai.domain.context_evidence import branch_locality
        locality = branch_locality(row,info,self.resolver,getattr(self.args,"market",None))
        if locality.reason != "matched_source_locality" or self.scope not in locality.regions:
            return None
        if not _genre_evidence(row,info,self.required_genre):
            return None
        day,clock = getattr(self.args,"date",None),getattr(self.args,"time",None)
        from tabetai.domain.visit_policy import branch_reported_closure
        if branch_reported_closure(row, info, day):
            return None
        visit = restaurant_visit(row,info,day,clock,getattr(self.args,"destination",None))
        if visit and (visit.get("status")=="closed" or contradicts_seat(visit)):
            return None
        seats = (clock in (row.get("available_times") or ()) if clock else bool(row.get("available_times")))
        seats = bool(seats and day and not getattr(self.args,"people_assumed",False)
                     and row.get("online_booking") is not False and info.get("online_booking") is not False)
        if getattr(self.args,"available_only",False) and not seats:
            return None
        if day and clock and not ((visit and visit.get("status")=="open") or seats):
            return None
        if getattr(self.args,"now",False):
            from tabetai.domain.visit_policy import assess_visit
            if assess_visit(row,info,self.args)["tier"]!="confirmed":
                return None
        from urllib.parse import urlsplit
        try:
            url = urlsplit(row["url"])
            if url.scheme!="https" or not url.hostname or url.username is not None or url.port not in (None,443):
                return None
        except (KeyError,ValueError,TypeError):
            return None
        key = (row.get("provider"),str(row.get("id") or row.get("provider_id") or row.get("url")))
        return {
            "kind":"general_context_alternative","name":row.get("name"),"provider":row.get("provider"),
            "url":row["url"],"rating":row.get("rating"),"reviews":row.get("reviews"),
            "address":info.get("address") or row.get("address"),
            "context_status":"unverified","context_reason":self._candidate_coverage.get(key,"context_not_verified"),
            "locality_status":"verified_source" if locality.regions else "unverified_source",
            "requires_restaurant_confirmation":True,
        }

    def record_candidate_match(self, row, info, course=None):
        """Final emitted candidate, not a listing or speculative result."""
        if self.mode != "apply" or self.selected and not self.selected_match(row, info, course):
            return
        matches = self._matches(row, info, course, signals=self.advisory_signals,
                                allow_mentions=True)
        if matches:
            self._candidate_matches.add((row.get("provider"), str(row.get("id") or row.get("url"))))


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

    def _matches(self, row, info, course, *, signals=None, allow_mentions=False):
        signals = self.signals if signals is None else signals
        ident = (row.get("provider"), str(row.get("id") or row.get("provider_id") or row.get("url")))
        track = allow_mentions and info is not None and bool(signals) and self.mode == "apply"
        stages = set()
        if track:
            stages = self._candidate_stages.setdefault(ident,set())
            stages.add("assessed")
        def abstain(reason):
            if track:
                self._candidate_coverage[ident] = reason
            return ()
        if not self.enabled or self._unavailable or not signals:
            return ()
        if not _source(row, info):
            return abstain("source_identity_unverified")
        if track:
            stages.add("identity_verified")
        info = info or {}
        if any(entry.get("market") not in (None, "", getattr(self.args, "market", None)) for entry in (row, info)):
            return abstain("source_locality_conflict")
        day, clock = getattr(self.args, "date", None), getattr(self.args, "time", None)
        visit = restaurant_visit(row, info, day, clock, getattr(self.args, "destination", None))
        if visit and (visit.get("status") == "closed" or contradicts_seat(visit)):
            return abstain("visit_closed_or_conflicting")
        if day and clock:
            # A name/category alone cannot prove that a timed meal can happen.
            # Reuse existing same-date slots/hours, never probe for a hint.
            if not ((visit and visit.get("status") == "open") or
                    clock in (row.get("available_times") or ()) and not contradicts_seat(visit or {})):
                return abstain("visit_unconfirmed")
        if track:
            stages.add("visit_gate_passed")
        if self.selected and not _genre_evidence(row,info,self.required_genre):
            return abstain("required_genre_unverified")
        if track:
            stages.add("genre_gate_passed")
        from tabetai.domain.context_evidence import branch_locality, menu_matches, source_menu_title
        market = getattr(self.args, "market", None) or "JP"
        locality = branch_locality(row, info, self.resolver, market)
        regions = set(locality.regions)
        if regions:
            regions.add("place:" + market.lower())
            if track:
                stages.add("source_locality_verified")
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

            def remember(item, proof):
                # A native source title is stronger than a translated display
                # title. Composite mentions are advisory only; no assertion
                # of ingredients, origin, harvest, safety or reviewed points.
                name = source_menu_title(row, info, item)
                if key := self._canonical(name):
                    ordinary.add(key)
                    basis[key] = proof
                elif allow_mentions and self._identity_labels:
                    for key in menu_matches(name, self._identity_labels):
                        basis.setdefault(key, "provider_menu_named_mention")

            # Keep a bounded local scan; lookups are memoized per request.
            # The selected item receives the strongest source basis.
            for field in (("menu", "lunch_menu", "courses") if allow_mentions else ("menu", "lunch_menu")):
                if field == "lunch_menu" and (getattr(self.args, "meal", None) == "dinner" or clock and clock >= "16:00"):
                    continue
                for item in (info.get(field) or ())[:180]:
                    if available(item):
                        remember(item, "provider_menu_item")
            if course and available(course):
                if course.get("source") == "menu_fallback":
                    name = course.get("name_original") or course.get("name")
                    if (key := self._canonical(name)) and key in ordinary:
                        basis[key] = "selected_menu_item"
                else:
                    remember(course, "selected_menu_item")
        if self._unavailable:
            return abstain("context_catalog_unavailable")
        output = []
        for signal in signals:
            if track and signal.subject_id in basis and basis[signal.subject_id] != "provider_category":
                stages.add("native_menu_title_match")
            if track and (not signal.scope_region_ids or set(signal.scope_region_ids).intersection(regions)):
                stages.add("source_scope_match")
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
        if track:
            if output and (not self.selected or any(
                    s.claim_id == self.selection["claim_id"] and (s.channel == "access" or proof != "provider_category")
                    for s, proof in output)):
                self._candidate_coverage[ident] = "verified_named_match"
                stages.add("proof_eligible")
            elif not regions and any(s.scope_region_ids or s.weather_source_id for s in signals):
                self._candidate_coverage[ident] = locality.reason
            elif regions and all(s.scope_region_ids and not set(s.scope_region_ids).intersection(regions) for s in signals):
                self._candidate_coverage[ident] = "source_scope_mismatch"
            else:
                self._candidate_coverage[ident] = "no_verified_menu_match"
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
        from tabetai.application.food.context_guidance import public_signal
        return public_signal(signal)

    def provisional_for(self, row, info, course):
        """Final source-matched context only, never a rank component or host choice."""
        if self.mode != "apply":
            return None
        matches = [{**self._provisional_public(signal), "candidate_basis": basis}
                   for signal, basis in self._matches(row, info, course, signals=self.provisional_signals,
                                                      allow_mentions=True)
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
        elif status == "fallback" and self.directions:
            status = "reviewed_advisory" if self.mode == "apply" else "shadow"
        return {"mode": self.mode, "status": status, "origin": self.origin,
                "rank_mode": "reviewed" if self._applied else "ordinary",
                "reviewed_signals": len(self.signals) if self.enabled else 0,
                "listing_matches": len(self._observed) - detail_count, "detail_matches": detail_count,
                "points_changed_candidates": len({ident for _, ident in self._applied}),
                "detail_points_changed_candidates": detail_changes, "unknowns": sorted(unknowns),
                "provisional_signals": len(provisional),
                "context_directions": list(self.directions[:8]) if self.mode == "apply" else [],
                "context_candidate_matches": len(self._candidate_matches),
                "context_stage_counts": {stage: sum(stage in value for value in self._candidate_stages.values())
                                         for stage in ("assessed","identity_verified","visit_gate_passed","genre_gate_passed",
                                                       "source_locality_verified","native_menu_title_match","source_scope_match","proof_eligible")},
                "context_candidate_coverage": {reason: sum(value == reason for value in self._candidate_coverage.values())
                                               for reason in sorted(set(self._candidate_coverage.values()))},
                **({"selected_context_direction": self.selection,
                    "selection_source": self.selection_source,
                    "flexible_alternatives": self.flexible,
                    "selected_context_status": "matched" if self._candidate_matches else "no_verified_matches"}
                   if self.selected else {}),
                **({"provisional_directions": provisional[:8], "provisional_note": _PROVISIONAL_NOTE} if provisional else {})}


def prepare_context(args, *, repository=None, scope_resolver=None, as_of=None):
    """One validated request and pinned data read for the existing recommendation."""
    path = getattr(args, "meal_context", None)
    mode = getattr(args, "context_mode", None) or "apply"
    weather_label = getattr(args, "context_weather_area", None)
    precip = getattr(args, "context_precipitation_mm", None)
    origin = "sidecar" if path else "ordinary"
    selected = getattr(args, "context_direction", None)
    flexible = bool(getattr(args,"context_flexible",False))
    if flexible and not selected:
        raise _invalid("Flexible context alternatives require an explicitly selected applicable direction")

    def fallback(reason, *, mode=mode):
        if selected:
            raise _invalid("The selected context direction cannot be verified: " + reason)
        return ContextRanking(args, None, mode=mode, enabled=False, unknowns=(reason,), origin=origin, resolver=scope_resolver)
    if mode not in ("off", "shadow", "apply"):
        raise _invalid("Unknown context mode")
    if selected and mode != "apply":
        raise _invalid("Use a selected context direction only in context apply mode")
    if mode == "off":
        if path or weather_label or precip is not None or getattr(args, "occasion_id", None):
            raise _invalid("Remove the meal-context, occasion and weather options when using --context-mode off")
        return fallback("context_disabled", mode="off")
    if not path and (weather_label or precip is not None):
        raise _invalid("Weather provenance options require --meal-context")
    destination = getattr(args, "destination", None) or {}
    from tabetai.application.food.context_guidance import context_scope, read_context_guidance
    scope, region_ids = context_scope(getattr(args, "area", None), destination, scope_resolver=scope_resolver)
    if selected and not scope:
        raise _invalid("A selected context search needs an exact destination city; specify the city rather than guessing its market")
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
    named, required_genre = _request_food(args,supplied)
    constrained = bool(_existing_constraints(args) or supplied.get("preferences"))
    if selected and constrained:
        raise _invalid("A selected context direction cannot replace a preference/restriction")
    if flexible and named:
        raise _invalid("General alternatives cannot replace an explicit named dish or keyword")
    if selected and getattr(args,"requested_food",{}).get("genre") and not required_genre and not named:
        raise _invalid("The venue category is ambiguous")
    if constrained:
        # Duty-of-care conditions remain authoritative. Do not recommend food
        # on the basis of provisional associations or alter eligibility.
        if path and supplied.get("preferences"):
            try:
                load_context(supplied, _EntityMembership(repository or FoodRepository()))
            except FoodError:
                raise _invalid("Meal-context validation failed") from None
            except _CATALOG_ERRORS:
                raise _invalid("Explicit context preferences require a validated food catalog") from None
        return fallback("explicit_constraints_preserved")
    from tabetai.domain.meal_context import MealContext
    repository = repository or FoodRepository()
    as_of = as_of or datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    local_date = date.fromisoformat(args.date) if getattr(args, "date", None) else None
    try:
        meal = MealContext.from_validated(supplied, as_of=as_of, region_ids=region_ids,
            weather_scope_ids=weather_scopes, precipitation_mm=precip,
            explicit_food=named if selected else explicit, local_date=local_date)
        subjects = _explicit_subjects(args, supplied, repository) if (named if selected else explicit) else None
        if (named if selected else explicit) and not subjects:
            return fallback("explicit_intent_preserved")
        guidance = read_context_guidance(repository, context=meal, language=supplied["language"],
                                         subject_filter=subjects)
        inference = guidance.inference
        directions = tuple(guidance.directions)
        advisory = tuple(guidance.advisory_signals)
        provisional_signals = tuple(s for s in advisory if s.evidence_tier == "provisional")
        reviewed = inference.signals
        selection = None
        selection_source = None
        if selected or scope and named and subjects and len(directions)==1:
            chosen = [d for d in directions if (not selected or d["claim_id"] == selected) and d.get("search")
                      and d.get("subject_kind") in {"dish_family", "dish_variant", "ingredient", "ingredient_variant"}]
            if selected and len(chosen) != 1:
                raise _invalid("Select a current applicable context direction returned by food guide")
            if len(chosen)==1:
                direction = chosen[0]
                if not _compatible_genre(args,direction,required_genre):
                    if selected:
                        raise _invalid("The selected food conflicts with the requested cuisine")
                else:
                    selection = direction
                    selection_source = "chosen_direction" if selected else "explicit_food"
                    # Narrow to the actual requested food. A claim does not
                    # contribute points or substitute a different dish.
                    reviewed = ()
                    advisory = tuple(s for s in advisory if s.claim_id == direction["claim_id"])
                    provisional_signals = tuple(s for s in provisional_signals if s.claim_id == direction["claim_id"])
        if explicit and not directions:
            return fallback("explicit_intent_preserved")
        identities = _identity_labels(repository, (*reviewed, *advisory))
    except _CATALOG_ERRORS:
        return fallback("context_catalog_unavailable")
    except FoodError:
        raise
    except (ValueError, TypeError):
        if not path and not selected:
            return fallback("context_unavailable")
        raise _invalid("Meal context could not be safely assessed") from None
    return ContextRanking(args, repository, mode=mode, scope=scope, resolver=scope_resolver,
                          signals=reviewed, unknowns=guidance.unknowns, origin=origin,
                          enabled=guidance.enabled, provisional_signals=provisional_signals,
                          identity_labels=identities, directions=directions,
                          advisory_signals=advisory, selection=selection,
                          selection_source=selection_source, required_genre=required_genre,
                          flexible=flexible)


def apply_context_direction(args, ranker):
    """Route an accepted directional search through the existing one-pass query.

    The direction has been selected by the guest/host from applicable evidence;
    it therefore does not require a second recommendation or remote probe.
    Preserve date, area, budget and all other ordinary request fields.
    """
    if not ranker.selected:
        return
    direction = ranker.selection
    if ranker.flexible and ranker.selection_source == "chosen_direction":
        from .context_query import original_query
        ranker.ordinary_query = original_query(args)
    term = direction["search"]
    # Use the exact native label for the directory query on every provider.
    # Do not inflate an ingredient into a dish recipe or broad cuisine.
    args.keyword = term
    # Retain the parsed alias set for an explicit same identity. A selected
    # native label is also the actual directory term, not only a rank hint.
    args.dish = tuple(dict.fromkeys((term,*(getattr(args,"dish",()) or ()))))
    args.context_selected = True
    if ranker.selection_source == "explicit_food":
        if getattr(args,"select_stdin",False) or getattr(args,"muse_exchange",None):
            raise _invalid("Exact contextual food uses one bounded search and text-only assistance")
        # Auto-detached ordinary Muse runs inject these host expansion
        # switches. An explicit contextual food cannot use generic padding.
        for key in ("muse_once","next_batch","regional_alternatives","all_candidates","also_courses"):
            if hasattr(args,key):
                setattr(args,key,False)
