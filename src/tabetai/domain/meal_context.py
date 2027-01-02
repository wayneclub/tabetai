"""Pure, release-scoped meal-context inference; no ranking, network or storage."""
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from math import isfinite
from types import MappingProxyType
from typing import Iterable, Mapping
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from tabetai.domain.food import claim_readiness, parse_instant
from tabetai.domain.food_policy import scope_state

OBSERVATION_MAX_AGE = timedelta(hours=6)
FORECAST_MAX_AGE = timedelta(hours=24)
WEATHER_TARGET_TOLERANCE = timedelta(hours=3)
_CONTEXT_PATHS = frozenset({
    "/market", "/destination_id", "/local_date", "/meal_period", "/party_size",
    "/occasion_ids", "/weather/temperature_c", "/weather/humidity_percent",
    "/weather/precipitation_mm",
})
_TASTE = frozenset({"dish_family", "dish_variant", "ingredient", "ingredient_variant"})
_ACCESS = frozenset({"venue_format", "service_style"})


def _freeze(value):
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    return value


def _number(value, minimum, maximum):
    return (value if type(value) in (int, float) and minimum <= value <= maximum
            and (type(value) is int or isfinite(value)) else None)


@dataclass(frozen=True)
class WeatherEvidence:
    basis: str
    target_at: datetime
    observed_at: datetime
    source_id: str
    scope_ids: frozenset[str]
    temperature_c: float | None
    humidity_percent: float | None
    precipitation_mm: float | None

    def readiness(self, *, meal_at, destination_id, as_of):
        if self.basis == "climate_average":
            return "weather_is_climate_average"
        if (self.basis not in {"observation", "forecast"} or
                not isinstance(self.source_id, str) or not self.source_id.strip()):
            return "weather_provenance_unknown"
        if not destination_id or destination_id not in self.scope_ids:
            return "weather_location_unknown_or_mismatch"
        if meal_at is None:
            return "weather_meal_time_unknown"
        if self.observed_at > as_of:
            return "weather_from_future"
        limit = OBSERVATION_MAX_AGE if self.basis == "observation" else FORECAST_MAX_AGE
        if as_of - self.observed_at > limit:
            return "weather_stale"
        if self.basis == "observation" and self.target_at > as_of:
            return "weather_observation_from_future"
        if abs(self.target_at - meal_at) > WEATHER_TARGET_TOLERANCE:
            return "weather_not_for_meal_time"
        return None


@dataclass(frozen=True)
class CalendarOccasion:
    """Trusted caller-supplied named occurrence from a dated local calendar.

    This is not a host JSON field, generic holiday flag, monthly inference,
    or proof that a venue is open. The caller owns the calendar verification.
    """
    occasion_id: str
    market: str
    region_id: str
    local_date: date
    source_id: str
    retrieved_at: str
    source_url: str

    def applies(self, *, market, regions, local_date, as_of):
        try:
            url = urlsplit(self.source_url)
            return (isinstance(self.occasion_id, str) and self.occasion_id.startswith("occasion:")
                    and self.market == market and self.region_id in regions
                    and type(self.local_date) is date and self.local_date == local_date
                    and isinstance(self.source_id, str) and self.source_id.startswith("source:")
                    and url.scheme == "https" and bool(url.hostname) and not url.username and not url.password
                    and parse_instant(self.retrieved_at) <= as_of)
        except (TypeError, ValueError):
            return False


