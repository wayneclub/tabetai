# Structured meal context

P3 is a pure context-inference layer over the existing validated v2 meal
request and pinned claim/source records. It does not fetch a provider, create
a weather forecast, evaluate actual venue supply, or write private state.
It never assigns ranking weights.

## Caller contract

Construct `MealContext.from_validated(context, as_of=..., region_ids=...,
weather_scope_ids=..., precipitation_mm=..., explicit_food=..., local_date=...,
calendar_occasions=(), validated_occasion_ids=())` after the existing request
validator, with the destination's explicit zone and trusted region IDs.
Adapt each selected installed repository row to
`ContextClaim(market, claim, sources, release_sha256, subject_id=None,
object_id=None, approved_identities={...}, evidence_tier="reviewed", admission={})`.
A changed canonical ID requires the exact authored → canonical binding
from the approved repository projection, never user text or a guessed alias.
Authored namespaces establish type; approved `dish_family:ramen` → `ramen`
retains its dish type. Reject either ID when explicitly rejected.
Conflicting typed identity or missing approval abstains.

`infer_context(context, records)` evaluates one bounded batch of records from
the same release. The immutable result has two disjoint channels:

| Field | Meaning |
|---|---|
| `signals` | Reviewed, current, supported/strong, typical/documented source-statement/expert-description context evidence with no unresolved exceptions. These may enter only the existing separately gated reviewed scoring path. |
| `provisional_signals` | Explicitly admitted, scoped, source-statement draft records; qualitative, provisional cultural context only. These are not reviewed evidence, numerical ranking inputs, eligibility or booking signals. |

Each signal carries canonical target, taste/access channel, predicate,
claim/source/release identifiers, source URL/publisher/date/locator,
confidence, original review status, preserved exceptions, scope and matched
intent paths. Weather signals include source and target time, and named
calendar signals include their explicit-request or dated-local-calendar basis.
Seasonal harvest records retain authored season type/supply semantics; a
crop's local harvest window is not evidence that a venue or supplier has it.
Mapping fields are frozen; host publication should explicitly select only
public metadata, or recursively convert mappings and tuples to JSON values.
Do not publish an unqualified claim when it has caveats.

The provisional envelope is populated solely from the pinned installed
repository's separately checked narrow allowlist, source rights basis,
record hashes and admission-validity window. Draft status and source rights
status stay unchanged. Domain rechecks envelope shape, identity, sources,
dates and scope; this is not a replacement for compiler/reader digest,
rights, review or activation validation. It does not turn a developer
admission into human review. Mixed releases, wrong markets, disputed
assertions, unknown evidence, expired records and unadmitted drafts abstain.
Historical, allergen, preparation, dietary-status and ingredient-composition
predicates do not enter this inference path. Provisional signals abstain in
the presence of explicit food, preferences or restrictions; downstream
eligibility and safety remain authoritative for all records.

## Scope, weather and occasions

The existing scope matcher handles AND predicates and OR regions/months.
Contextual affinities need grounded authored conditions/dates or the exact
scoped concept described below. Seasonal windows require authored local
months; unresolved offsets abstain. Provisional summer, winter, spring and
autumn associations require explicitly authored month scope; no country or
hemisphere-derived month assumptions. Provisional hot/cold and humid/dry
require the corresponding authored measured-weather condition, not a global
culinary temperature threshold. The region-association predicate requires
the actual exact destination-region ID and is advisory only.

Supported paths are `/market`, `/destination_id`, `/local_date`,
`/meal_period`, `/party_size`, `/occasion_ids`,
`/weather/temperature_c`, `/weather/humidity_percent` and
`/weather/precipitation_mm`. Weather must explicitly bind the destination.
Only observation/forecast with source, valid target and observed time;
maximum age 6h observation, 24h forecast; target within 3h of meal; no
future issue or observation. Climate averages do not trigger meal-time
directions. Optional precipitation is mm for the same source/time; a
rain association requires positive precipitation evidence, in addition to
any authored explicit threshold. It is never guessed from humidity. Hot
weather and rain can both apply independently. No provider/retrieval is
added by P3.

`occasion_ids` from explicit user intent are not a calendar. An exact scoped
`occasion:*` object can match a requested occasion as a theme without
asserting it occurs on the meal date. Such a signal says
`occasion_basis="user_requested"` with no calendar date. Arbitrary raw IDs
never satisfy another claim's occasion condition; use a validated explicit
ID or an actual matched calendar occurrence. For a dated local occurrence,
the trusted caller may supply `CalendarOccasion(occasion_id, market,
region_id, local_date, source_id, retrieved_at, source_url)`. Only exact
market/region/date and nonfuture source retrieval match. It must come from a
verified named local calendar event, never a generic "holiday" flag, fixed
month guess, fuzzy alias or the user's raw host JSON. Its source/date are
preserved. Local calendar dates derive from the explicit destination zone or
an explicitly supplied local date, without inventing meal time. No fallback
date or country dish list is defined in this module.

## Compatibility and acceptance

Existing reviewed context retains its previously gated scoring contract.
Legacy `domain/context_fit.py` fixed temperature/month nudges and
`application/food/request.py` legacy temperature/humidity/season seeds are
separate compatibility paths: never add both scores together. Missing local
context remains neutral. Exact user food choices suppress unsolicited taste
context, and access is advisory. Neither channel proves that a venue offers
the dish, is open or can meet a restriction.

Run `PYTHONPATH=src:tests python -m unittest tests.test_meal_context
tests.test_meal_context_provisional tests.test_recommendation_context_bridge`.
All rules, foods, calendars and admission evidence in the new focused
unit tests are synthetic, not public culture or legal rights claims. Runtime
release tests must additionally verify the installed artifact's digest and
admitted provenance; an actual named holiday provider must be verified
separately.
