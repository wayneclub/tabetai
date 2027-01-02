# Typed evidence paths (shadow only)

The installed skill has an offline, opt-in graph read. It uses the same
validated **FoodRepository** and pinned packaged SQLite catalog as
`food resolve` and `food guide`. It neither walks the authoring topology nor
opens a second database. It does not change recommendation ranking, provider
calls, menus, booking, personal preferences or existing output. No graph
conclusions are automatically passed into those flows.

Examples (replace the date and place with the user's actual meal context):

```sh
python3 -m tabetai food paths --market KR --term 떡국
python3 -m tabetai food paths --market TW --term 芒果 --intent seasonal \
  --area Tainan --date 2099-06-05
python3 -m tabetai food paths --market JP --term ramen --intent alternative \
  --dimension chili_heat --max-level 1
```

When installed as a Muse skill use `bin/tabelog.py` instead of
`python3 -m tabetai`. These examples describe the interface; they do not promise
a reviewed food fact. `--as-of` sets an explicit offset-aware evidence clock
for reproducible evaluation; the default is now. No date or actual weather
is invented. A regional claim needs an exact applicable scope. A market-only
request without a local date may resolve an identity even if its time zone is
unknown; a local-date request with unresolved time zone is withheld.

## Typed read templates

A seed uses exact, non-folded catalog identity resolution with the approved
canonical crosswalk. An ambiguous seed returns a bounded candidate ID list,
not a guessed identity. Unknown, unsupported, insufficient, and catalogue
unavailable are explicit statuses. A mere name or search alias is not evidence
for its ingredient, origin or flavor. No new lexical identity is created.

Only a current, reviewed, redistribution-approved **V3 installed** claim with
an exact source and review receipt can appear in `paths`. Indexed subject and
object lookups already exist in the V3 catalog. Existing scope policy enforces
market, region, local month and year; this deliberately conservative first
shadow version withholds rows with conditional scopes or exceptions instead of
interpreting them outside the established context engine. Unsupported
predicates, endpoint kinds, source conflicts, expired/revoked evidence, and
untrusted preview data fail closed. Authored direction and original IDs
remain visible. A parent description is not inherited by its variants.

| Intent | Exact path | Limitations |
|---|---|---|
| explain | Dish variant → reviewed `variant_of` → parent; dish → reviewed `uses_ingredient` or `uses_technique` → typed ingredient/technique. A second edge describes only the parent entity. | This is not an actual dish recipe, universal ingredient list or dietary inference. |
| seasonal | Explicit ingredient/dish → own scoped `seasonal_window`; optionally exact ingredient ← reviewed `uses_ingredient` ← dish. | A seasonal ingredient is only a possible culinary search lead. Culture/harvest timing does not certify supply or seasonality of a whole dish. |
| alternative | Exact original dish ← reviewed `substitutable_for` ← candidate; candidate → its own separately reviewed sensory profile matching a maximum soft taste level. | If A is substitutable for B, we look for A when B was requested; the inverse proposition is not inferred. Contrast is not substitution. Withhold conflicting, unknown, incomplete or multiple profiles; no hard dietary restriction or auto-replacement. |

V2 has no reviewed claim tables. `paths` is empty and the output declares
insufficient evidence. The existing provisional context tier can appear
**individually** under `provisional_directions` only for the explicit seed
and applicable season/context. It uses the established offline context
guidance engine, including date/occasion/scope/admission checks. It remains
draft/provisional and never enters the typed path or propagates to another
entity. These are source-attributed directions only. An explicit untrusted
local preview can show a name, not claim authority. No refresh or persistent
knowledge-cache writes are accepted by this read.

## Bounded output and invariants

- At most two edges per path, six traversable expansions per node, 32 visited
  nodes, three displayed reviewed paths plus provisional directions in total,
  and 24 indexed graph query batches. Per-predicate SQL batches request one
  overflow sentinel; an incomplete conflict-check cohort is withheld. Source
  hydration is included by the catalog reader, not counted as one SQL query.
  One separate existing guidance call may retrieve the provisional tier.
- Deterministic ordering follows the stable claim-ID order and explicit
  template/edge-type priority. A repeated node in a path is withheld.
  Budget overflow and unknowns are explicit. The compact graph response
  has a 12,000-byte cap (with space reserved for the CLI selection metadata);
  whole paths are omitted rather than truncating a source citation.
  Byte budgets are not host token or latency measurements.
- Every accepted edge includes authored predicate/direction, original
  canonical endpoints, source IDs/publishers/URLs/locators, rights status,
  review receipt digest, freshness and applicable scope. Reviewer names and
  personal data are excluded. No third-party service or new runtime dependency.
- The response is deliberately marked `mode: shadow`, `rank_impact: none`.
  Graph reachability, popularity, menu price, availability, allergy safety,
  religious compliance, actual booking success and customer preference
  satisfaction are different measures. Never use a graph path as confirmation
  of any of these. If an allergy/restriction is present, this path interface
  cannot validate it and must not be used as a substitute for menu checks.

## Acceptance

```sh
PYTHONPATH=src:tests:tools python3 -m unittest tests.test_food_graph_paths \
  tests.test_food_read_boundary tests.test_food_claim_projection \
  tests.test_food_context_guidance -v
```

The tests use a separately compiled V3 ledger of **synthetic** source
observations on real catalog identifiers in a temporary directory; fixture
review receipts never enter authoring or bundled assets. They exercise
indexed positive chains, wrong types/direction/scope/time, preview
untrustworthiness, contradiction, bounded hubs/cycles, and the normal CLI.
The bundled V2 CLI also checks all five provisional claims without any
promotion into reviewed paths. No schema, DB digest, existing ranking or
actual reservation updates are part of this stage.

This is infrastructure acceptance only; it is not measured quality. Before
any automatic use, compare the pinned flat baseline against the graph toggle
on the same host, model, evidence, query cohort, resources and fresh sessions;
register before capturing outcomes. Separate development from independent
holdout. Count unknown, missing, ineligible and timeout attempts; retain
reviewer judgments and adjudication. Measure host tokens/cost/usable latency
as observed or unknown, not derived from local byte counts. Existing
`food-comparator.md` governs the distinct same-host skill/no-skill comparator.

For maintenance, the [structural inventory and candidate queue](food-learning-quality.md)
are distinct from these reviewed-edge reads; the
[local vocabulary-only map](food-graph-preview.md) is a separately governed
representation. The [graph ablation](food-graph-evaluation.md) measures any
future benefit without changing the existing same-host comparison.