@dataclass(frozen=True)
class MealContext:
    """Derived view of the existing validated v2 request; no private persistence.

    Constraints and preferences remain for downstream policy. This engine
    cannot infer dietary status, safe preparation, or actual venue facts.
    """
    market: str | None
    destination_id: str | None
    region_ids: frozenset[str]
    timezone: str
    as_of: datetime
    meal_at: datetime | None
    local_date: date | None
    meal_period: str
    party_size: int | None
    occasion_ids: tuple[str, ...]
    craving_entity_ids: tuple[str, ...]
    rejected_entity_ids: tuple[str, ...]
    restriction_ids: tuple[str, ...]
    preferences: tuple[Mapping, ...]
    explicit_food: bool
    weather: WeatherEvidence | None
    unknowns: tuple[str, ...]
    calendar_occasions: tuple[CalendarOccasion, ...] = ()
    validated_occasion_ids: tuple[str, ...] = ()

    @classmethod
    def from_validated(cls, context: Mapping, *, as_of: str,
                       region_ids: Iterable[str] = (), weather_scope_ids: Iterable[str] = (),
                       precipitation_mm: float | None = None, explicit_food: bool = False,
                       local_date: date | None = None,
                       calendar_occasions: Iterable[CalendarOccasion] = (),
                       validated_occasion_ids: Iterable[str] = ()):
        """Time zone and geography are validated by the caller, not inferred.

        Supplemental precipitation must be mm for the same evidence target,
        not a rain probability. Weather scope must bind the exact destination.
        """
        now = parse_instant(as_of)
        zone = ZoneInfo(context["timezone"])
        meal = parse_instant(context["meal_at"]) if context.get("meal_at") else None
        if local_date is not None and type(local_date) is not date:
            raise ValueError("Expected a local calendar date")
        if meal is not None:
            inferred_date = meal.astimezone(zone).date()
            if local_date is not None and inferred_date != local_date:
                raise ValueError("Local date does not match meal time")
            local_date = inferred_date
        destination = context.get("destination_id")
        regions = frozenset(region_ids) | ({destination} if destination else set())
        details = context.get("weather")
        weather, unknowns = None, []
        if details:
            try:
                weather = WeatherEvidence(
                    basis=details["basis"], target_at=parse_instant(details["target_at"]),
                    observed_at=parse_instant(details["observed_at"]), source_id=details["source_id"],
                    scope_ids=frozenset(weather_scope_ids),
                    temperature_c=_number(details.get("temperature_c"), -100, 70),
                    humidity_percent=_number(details.get("humidity_percent"), 0, 100),
                    precipitation_mm=_number(precipitation_mm, 0, 10000))
            except (KeyError, TypeError, ValueError):
                unknowns.append("weather_provenance_unknown")
        else:
            unknowns.append("weather_unknown")
        if weather:
            if reason := weather.readiness(meal_at=meal, destination_id=destination, as_of=now):
                unknowns.append(reason)
                weather = None
        if local_date is None:
            unknowns.append("local_date_unknown")
        if not destination:
            unknowns.append("destination_unknown")
        cravings = tuple(context.get("craving_entity_ids") or ())
        requested_occasions = tuple(context.get("occasion_ids") or ())
        named = tuple(sorted(x for x in set(requested_occasions).intersection(validated_occasion_ids)
                             if isinstance(x, str) and x.startswith("occasion:")))
        calendar = []
        for event in calendar_occasions:
            if isinstance(event, CalendarOccasion) and event.applies(
                    market=context.get("market"), regions=regions, local_date=local_date, as_of=now):
                calendar.append(event)
            else:
                unknowns.append("context_calendar_occurrence_unverified")
        return cls(
            market=context.get("market"), destination_id=destination, region_ids=regions,
            timezone=context["timezone"], as_of=now, meal_at=meal, local_date=local_date,
            meal_period=context.get("meal_period") or "unknown", party_size=context.get("party_size"),
            occasion_ids=requested_occasions, craving_entity_ids=cravings,
            rejected_entity_ids=tuple(context.get("rejected_entity_ids") or ()),
            restriction_ids=tuple(context.get("restriction_ids") or ()),
            preferences=tuple(_freeze(row) for row in context.get("preferences") or ()),
            explicit_food=bool(explicit_food or cravings), weather=weather,
            unknowns=tuple(sorted(set(unknowns))),
            calendar_occasions=tuple(calendar), validated_occasion_ids=named)

    def applicable_calendar_occasions(self):
        return tuple(event for event in self.calendar_occasions
                     if isinstance(event, CalendarOccasion) and event.applies(
                         market=self.market, regions=self.region_ids,
                         local_date=self.local_date, as_of=self.as_of))

    def scope_facts(self):
        return {
            "market": self.market, "destination_id": self.destination_id,
            "local_date": self.local_date.isoformat() if self.local_date else None,
            "meal_period": self.meal_period, "party_size": self.party_size,
            "occasion_ids": sorted({x for x in self.validated_occasion_ids
                                    if x in self.occasion_ids and isinstance(x, str)
                                    and x.startswith("occasion:")}
                                   | {e.occasion_id for e in self.applicable_calendar_occasions()}),
            "weather": {k: getattr(self.weather, k) if self.weather else None for k in
                        ("temperature_c", "humidity_percent", "precipitation_mm")},
        }


