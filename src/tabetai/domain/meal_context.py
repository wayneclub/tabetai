"""Pure, release-scoped meal-context inference; no ranking, network or storage."""
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from math import isfinite
from types import MappingProxyType
from typing import Iterable, Mapping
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

    @classmethod
    def from_validated(cls, context: Mapping, *, as_of: str,
                       region_ids: Iterable[str] = (), weather_scope_ids: Iterable[str] = (),
                       precipitation_mm: float | None = None, explicit_food: bool = False,
                       local_date: date | None = None):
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
        return cls(
            market=context.get("market"), destination_id=destination, region_ids=regions,
            timezone=context["timezone"], as_of=now, meal_at=meal, local_date=local_date,
            meal_period=context.get("meal_period") or "unknown", party_size=context.get("party_size"),
            occasion_ids=tuple(context.get("occasion_ids") or ()), craving_entity_ids=cravings,
            rejected_entity_ids=tuple(context.get("rejected_entity_ids") or ()),
            restriction_ids=tuple(context.get("restriction_ids") or ()),
            preferences=tuple(_freeze(row) for row in context.get("preferences") or ()),
            explicit_food=bool(explicit_food or cravings), weather=weather,
            unknowns=tuple(sorted(set(unknowns))))

    def scope_facts(self):
        return {
            "market": self.market, "destination_id": self.destination_id,
            "local_date": self.local_date.isoformat() if self.local_date else None,
            "meal_period": self.meal_period, "party_size": self.party_size,
            "occasion_ids": list(self.occasion_ids),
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

    def __post_init__(self):
        object.__setattr__(self, "claim", _freeze(self.claim))
        object.__setattr__(self, "sources", _freeze(self.sources))
        object.__setattr__(self, "approved_identities", _freeze(self.approved_identities))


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


@dataclass(frozen=True)
class ContextInference:
    signals: tuple[ContextSignal, ...]
    unknowns: tuple[str, ...]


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


def infer_context(context: MealContext, records: Iterable[ContextClaim]) -> ContextInference:
    """Neutral abstention for stale, unsupported, or unknown conditions.

    Taste and access soft directions retain provenance. Exact cravings and
    rejections win; downstream restriction/eligibility policy is authoritative.
    """
    rows = tuple(records)
    unknowns, signals = set(context.unknowns), {}
    if not rows:
        return ContextInference((), tuple(sorted(unknowns | {"context_evidence_missing"})))
    if len({row.release_sha256 for row in rows}) != 1 or not rows[0].release_sha256:
        return ContextInference((), tuple(sorted(unknowns | {"context_release_mismatch"})))
    fields, day = context.scope_facts(), context.local_date
    for record in rows:
        claim = record.claim
        if not context.market or record.market != context.market:
            continue
        if claim["predicate"] not in {"contextual_affinity", "seasonal_window"}:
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
        if (claim["basis"] not in {"source_statement", "expert_description"}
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
        paths = {c["intent_path"] for c in scope["conditions"]}
        if scope["months"] or scope["year"]:
            paths.add("/meal_at")
        if scope["region_ids"]:
            paths.add("/destination_id")
        months, concept = tuple(scope["months"]), None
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
        else:
            if value["kind"] != "entity_ref":
                continue
            authored_concept = value["entity_id"]
            if not authored_concept.startswith("context_concept:"):
                continue
            concept = _approved_id(record, authored_concept, record.object_id)
            if concept is None:
                unknowns.add("context_identity_unverified")
                continue
            if not (scope["conditions"] or scope["months"] or scope["year"]):
                unknowns.add("context_rule_not_grounded")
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
                               weather.source_id if weather else None, weather.target_at.isoformat() if weather else None)
        signals[(signal.subject_id, signal.concept_id or "", signal.claim_id)] = signal
    if not signals:
        unknowns.add("context_evidence_not_applicable")
    return ContextInference(tuple(signals[k] for k in sorted(signals)), tuple(sorted(unknowns)))
