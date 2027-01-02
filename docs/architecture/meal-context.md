# Structured meal context

P3 introduces pure, opt-in inference over the existing validated v2 meal-context
and reviewed claim/source records. No ranking, runtime schema, release evidence,
provider calls, weather API or private storage is introduced by P3 itself.

Construct `MealContext.from_validated(context, as_of=..., region_ids=...,
weather_scope_ids=..., precipitation_mm=..., explicit_food=..., local_date=...)`
after the existing request validator, with the destination's explicit zone.
Adapt each trusted, pinned repository row to
`ContextClaim(market, claim, sources, release_sha256, subject_id=None,
object_id=None, approved_identities={...})`. The exact authored → canonical
binding comes from the approved repository projection, never user text or a
guessed alias. Authored namespaces establish type; approved
`dish_family:ramen` → `ramen` retains its dish type. Reject either ID when
explicitly rejected. Conflicting typed identity or missing approval abstains.

`infer_context(context, records)` evaluates this bounded batch; each
immutable signal includes canonical subject/concept, taste/access channel,
claim/source/release IDs, scope, intent paths and weather provenance.
Only approved current, supported/strong, typical/documented
source-statement/expert-description claims apply. Disputed, stale and
unresolved exceptions abstain. Mixed releases and wrong markets abstain.
No claim implies a venue offers a dish, is open, or is safe for a restriction.

The existing scope matcher handles AND predicates and OR regions/months.
Contextual affinities require explicitly authored conditions or months/year;
no northern-hemisphere assumption. Seasonal windows require authored local
months; unresolved offsets abstain. Supported paths are
`/market`, `/destination_id`, `/local_date`, `/meal_period`, `/party_size`,
`/occasion_ids`, `/weather/temperature_c`, `/weather/humidity_percent`,
`/weather/precipitation_mm`. No hardcoded country dishes or culinary temperature
thresholds. Match rain and heat independently. Exact cravings suppress
unsolicited taste suggestions; access remains advisory; beverage directions
are not synthesized. Existing restrictions and goal eligibility remain
authoritative. No missing data penalty.

Weather must explicitly bind the destination. Only observation/forecast
with source, valid target and observed time; provisional maximum age 6h
observation, 24h forecast; target within 3h of meal; no future issue or future
observation. Climate averages do not trigger specific weather directions.
Optional precipitation is mm for the same source/time, never inferred from
humidity. Local calendar dates derive from explicit destination zone or
explicitly supplied local date, without inventing meal time.

Compatibility: `domain/context_fit.py` fixed 10/28°C and northern-month
nudge, and `application/food/request.py` legacy 12/27°C/humidity/season seeds,
remain legacy-only until P4/P5 acceptance. Do not add both signals together.
A missing reviewed corpus or date/location/weather remains neutral.

Run `PYTHONPATH=src:tests python -m unittest tests.test_meal_context`.
All scenario rules/foods in these tests are fictional; the plain core ID
crosswalk illustrates existing registry shape rather than a culinary assertion.