@dataclass(frozen=True)
class ContextClaim:
    """Validated v2 record from the same pinned release.

    Changed canonical IDs require explicit exact bindings from the approved
    repository projection, never host-submitted text or guessed aliases.
    """
    market: str
    claim: Mapping
    sources: Mapping
    release_sha256: str
    subject_id: str | None = None
    object_id: str | None = None
    approved_identities: Mapping[str, str] = field(default_factory=dict)
    # These fields are populated by the pinned repository, never by a host
    # supplied context or unaudited preview. They do not assert human review.
    evidence_tier: str = "reviewed"
    admission: Mapping = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "claim", _freeze(self.claim))
        object.__setattr__(self, "sources", _freeze(self.sources))
        object.__setattr__(self, "approved_identities", _freeze(self.approved_identities))
        object.__setattr__(self, "admission", _freeze(self.admission))


def _approved_id(record, authored, resolved):
    if not isinstance(authored, str) or ":" not in authored:
        return None
    chosen = authored if resolved is None else resolved
    if (not isinstance(chosen, str) or not chosen or len(chosen) > 180 or not chosen.isascii()
            or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_.:-" for c in chosen)):
        return None
    if record.approved_identities.get(authored, authored) != chosen:
        return None
    if ":" in chosen and chosen.partition(":")[0] != authored.partition(":")[0]:
        return None
    return chosen


@dataclass(frozen=True)
class ContextSignal:
    subject_id: str
    concept_id: str | None
    channel: str
    claim_id: str
    source_ids: tuple[str, ...]
    intent_paths: tuple[str, ...]
    release_sha256: str
    basis: str
    scope_region_ids: tuple[str, ...]
    months: tuple[int, ...]
    year: int | None
    weather_source_id: str | None
    weather_target_at: str | None
    evidence_tier: str = "reviewed"
    confidence: str | None = None
    review_status: str | None = None
    exceptions: tuple[str, ...] = ()
    predicate: str | None = None
    source_details: tuple[Mapping, ...] = ()
    occasion_basis: str | None = None
    occasion_source_id: str | None = None
    occasion_date: str | None = None
    admission: Mapping = field(default_factory=dict)
    occasion_source_url: str | None = None
    season_type: str | None = None
    season_supply: str | None = None


@dataclass(frozen=True)
class ContextInference:
    # Only these reviewed signals may reach the previously gated score.
    signals: tuple[ContextSignal, ...]
    unknowns: tuple[str, ...]
    # Distinct advisory channel; never a score, available-menu or safety fact.
    provisional_signals: tuple[ContextSignal, ...] = ()


def _conditions_valid(conditions):
    for c in conditions:
        path, op, wanted = c["intent_path"], c["operator"], c["value"]
        if path not in _CONTEXT_PATHS:
            return False
        if op in {"gte", "lte"}:
            if (path not in {"/party_size", "/weather/temperature_c", "/weather/humidity_percent",
                            "/weather/precipitation_mm"} or type(wanted) not in (int, float)
                    or type(wanted) is float and not isfinite(wanted)):
                return False
        elif op == "in":
            if not isinstance(wanted, tuple) or not wanted or any(type(x) is not str for x in wanted):
                return False
        elif op == "eq":
            if type(wanted) not in (str, int, float) or type(wanted) is float and not isfinite(wanted):
                return False
        else:
            return False
    return True


def _scope_for_policy(scope):
    return {**scope, "conditions": [
        {**c, "value": list(c["value"]) if isinstance(c["value"], tuple) else c["value"]}
        for c in scope["conditions"]
    ]}


_ADMISSION_FIELDS = frozenset({"claim_id", "claim_sha256", "source_sha256", "checked_at", "valid_until", "rights"})


def _digest_like(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _https(value):
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
        return parsed.scheme == "https" and bool(parsed.hostname) and not parsed.username and not parsed.password
    except ValueError:
        return False


def _provisional_ready(record, now):
    """Recheck admissibility envelope, not the repository's hash/rights proof.

    The installed compiler and reader verify row digests, rights evidence
    and the allowlist; a caller cannot turn a draft into reviewed evidence.
    Explicit static evidence can lack review dates but not an admission
    window. Nothing here claims ownership or grants redistribution rights.
    """
    claim, proof = record.claim, record.admission
    try:
        if (set(proof) != _ADMISSION_FIELDS or proof["claim_id"] != claim["id"]
                or not _digest_like(proof["claim_sha256"])
                or set(proof["source_sha256"]) != set(claim["source_ids"])
                or not all(_digest_like(x) for x in proof["source_sha256"].values())
                or not parse_instant(proof["checked_at"]) <= now < parse_instant(proof["valid_until"])
                or claim["review_status"] != "draft" or claim["reviewed_at"] or claim["reviewer"]
                or claim["basis"] != "source_statement" or claim["confidence"] not in {"tentative", "supported", "strong"}
                or claim["assertion"] not in {"documented", "typical"}
                or claim.get("legacy") is not None or not claim["scope"]["region_ids"]):
            return False
        if claim["verified_at"] and parse_instant(claim["verified_at"]) > now:
            return False
        freshness = claim["freshness"]
        if any(v and parse_instant(v) <= now for v in (freshness["expires_at"], freshness["next_review_at"])):
            return False
        if not all(any(link["source_id"] == sid and isinstance(link["locator"], str) and link["locator"].strip()
                       for link in claim["evidence"]) for sid in claim["source_ids"]):
            return False
        rights = proof["rights"]
        if (len(rights) != len(claim["source_ids"]) or {item["source_id"] for item in rights} != set(claim["source_ids"])
                or any(set(item) != {"source_id", "basis", "terms_url", "evidence"} or
                       not item["basis"] or not _https(item["terms_url"]) or not item["evidence"] for item in rights)):
            return False
        for sid in claim["source_ids"]:
            source = record.sources[sid]
            if (source["id"] != sid or source["kind"] != "official" or not _https(source["url"])
                    or not parse_instant(source["retrieved_at"]) <= parse_instant(proof["checked_at"])
                    or source.get("published_at") and parse_instant(source["published_at"]) > now):
                return False
        return bool(claim["source_ids"])
    except (KeyError, AttributeError, TypeError, ValueError):
        return False


def _source_details(record):
    rows = []
    for sid in sorted(record.claim["source_ids"]):
        source = record.sources[sid]
        # No source body, review text, scraper or private history.
        rows.append(_freeze(dict(id=sid, url=source.get("url"), publisher=source.get("publisher"),
                                 retrieved_at=source.get("retrieved_at"), published_at=source.get("published_at"),
                                 kind=source.get("kind"), rights_status=(source.get("rights") or {}).get("status"),
                                 locators=tuple(link["locator"] for link in record.claim["evidence"]
                                                if link["source_id"] == sid))))
    return tuple(rows)


def _occasion(context, authored, canonical):
    """Exact user intent or a dated, trusted, locality-bound occurrence."""
    names = {authored, canonical}
    if names.intersection(context.occasion_ids):
        # Matching the approved scoped authored object validates the explicit
        # user ID. This is a desired theme, not an assertion about today's date.
        return "user_requested", None, None, None
    for event in context.applicable_calendar_occasions():
        if event.occasion_id in names:
            return "dated_local_calendar", event.source_id, event.local_date.isoformat(), event.source_url
    return None, None, None, None


def infer_context(context: MealContext, records: Iterable[ContextClaim]) -> ContextInference:
    """Keep reviewed rank evidence and provisional advisory context separate.

    Scope, constraints and fresh actual measurements precede use. Provisional
    facts never establish ingredients, dietary status or actual venue facts.
    """
    rows = tuple(records)
    unknowns, signals, provisional_signals = set(context.unknowns), {}, {}
    if not rows:
        return ContextInference((), tuple(sorted(unknowns | {"context_evidence_missing"})))
    if len({row.release_sha256 for row in rows}) != 1 or not rows[0].release_sha256:
        return ContextInference((), tuple(sorted(unknowns | {"context_release_mismatch"})))
    day = context.local_date
    for record in rows:
        claim = record.claim
        if not context.market or record.market != context.market:
            continue
        provisional = record.evidence_tier == "provisional"
        if record.evidence_tier not in {"reviewed", "provisional"}:
            unknowns.add("context_claim_unverified_or_conditional")
            continue
        allowed = {"contextual_affinity", "seasonal_window"}
        if provisional:
            allowed.add("associated_with_place")
        if claim["predicate"] not in allowed:
            continue
        authored_subject = claim["subject"]
        kind = authored_subject.partition(":")[0]
        if kind not in _TASTE | _ACCESS:
            continue
        subject = _approved_id(record, authored_subject, record.subject_id)
        if subject is None:
            unknowns.add("context_identity_unverified")
            continue
        if {subject, authored_subject}.intersection(context.rejected_entity_ids):
            continue
        channel = "access" if kind in _ACCESS else "taste"
        if channel == "taste" and context.explicit_food:
            continue
        if provisional:
            # Keep all explicit preference/restriction choices authoritative;
            # do not promote a generic association into a constraint-aware fit.
            if context.preferences or context.restriction_ids or context.explicit_food:
                continue
            if not _provisional_ready(record, context.as_of):
                unknowns.add("context_provisional_not_admitted")
                continue
        elif (claim["basis"] not in {"source_statement", "expert_description"}
                or claim["assertion"] not in {"documented", "typical"}
                or claim["confidence"] not in {"supported", "strong"} or claim["exceptions"]
                or claim_readiness(claim, record.sources, as_of=context.as_of.isoformat())["status"]
                != "evidence_current"):
            unknowns.add("context_claim_unverified_or_conditional")
            continue
        scope, value = claim["scope"], claim["value"]
        if not _conditions_valid(scope["conditions"]):
            unknowns.add("context_condition_unsupported")
            continue
        fields = context.scope_facts()
        paths = {c["intent_path"] for c in scope["conditions"]}
        if scope["months"] or scope["year"]:
            paths.add("/meal_at")
        if scope["region_ids"]:
            paths.add("/destination_id")
        months, concept = tuple(scope["months"]), None
        occasion_basis = occasion_source = occasion_date = occasion_url = None
        season_type = season_supply = None
        if claim["predicate"] == "seasonal_window":
            if channel != "taste" or value["kind"] != "season" or not value["months"]:
                continue
            if record.object_id is not None:
                unknowns.add("context_identity_unverified")
                continue
            if value["regional_offset_days"] not in (0, None):
                unknowns.add("context_season_offset_unresolved")
                continue
            if not day:
                unknowns.add("context_condition_unknown")
                continue
            if day.month not in value["months"]:
                continue
            months = tuple(m for m in value["months"] if not months or m in months)
            paths.add("/meal_at")
            season_type, season_supply = value.get("season_type"), value.get("supply")
        elif value["kind"] == "entity_ref":
            authored_concept = value["entity_id"]
            concept = _approved_id(record, authored_concept, record.object_id)
            if concept is None:
                unknowns.add("context_identity_unverified")
                continue
            if claim["predicate"] == "associated_with_place":
                # Actual regional association, not proof of venue supply.
                if not authored_concept.startswith("place:") or not {concept, authored_concept}.intersection(context.region_ids):
                    continue
                paths.add("/destination_id")
            elif authored_concept.startswith("occasion:"):
                occasion_basis, occasion_source, occasion_date, occasion_url = _occasion(context, authored_concept, concept)
                if not occasion_basis:
                    unknowns.add("context_occasion_unknown")
                    continue
                fields["occasion_ids"] = sorted(set(fields["occasion_ids"]) | {concept, authored_concept})
                paths.add("/occasion_ids")
            elif authored_concept.startswith("context_concept:"):
                if authored_concept == "context_concept:rain":
                    # Positive measured/forecast precipitation establishes rain
                    # evidence, not a culinary cutoff or popularity effect.
                    if context.weather is None or context.weather.precipitation_mm is None:
                        unknowns.add("context_condition_unknown")
                        continue
                    if context.weather.precipitation_mm <= 0:
                        continue
                    paths.add("/weather/precipitation_mm")
                elif provisional and authored_concept in {
                        "context_concept:summer", "context_concept:winter",
                        "context_concept:spring", "context_concept:autumn"} and not scope["months"]:
                    # No universal northern-hemisphere month mapping.
                    unknowns.add("context_rule_not_grounded")
                    continue
                elif provisional and authored_concept in {
                        "context_concept:hot", "context_concept:cold",
                        "context_concept:humid", "context_concept:dry"}:
                    measured_path = ("/weather/temperature_c" if authored_concept in
                                     {"context_concept:hot", "context_concept:cold"}
                                     else "/weather/humidity_percent")
                    if measured_path not in paths:
                        unknowns.add("context_rule_not_grounded")
                        continue
                elif not (scope["conditions"] or scope["months"] or scope["year"]):
                    unknowns.add("context_rule_not_grounded")
                    continue
            else:
                continue
        else:
            continue
        state = scope_state(_scope_for_policy(scope), fields, set(context.region_ids),
                            day.month if day else None, day.year if day else None)
        if state != "applies":
            if state == "unknown":
                unknowns.add("context_condition_unknown")
            continue
        weather = context.weather if any(p.startswith("/weather/") for p in paths) else None
        signal = ContextSignal(subject, concept, channel, claim["id"], tuple(sorted(claim["source_ids"])),
                               tuple(sorted(paths)), record.release_sha256, claim["basis"],
                               tuple(sorted(scope["region_ids"])), tuple(sorted(months)), scope["year"],
                               weather.source_id if weather else None, weather.target_at.isoformat() if weather else None,
                               evidence_tier=record.evidence_tier, confidence=claim["confidence"],
                               review_status=claim["review_status"], exceptions=tuple(claim["exceptions"]),
                               predicate=claim["predicate"], source_details=_source_details(record),
                               occasion_basis=occasion_basis, occasion_source_id=occasion_source,
                               occasion_date=occasion_date, occasion_source_url=occasion_url,
                               admission=record.admission, season_type=season_type, season_supply=season_supply)
        target = provisional_signals if provisional else signals
        target[signal.subject_id, signal.concept_id or "", signal.claim_id] = signal
    if not signals and not provisional_signals:
        unknowns.add("context_evidence_not_applicable")
    return ContextInference(tuple(signals[k] for k in sorted(signals)), tuple(sorted(unknowns)),
                            tuple(provisional_signals[k] for k in sorted(provisional_signals)))
