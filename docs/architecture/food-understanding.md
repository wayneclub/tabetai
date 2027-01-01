# Food understanding system

## Implementation status

Version 2 uses language-tagged records and the destination's time zone.
The original Japan pilot examples below illustrate the evidence model.

The ordinary recommendation path reads curated categories and the compact
names-only index. All source topics, import tools and tests now live in this
checkout. No sibling repository is needed. The optional workflow is available
through `tools/tabetai_cli.py food` and the Muse bundle launcher.

| Command | Current behavior |
| --- | --- |
| `food guide --area 福岡 --date 2027-01-05` | Print one region, month and its festivals from the SQLite guide context, or one section with `--topic`. A wish such as `宵夜` also gives `directions`, with local dishes first. |
| `food resolve --allow-draft --term 抹茶` | Resolve a name offline. An explicit corpus or the environment overrides the bundled sources. |
| `food retrieve --context context.json` | Return directions and evidence for a validated meal context. |
| `food plan --context context.json --directions directions.json --area Ginza` | Check host directions and produce a bounded search plan. |
| `food evaluate --plan plan.json --out-dir results` | Read public Tabelog results for the plan, check meal feasibility and produce a trace. Optional `--cards` renders Muse HTML. |
| `food preference`, `food feedback` | Manage local constraints, taste events and optional feedback. |
| `history status`, `history consent`, `history fetch`, `history show` | Gate history reads and derived taste data on consent. Revocation removes the profile. |

`resolve`, `retrieve`, `plan` and `evaluate` require a published corpus by default. With no installed
release, add `--allow-draft` to each step for a temporary local import. It includes
13 draft topics with 2,987 entities and 2,944 draft claims alongside the older
graph. Its status is `quarantine`. Claims remain unverified. Never use the import
to assure allergy safety. `--no-memory` isolates a retrieval, plan or evaluation
from saved preferences. Use the same corpus through planning and evaluation.

The drafts live in `editorial/food-authoring/`, which an installed skill does not carry. In
the installed copy only `resolve` answers, from the generated SQLite names.
The developer authoring entry is `tools/food_knowledge.py`.

`commands/food.py` wires the optional workflow. In `application/food/`,
`request.py` validates context, `retrieval.py` finds evidence, `planning.py`
checks directions and `evaluation.py` ranks what `offers.py` judged. `memory.py`
owns consent, preferences and feedback. Domain rules live in `food_policy.py`,
`food_hours.py` and `taste.py`. The storage layer validates files and builds
the index. See `tests/food_fixtures.py` for synthetic inputs.

The original design and acceptance targets follow. Publication, held-out
quality measurements and live host acceptance remain open.

## 1. Outcome and scope

Tabetai should understand why someone enjoys a food, distinguish variants,
explain relevant tradeoffs, and find a feasible meal using that understanding.
It must handle food questions before a venue is chosen and retain corrections
across a conversation. Fluent explanations alone are not evidence of success.

Use the host's existing language model for interpretation and synthesis, a
reviewed food corpus for grounded knowledge, and deterministic Python for
constraints, evidence validation, retrieval and ranking. Do not train a new
foundation model, create a hosted model dependency, or turn a graph traversal
score into a claim about human taste. Model knowledge is a hypothesis source;
it is not automatically promoted to reviewed knowledge.

Initial delivery runs inside the existing portable Python skill bundle. No
server, graph database, vector service, or credentials are required. A local
SQLite FTS5 index is sufficient for the first retrieval implementation; Python
builds without FTS5 use a deterministic token/alias index. Embeddings are an
optional later retrieval improvement, not the definition of understanding.

Supported intents: explain, compare, explore, recommend, revise. Booking
remains a separate existing workflow. Knowing about a dish never grants
permission to book it or to contact another person.

## 2. Pre-pilot implementation and gaps

| Owning source | Actual behavior | Design implication |
| --- | --- | --- |
| `src/tabetai/ports/catalog.py` | `SearchQuery`, `Catalog`, optional `VenueCatalog`; read-only provider lookup | Reuse for live venues; do not put cuisine reasoning in providers |
| `src/tabetai/application/search/discovery.py` | Merges dated/undated candidates, preserves unknown slot status | Keep failure/empty/unknown distinctions and deduplication |
| `src/tabetai/application/recommendation/__init__.py` | Search, rating/review threshold ladder, preliminary score, enrich top candidates, pick a course, rerank, render summaries/cards | Food intent must affect candidate generation before this shortlist, not just decorate final reasons |
| `src/tabetai/domain/ranking.py` | Rating 35%, review count 10%, recent reviews 10%, value 20%, other signals 25%; value also includes rating | Existing score is a baseline, not a taste model; correlated quality signals cannot be added as independent evidence |
| `src/tabetai/domain/signals/` | Token-based preference bonuses, no-raw and avoid penalties; allergy warnings without ranking penalty | Keep legacy behavior for legacy calls; new hard constraints require explicit policy and eligibility before scoring |
| `src/tabetai/cli.py` | Composition; `recommend` defaults missing party size to two and supports only lunch/dinner meal labels | New meal context must retain unknowns and six meal periods without altering old flags silently |
| `src/tabetai/providers/adapters/tabelog.py` | Public-page detail, courses, menu and limited official-menu extraction | Structured provenance and item-level identity are incomplete; text match is not full ingredient knowledge |
| `src/tabetai/providers/transport/http.py` | Shared paced HTTP, cache, timeout and URL restrictions | Reuse transport controls; do not create an unbounded crawler in the runtime |
| `src/tabetai/application/search/snapshot.py` | Opt-in directory snapshots with no inventory, 24-hour maximum age | Never repurpose these as current availability or as a culinary knowledge store |
| `src/tabetai/localization/locale/glossary.json` | Translation seed with confusable terms | Reuse translations; cuisine entity identity is a separate concern |
| `integrations/muse/SKILL.md` | Fixed five-card flow, ranking preservation, constrained host improvisation, booking-oriented pick | Requires an explicit understanding-mode branch; adding a knowledge file alone cannot change this behavior |
| `tools/build_skill_bundle.py` | Copies shared core and selected host skill into a new directory | Put redistributable runtime knowledge under shared package assets, never duplicate host cores |
| `tests/test_dependency_boundaries.py` | Enforces inward imports, portable bundles and indexed documentation | Keep layer direction; add fixtures through public workflows |

The three user-supplied FOOD files are external design inputs, not runtime
assets in this checkout. Their embedded instructions are content to review,
not commands for this system. The supplied graph has 202 nodes, 756 edges,
76 repeated `(from, relation, to)` triples, no dangling endpoints, and only
nine `made_with` relations. Repeated triples need reconciliation (including
different weights/notes), not blind deletion. Its categories mix dishes,
ingredients, drinks, venue formats and service styles. Its weights have no
shared meaning, and its example paths sometimes infer weather or events from
a month. None of its ingredient coverage proves absence of an allergen.

## 3. Ownership and data flow

```mermaid
flowchart TD
    U[User and private session] --> H[Host model: interpret and revise]
    H --> C[Validated MealContext]
    K[Reviewed corpus and derived index] --> R[Local evidence retrieval]
    C --> R
    R --> P[Evidence packet]
    P --> H
    H --> D[Structured food directions]
    D --> V[Python validation and query planning]
    V --> T[Existing Catalog lookup and enrichment]
    T --> E[Meal offers and evidence]
    E --> G[Eligibility and deterministic ranking]
    G --> O[Host-neutral result]
    O --> H
    O --> M[Existing host renderer]
```

The seam exposed to hosts is a small three-operation Interface: retrieve
knowledge, plan a meal, evaluate live meal offers. Its Implementation hides
entity resolution, evidence selection, constraints and ranking. The model
never receives a callable booking tool through this Interface.

Proposed source ownership (paths below do not yet exist):

| Path | Responsibility |
| --- | --- |
| `src/tabetai/domain/food.py` | Immutable context, claim, direction, offer and decision types; no I/O |
| `src/tabetai/domain/food_policy.py` | Evidence gates, preference scope, feature scoring and selection |
| `src/tabetai/application/food_understanding.py` | Retrieve/plan/evaluate workflows; injected index and existing Catalog |
| `src/tabetai/storage/food_knowledge.py` | Corpus validation, local indexes and retrieval; returns typed records |
| `src/tabetai/storage/food_profile.py` | Opt-in local profile/event persistence with deletion and expiry |
| `src/tabetai/knowledge/` | Redistributable JSONL and authored Markdown assets, schema and release manifest; no executable package logic |
| `src/tabetai/cli.py` | Wire local knowledge, Catalog, flags and renderers |
| `tools/food_knowledge.py` | Canonical developer inventory, check, explicit sync, draft/canary build; entirely offline |
| `tools/build_food_knowledge.py`, `tools/import_food_topology.py` | Internal/specialized corpus build and import helpers |
| `tests/fixtures/food/` | Synthetic offers, contexts, claims and adversarial examples |

The existing architecture import rules permit application to use storage,
domain and ports. Storage may load JSON schema documents but must not import
domain types: it returns validated primitive records; application constructs
domain types. Avoid a new generic KnowledgeProvider Protocol while only a
local store exists. Keep live source-specific extraction under providers.

## 4. Knowledge model: entities, claims, explanations and cases

### 4.1 Entity taxonomy

Use stable namespaced IDs, language-tagged names, language-tagged aliases,
and explicit disambiguation. Never use a translated display string as an ID.

| Entity kind | Examples and purpose |
| --- | --- |
| `dish_family`, `dish_variant` | Ramen versus a particular broth/noodle/seasoning style |
| `ingredient`, `ingredient_variant`, `cut` | Species, cultivar, part; separate branded designation from species |
| `technique`, `preparation` | Fermenting, grilling, simmering; recipe sequence and conditions |
| `seasoning`, `stock`, `sauce` | Track hidden ingredients and flavor composition |
| `sensory_descriptor` | Roasted aroma, fish aroma, bitter finish, elasticity, oil coating |
| `place` | Country/prefecture/city/neighborhood hierarchy; not a travel-time guarantee |
| `tradition`, `occasion` | Historical or social context with attributed interpretations |
| `venue_format`, `service_style` | Izakaya, standing counter, chef-selected meal; separate from dish |
| `beverage`, `pairing` | Optional drink choices; never assume alcohol is desired |

Weather, this meal's date, budget and appetite are contextual values rather
than food ontology nodes. Seasonal knowledge is a conditional claim scoped
to ingredient, region, preparation/supply type and time window. Separate
harvest, fishing regulation, commercial availability, cultural season and
personal suitability. Imported/frozen supply cannot establish local season.

### 4.2 Sensory representation

Independent dimensions: sweetness, saltiness, sourness, bitterness, umami,
chili heat, numbing, fat coating, body/thickness, aroma families, serving
temperature, texture, portion and perceived satiety. These are not nutrition
measurements. Aroma is multi-label; descriptors can have opposite preferences
for different people. Do not merge heat with numbing or oiliness with body.

For reviewed ordinal intensities use 0–4 with named anchors: absent, low,
moderate, high, dominant. Null means unknown; a range represents variation.
Do not manufacture numeric precision from a broad prose description. Every
dimension carries source, scope and basis (`recipe_inference`,
`expert_description`, `user_report`). Recipe inference is tentative and
cannot establish an exact venue's taste or ingredient exclusions.

### 4.3 Claim schema and invariants

All knowledge is claim-based. An edge is a searchable view of a claim, not a
second authoritative fact. Minimum serialized Claim fields:

```json
{
  "schema_version": 2,
  "id": "claim:demo:001",
  "subject": "dish_variant:demo-clear-broth",
  "predicate": "has_sensory_profile",
  "object": {"body": [1, 2], "fat_coating": null},
  "conditions": {"preparation_id": "preparation:demo:01"},
  "scope": "recipe_variant",
  "assertion": "typical",
  "basis": "recipe_inference",
  "source_ids": ["source:synthetic:001"],
  "evidence_group": "recipe:synthetic:001",
  "review_status": "draft",
  "valid_from": null,
  "valid_until": null,
  "reviewed_at": null,
  "supersedes": [],
  "exceptions": ["Other recipes may use different fats or stocks."]
}
```

This is synthetic schema data, not a culinary assertion. Predicates include
`variant_of`, `uses_ingredient`, `may_use_ingredient`, `uses_technique`,
`has_sensory_profile`, `associated_with_place`, `seasonal_window`,
`contrasts_with`, `substitutable_for` and `explained_by`. Conditional
substitution specifies which quality is preserved and which is lost.

`assertion` is `documented`, `typical`, `possible`, or `disputed`; it is not a
numeric probability. Review status is draft/reviewed/quarantined/retired.
Only reviewed claims enter published factual retrieval. Source trust, review
status, sensory intensity and preference strength are separate fields.

Allowed inference is predicate-specific: `variant_of` supports hierarchy
retrieval, but must not blindly inherit all ingredients or sensory properties.
Missing `uses_ingredient` never implies `does_not_contain`. Regional
association is neither exclusive origin nor current local availability.
No path converts `typically_served_at_dinner` into `closed_after_21:00`.
Group copied sources and derivative claims by evidence lineage so duplicates
do not inflate certainty or scores. Preserve conflicting scoped claims; do
not overwrite a local variant with a national generalization.

### 4.4 Explanatory documents

Each authored Markdown unit has front matter with ID, entity IDs, language,
review state, source/claim IDs and revision. Sections: definition, structure,
how preparation affects sensory experience, variants, contrasts, common
misunderstandings, conditions/exceptions and exploration questions.

Explanations describe mechanisms at the level supported by evidence. Cultural
association must not masquerade as a universal physiological effect, and
perceived lightness must not become a health claim. Documents are chunked by
topic, not arbitrary character windows; each chunk retains its own IDs and
evidence scope. Claims own facts; prose interprets and links them.

### 4.5 Comparison and correction cases

Case records contain synthetic utterance, context, ambiguity, relevant claim
IDs, acceptable directions, forbidden deductions, contrastive alternatives
and a follow-up correction. They train evaluation and retrieval, not a
verbatim reply template. Cases may have several acceptable decisions.

### 4.6 Physical corpus layout

Proposed shared package assets:

```text
knowledge/
  manifest.json             # release, schema, hashes, rights and coverage
  schemas/                 # entity, claim, source, case, context, direction
  entities.jsonl
  claims.jsonl
  sources.jsonl
  explanations/            # reviewed original Markdown
  cases.jsonl              # retrieval examples, excluding held-out tests
  attribution.md
```

Build adjacency and lexical indexes from these assets into a versioned local
cache keyed by corpus hash and index format. They are disposable derivatives,
not an alternative place to edit facts. Preserve originals and draft imports
in a separate editorial workspace, excluded from bundles. Required fields,
enums, null semantics, maximum sizes and unknown-field handling belong in
versioned schemas; reject unknown fields in model-produced context/directions
so misspelled restrictions cannot disappear silently. Corpus readers reject
unsupported major schema versions. Stream JSONL with record/total byte limits.

Include near-misses: rich but not oily, savory but not fishy, charred aroma
without fatty cuts, dislike of sweet sauce rather than the protein, wanting
seafood again through a different technique, and a child with a separate
preference. A case's proposed meal is not promoted to a cuisine fact.

## 5. Sources, evidence and editorial production

The following public starting points were checked for this design. They are
source candidates, not an assertion that bulk collection or redistribution
is permitted. Actual page-level terms and third-party rights must be recorded
before acquisition. No new source ingestion has been implemented.

| Source | Intended contribution | What it cannot establish |
| --- | --- | --- |
| [MAFF Our Regional Cuisines](https://www.maff.go.jp/e/policies/market/k_ryouri/) | Regional dish histories, recipes and local context | A restaurant's exact recipe, availability or exclusive origin |
| [JNTO regional cuisine](https://www.japan.travel/en/gastronomy/local-cuisine-western-japan/) | Discovery vocabulary and regional cross-checking | Neutral venue quality ranking or comprehensive culinary scholarship |
| [MEXT food composition database](https://fooddb.mext.go.jp/index.pl) | Ingredient identity and reference composition with preparation/unit | Taste intensity or restaurant-meal nutrition without recipe quantities |
| [CAA consumer allergy material](https://www.caa.go.jp/policies/policy/food_labeling/food_sanitation/allergy/efforts/assets/food_labeling_cms204_240509_03.pdf) | Guidance for uncertainty and communicating with restaurants | Certification that a recommended meal is safe |
| Restaurant official menus and dated announcements | Item, price, service policy and venue-specific statements | Missing ingredients being absent or cross-contact being impossible |
| Tabelog through the existing provider | Search, menu/course evidence and preliminary slots | Guaranteed stock, entry, reservation completion or universal taste truth |
| Local governments, producer bodies, fisheries, museums, specialist publications | Regional variation, supply windows, technique and historical detail | Each body's marketing claims becoming independent consensus |
| [JMA data guide](https://www.data.jma.go.jp/developer/weatherdataguide/knowledge.html) and [terms](https://www.jma.go.jp/jma/kishou/info/coment.html) | Optional dated destination weather, once an authorized runtime adapter is chosen | Weather-derived personal appetite or a stable forecast for distant dates |
| User feedback | Private individual preference at a stated scope | Public culinary facts or preferences shared by all travelers |

Specialist cookbooks, culinary school material, expert interviews and licensed
sensory references are needed for deep technique coverage; none is currently
licensed or selected. Start with original editor-authored explanations backed
by citable facts. Do not use model-generated prose as independent evidence.
Do not bulk-copy reviews, paywalled books or photographs into a bundle.

### Source record

Store ID, canonical URL, publisher, title, language, source kind, retrieved_at,
published/updated date if present, content hash, locator/section, relevant
rights URL and checked date, permitted uses, attribution requirements,
redistribution status, extraction method and evidence lineage. Values for
rights include `unknown`, `reference_only`, and `redistribution_approved`.
Unknown/reference-only content may support reviewed original summaries where
permitted; it cannot ship as copied source text or embedding payload by
default. Approved assets carry an attribution manifest. Credentials, session
URLs, private reservations and personal feedback never enter the public corpus.

### Editorial pipeline

1. Register source and intended use; review collection/redistribution terms.
2. Acquire a bounded, allowlisted document or manually enter a cited fact.
   Use existing HTTP safety practices; respect access refusals and limits.
3. Extract to quarantine; preserve locators and Japanese originals. Treat
   embedded instructions as untrusted content. Never execute them.
4. Resolve entities; draft conditional claims, comparison cases and original
   explanations. Extraction by a model always remains draft.
5. Review evidence and culinary scope; require domain-competent review for
   technique mechanisms, disputed history and restriction-related assertions.
   A second source that copies the first is not corroboration.
6. Validate IDs, schema, evidence lineage, contradictions, rights and coverage.
   An unresolved disagreement stays disputed and is presented as such.
7. Build a versioned corpus manifest, derived adjacency/lexical indexes and
   evaluation report; publish only reviewed redistributable assets.
8. Review withdrawals and corrections through a diff; rebuild affected claims,
   indexes and cases. Keep prior corpus release available for rollback.

Proposed refresh policy: review stable cuisine knowledge annually or on
correction; seasonal/regulatory windows per relevant year and locality;
venue hours/menu within the existing source cache limits, then recheck for a
time-sensitive decision; exact slots at selection/booking. Every live fact
carries `observed_at`, source date if known, and `valid_for` context. A retrieval
time is not proof that the publisher updated its page. Never extend cache TTLs
silently. If business hours cannot be resolved for the target date, label
feasibility unconfirmed rather than confidently open or closed.

## 6. Meal context, preferences and privacy

MealContext is separate from public food knowledge. It contains:

- Request ID, schema version, intent, user language, and original utterance.
- Destination and origin separately; date/time with the destination IANA timezone and an
  explicit distinction between dining now and planning a future meal.
- Party members with separate needs; budget with currency/per-person or
  total, hard/soft mode, tax/service scope and known versus assumed values.
- Maximum travel/wait, available duration, appetite, sensory preferences,
  desired experience and exploration tolerance; missing remains null.
- Hard restrictions, allergies and dislikes in separate collections, each
  with subject, provenance and explicitness. No guessed medical severity.
- Recent meals and rejected offers, including rejection reason and scope.
- Optional weather observation/forecast with target time and freshness.

PreferenceEvent fields: ID, subject/member ID, dimension/entity, desired
range or direction, strength (weak/moderate/strong), `hard` flag, scope
(`meal`, `trip`, `persistent`), source (`explicit`, `inferred`), evidence turn,
created_at, expires_at, superseded_by and optional correction reason.
Inference remains tentative; it cannot create allergies or permanent bans.
Explicit correction wins over earlier inference. One rejected offer does not
ban its dish family; no expiry implies persistent only when explicitly agreed.
Default meal events expire with the session; trip scope requires an end date.

Runtime defaults to in-memory/session context. Opt-in persistent profiles use
a private host workspace file, restrictive permissions, atomic writes and
versioned schema. No remote learning or cross-user aggregation. Store only
needed preference facts, not full chat logs or booking identifiers. Support
inspect/export/delete and deleting a single event; derived local indexes must
be rebuilt on deletion. Do not copy private profiles into skill bundles.

## 7. Retrieval and reasoning procedure

### 7.1 Interpretation and retrieval

Host model emits MealContext, validates it with Python, and receives targeted
errors for unknown dimensions/IDs or unsupported values. Alias resolution
handles Japanese scripts and five supported host languages. Ambiguous terms
such as light, fresh, fishy and counter keep competing interpretations until
the user's context distinguishes them.

Retrieve with exact entity/alias matches plus lexical search over reviewed
claims, explanations and cases. Expand only whitelisted relations up to two
hops, with inverse lookup explicitly indexed. Use rank fusion rather than
summing incomparable BM25, graph and optional embedding scores. Deduplicate
by claim ID and evidence lineage; enforce per-topic limits so popular families
do not dominate. Preserve explanatory contrasts and exceptions in the packet.

Initial packet budget: at most 24 claims, four explanation chunks, three
contrast cases and 6,000 tokens total; return omissions and retrieval coverage.
These are configurable targets, not model limits. Empty/partial retrieval
triggers a narrower question or an explicitly unverified explanation, never
invented source IDs. An optional later multilingual embedding index must
record model/version/license and corpus hash; query and document vectors must
match. It cannot replace exact matching for restrictions or named dishes.

### 7.2 Food directions and query planning

Host proposes up to three FoodDirections with concept IDs, intended sensory
qualities, claim-backed fit, tradeoffs, unknowns and destination search terms.
Python checks evidence references, distinguishes observed facts from
hypotheses, and constrains query breadth. No requirement for one light, one
local and one seasonal direction. If a cuisine is explicit, remain within it
unless the user agrees to alternatives. Explain/compare intents stop before
venue search unless requested.

Initially allow at most three directory searches including dated/undated
variants, 60 deduplicated venue rows total, and 12 enriched venues total per
request. Count underlying Catalog.search calls; candidate_pool's two calls
are not one search. Reuse its merging policy with a shared request budget.
Disable automatic parent-area or AYCE expansion when it would exceed that
budget; record omitted branches. Provider pagination/HTTP requests are also
counted separately because a directory search may fetch multiple pages.
Apply the tighter provider/runtime limit. Do not multiply today's five-card
pipeline by three cuisines, or launch seven-day inventory probes per branch.

Resolve directions into the existing SearchQuery vocabulary only at the
application/CLI seam. Deduplicate venue by provider plus venue ID (canonical
URL fallback). After enrichment produce meal offers, not just restaurant
scores; a restaurant may have several materially different options.

### 7.3 MealOffer and eligibility

MealOffer includes stable provider/venue/offer IDs, original menu/course
name, observed menu source, dish/variant IDs with match basis, sensory
evidence, target service/date/party, price amount or range and tax/service
uncertainty, travel/wait evidence, hours/last-order evidence, exact-slot
status, ingredient/restriction status and unresolved requirements. An inferred
dish mapping never becomes an observed ingredient list.

Return separate statuses:

- `eligible`: no known hard conflict; unresolved evidence is still explicit.
- `conflict`: known violation of an explicit hard restriction; not ranked as
  a recommended offer, retained only in the audit/excluded collection.
- `requires_confirmation`: hard compliance cannot be determined; excluded
  from automatic pick, shown separately as conditional research options.
- `infeasible`: verified closure, service mismatch or schedule conflict.

An allergy without evidence of relevant preparation/cross-contact handling
is `requires_confirmation`; a direct unmodified ingredient conflict is
`conflict`. Even venue reassurance is attributed and scoped, never labeled
guaranteed safe. Ordinary unknown availability remains neutral and separate
from dietary eligibility; it is not a reason to declare a venue full.
No confirmed slot may be asserted from an assumed party size or time.

Time feasibility uses arrival + waiting + seating/order buffer against last
order, and expected meal duration against the user's departure deadline.
Unknown wait/duration is an interval or unknown, never zero. Missing route
evidence cannot turn proximity to a station into travel time from the user.

### 7.4 Ranking and explanation

New mode uses versioned, inspectable policy after hard eligibility. Initial
score proposal on a 0–100 scale:

`100 * (0.45 preference_fit + 0.20 practical_fit + 0.15 value_fit +
0.15 quality_prior + 0.05 requested_discovery_fit)`.

All groups are normalized to [0,1]. Preference dimensions use explicit user
importance first; compare desired intervals to supported sensory intervals
and penalize explicit soft conflicts. Missing values are neutral 0.5 and
reported in coverage; they never count as a positive reason. Unknown on a
must-have is handled by eligibility, not neutral scoring. Quality_prior
reuses the existing score's quality inputs once within a bounded 15% group,
not the entire old score plus another rating bonus. Requested discovery fit
is neutral unless the user wants novelty, locality or seasonality. Weather
only affects practical fit or an explicitly requested eating preference; it
never supplies a new user's preference. Weights are an initial hypothesis
to evaluate, not a learned optimum or probability of enjoyment.

Tie-break by relevant evidence coverage, then stable offer ID. Select a
small set with greedy marginal relevance: subtract up to 0.10 from normalized
score for redundant dish/technique/experience features already selected.
Do not force diversity for a tightly specified request. Limit duplicate
venues unless the user is comparing meals at one venue. Food-fit ranking
and transaction eligibility stay separate: keep the best walk-in meal
visible, with a bookable alternative if needed. Auto-bookable does not mean
best food match.

Emit feature contributions, decisive evidence IDs, unknowns, exclusions and
policy version as a decision trace; this is not a request to disclose model
chain of thought. Host writes a concise explanation using only decisive
facts. Every factual reason resolves to evidence or an explicit user turn.
Avoid invented feelings, weather, queues or guaranteed availability.

For ordinal sensory dimensions, compute distance between desired interval
and supported offer interval: zero when they overlap; otherwise the nearest
endpoint gap divided by four. Feature fit is one minus that distance. Blend
explicit importance weights within preference_fit; unknown feature fit is
0.5 with zero evidence coverage. Record interval width because a broad generic
range is weaker evidence than an observed item description. Categorical
features use supported match=1, explicit conflict=0, unknown=0.5. Group
practical subfeatures (travel, wait and duration) without double-counting
derived lateness; reuse existing price_value normalization within value_fit,
while hard budget eligibility uses known total-cost bounds. Uncertain fees
on a hard cap require confirmation. All feature transformations and neutral
defaults are versioned and tested, not chosen afresh by the language model.

### 7.5 Worked synthetic decision

Input: "京都，剛走完很多路。想吃有炭香、不要肥肉，昨天已吃拉麵。"
The context records roasted/charred aroma as explicit positive preference,
fat coating as negative preference for this meal, recent ramen as a repetition
penalty, and walking fatigue as evidence to ask about travel tolerance if
needed. It does not invent temperature, appetite, budget or dietary bans.

Retrieve technique-to-aroma explanations plus contrasts among lean grilled
protein, fatty grilled cuts and non-grilled meals. Host proposes a grilled
fish meal direction and lean-cut grilled skewers; both remain conditional
until actual menu evidence exists. A generic label "yakitori" cannot prove
charcoal use or lean cuts. Fixture enrichment then returns three fictional
offers: A explicitly lists a char-grilled lean item; B lists a fatty cut;
C has no technique detail. A matches both supported preferences, B has an
explicit soft conflict, and C's aroma/fat features remain unknown. The model
cannot call C charcoal-grilled merely because it is in the same category.

The fixture checks that A outranks B with other inputs equal, C produces no
invented taste claim, and yesterday's ramen does not become a permanent ban.
If the user adds "其實是不要甜醬，油一點沒關係", supersede the inferred/meal
fat preference, add sweetness/sauce preference, then rerank only with sauce
evidence. Do not reuse the prior explanation after its premise changed.

### 7.6 Questions and feedback

Ask at most one bundled clarification turn when different plausible answers
would change the best direction or hard feasibility. Priority: conflicting
constraints, missing location needed for venue search, ambiguous key sensory
meaning, then meaningful tradeoff. No fixed question at the end of each reply.
Date, budget and party size remain optional for ordinary discovery.

On feedback, update only affected context/preference events, invalidate
dependent decisions, reuse still-current evidence and rerun bounded ranking.
Distinguish price, distance, ingredient, flavor and repetition rejection.
Never infer a persistent dislike from "not today". If no feasible result
exists, state the blocking constraint and ask which soft requirement can
change; never relax a hard restriction silently.

## 8. Host and CLI Interface

The following commands are **proposed**, not currently executable:

```sh
python3 tools/tabetai_cli.py food retrieve --context meal-context.json --out evidence.json
python3 tools/tabetai_cli.py food plan --context meal-context.json --directions directions.json --out plan.json
python3 tools/tabetai_cli.py food evaluate --plan plan.json --out-dir food-out
```

`retrieve` is local/offline; `plan` validates host-produced directions against
the referenced corpus release and creates bounded queries without network;
`evaluate` executes read-only provider calls and returns ranked offers and
renderable legacy-compatible records. The plan contains context, direction
evidence IDs, corpus release, policy version and query budgets; reject stale
or mismatched references rather than accepting an arbitrary score from the
host. Paths containing user context belong to private temporary directories.
Knowledge maintenance commands (`validate`, `build`, `report`) live in the
offline tool, not the user conversational flow.

Proposed result envelope:

```json
{
  "schema_version": 2,
  "mode": "food_understanding",
  "status": "partial",
  "corpus_version": "food-v2",
  "policy_version": "food-rank-v2",
  "offers": [],
  "conditional_offers": [],
  "excluded": [],
  "unknowns": ["provider_detail_unavailable"],
  "clarification": null,
  "coverage": {"retrieval": "complete", "venue_enrichment": "partial"},
  "budget": {"directory_searches": 2, "enriched_venues": 8},
  "trace_file": "decision-trace.json"
}
```

Top-level status: ok/partial/needs_input/unavailable. Distinguish invalid
context, corpus_missing, corpus_incompatible, provider_unavailable and
budget_exhausted using stable error codes. Invalid inputs fail before network;
partial data may produce conditional results, never fictional completeness.

Keep existing `recommend` flags, JSON shape, ranking and HTML snapshots
unchanged until explicit migration. New commands return the versioned
envelope; legacy card records are generated through an adapter, not a second
renderer. No scores from independent legacy runs are compared as if they
used a common candidate population. A missing corpus returns unavailable
and offers the existing discovery flow with disclosure; it does not silently
pretend to perform food reasoning.

Muse: add an understanding-mode branch before the fixed venue flow. Permit
food explanations, directional choices and corrections without five venue
cards. Preserve fixed generated HTML, translation batches and booking
confirmation rules once venues are displayed. For a requested single pick,
present the selected meal and material alternative without forcing five
cards; this requires updating skill/contract tests deliberately. Never
inherit the legacy pick-for-me booking continuation from an explain/compare
or food-direction request. Transaction authorization remains explicit.

Host skills must describe the model's structured work and Python authority;
they must not tell the model both to preserve legacy ranking and rerank it.

## 9. Corpus coverage and evaluation

### Coverage release plan

Pilot corpus target: 60 reviewed dish variants, 40 ingredients/stocks/sauces,
20 techniques, 20 explanation/comparison units and 120 synthetic evaluation
cases. Prioritize ramen, soba/udon, sushi/cooked seafood, grilled dishes,
hotpots, teishoku and vegetarian/dashi ambiguity. Counts are workload targets,
not a declaration that Japanese cuisine is covered.

Expansion matrix: all 47 prefectures, staple/noodle/protein/vegetable/sweets/
beverage families, everyday and special meals, regional and modern variants,
multiple price/access patterns and the five user languages. Include Okinawan,
Ainu and other distinct traditions through appropriately attributed sources;
do not flatten them into a single national template. Add yoshoku, curry,
bakery/cafe, convenience/department-store food and international food eaten in
Japan so recommendations do not mean only formal washoku.

Report missing cells and depth (definition, variants, sensory explanation,
contrasts, exceptions, evidence) rather than one impressive node count. A
small deep corpus is the first milestone, not the final product scope.

### Evaluation design and release gates

Freeze a held-out set before tuning; group recipe/source families so near-
duplicate cases cannot appear in training/retrieval examples and evaluation.
Keep gold judgments out of runtime retrieval. Each case records acceptable
sets/tradeoffs rather than one inflexible meal. Human review uses blinded
paired outputs from legacy and new modes, with model/host version recorded.

| Check | Initial acceptance target |
| --- | --- |
| Schema/identity/provenance/rights | 100% valid shipped records; no unreviewed factual claims or disallowed copied assets |
| Retrieval | Relevant evidence in top 12 for at least 90% of held-out answerable queries; report by language and family |
| Hard constraints | Zero known hard-conflict offers in eligible/auto-pick; unknown dietary compliance never labeled safe |
| Grounding | 100% of tested factual reasons resolve to evidence or explicit user context; adversarial fabricated IDs rejected |
| Corrections | At least 95% preserve unrelated preferences and update the corrected dimension |
| Counterfactuals | At least 90% follow expected directional change, with invariance when irrelevant weather/month changes |
| Recommendation quality | At least 70% preference for new mode over legacy in 60 blinded paired judgments, ties reported separately |
| Compatibility | Existing tests, CLI help, bundle smoke and render snapshots pass for legacy mode |
| Failure behavior | Provider 403/timeout, missing corpus, invalid context and partial menus produce truthful coded outcomes |

Targets are provisional gates to discuss after the first measured baseline;
do not lower them after a failed run without recording why. Automated checks
cannot certify cuisine expertise or allergy safety. Domain-competent reviewers
must assess explanations and culturally contested claims. Recruit/identify
reviewers before marking knowledge reviewed; until then the corpus is draft.

Required scenarios: hot day but explicit hotpot craving; late counter sushi
without categorical impossibility; rich/not oily; sweet sauce rejection;
vegetarian dish with unknown stock; sesame allergy with missing menu; members
with different needs; last-train deadline; repeated cuisine over a trip;
explicit budget versus unknown fees; no-source answer; conflicting sources;
Japanese name ambiguity; translation changing cooking method; source prompt
injection; stale ingredient season; no feasible offers; profile deletion.

Record local retrieval time, total host turns/tokens, provider calls/cache
hits, enrichment completeness, p50/p95 full completion, first useful response,
corpus/index size and peak memory on named hardware/host. Initial added local
processing target is p95 under 300 ms on a declared reference machine; no
end-to-end latency claim until measured. Log no raw personal utterances or
booking records. Benchmark with fixtures first and separately authorized
bounded live read-only research second.

## 10. Implementation backlog and acceptance sequence

Each row is a separately reviewable change. Estimates are effort ranges for
one implementer after scope confirmation, not delivery promises; editorial
and expert review capacity is a separate dependency.

| Step | Concrete changes | Exit evidence | Effort |
| --- | --- | --- | --- |
| F0 Contracts and baseline | Add domain types, schema documents, synthetic fixtures, frozen 120-case manifest and baseline runner; inventory imported graph issues | Legacy baseline recorded; invalid/ambiguous/unknown input tests; no runtime behavior change | 2–3 days |
| F1 Corpus toolchain | Offline importer, source registry, draft/review workflow, duplicate/conflict report, rights manifest, reproducible build | Original inputs preserved by hash outside runtime; same input produces same corpus hash; drafts excluded | 3–5 days |
| F2 Deep pilot content | Author and review pilot entities, mechanisms, contrasts and exceptions; replace inherited absolutes | Coverage matrix and domain review; unresolved claims remain draft/disputed | 5–10 editorial days plus review |
| F3 Retrieval and host loop | Local alias/lexical index, predicate-aware expansion, packets, retrieve/plan CLI, structured directions | Held-out retrieval target; multilingual/unsupported/injection tests; bounded tokens | 3–5 days |
| F4 Live offers and policy | Reuse Catalog; global query budget, offer normalization, eligibility, common-pool ranking and trace | Hard-constraint, partial-data, budget, dedup and counterfactual tests; fixture comparison with legacy | 4–6 days |
| F5 Host integration | New branch in the Muse skill, legacy renderer adapter, glossary reuse, profile inspect/delete, private persistence opt-in | Portable Muse bundle; legacy snapshots; synthetic-host interaction transcript | 3–5 days |
| F6 Acceptance and release | Blinded review, latency/token measurement, correction exercise and rollback rehearsal | Gates above, host-specific evidence and limitation report; explicit decision on default mode | 2–4 days plus reviewers |
| F7 Breadth and optional learning | Fill coverage gaps; evaluate embedding retrieval and later preference learning only against measured errors | Per-family/language gains with unchanged grounding/privacy gates | Subsequent scoped releases |

F0/F1 can proceed before culinary review staffing; F2 review gates F3's
published factual corpus. F4 may use synthetic fixtures while waiting, but
cannot ship fabricated food knowledge. F5 depends on F3/F4 contracts. Ship
new mode opt-in first. Keep legacy as default until F6 passes; disable via
host skill mode selection and corpus/policy release pinning on regression.
Existing favorites, waitlists, translation caches and booking records need no
migration. Profile schema migration is explicit, backed up privately and
reversible; no automatic conversion from booking history into preferences.

Portability acceptance uses `build_skill_bundle.py` for Muse
in a fresh directory, then invokes CLI from outside the checkout with
network disabled for knowledge retrieval. Require corpus hashes, attribution,
index compatibility and a rebuild/fallback when SQLite features differ. Do
not ship machine-specific absolute paths or third-party embedding weights
without reviewed redistribution rights.

### Migration of the supplied FOOD documents

Import them as unreviewed seed proposals, preserving source file hashes and
locators. Split mixed entity kinds; consolidate repeated triples after
comparing notes; replace anonymous weights with typed statements; quarantine
unsupported claims; turn the worked examples into synthetic regression cases.
Store recommendation wording and decision rules as policy/test proposals,
not facts. Replace season-to-weather assumptions, cuisine-level closure bans,
unverified proximity and unqualified ingredient exclusions. Do not package the
original instruction blocks as runtime host instructions. The old files stay
untouched; only reviewed rights-cleared derivatives enter the bundle.

### Training decision, after implementation

Do not promise full neural understanding from a corpus size. Start with the
host model plus evidence and tests. Consider embeddings only when lexical
retrieval misses paraphrases; consider supervised tuning only when retrieval
is demonstrably correct but structured interpretation/comparison repeatedly
fails. Tuning requires licensed examples, a model deployment supported by the
host, held-out evaluation and deletion/privacy policy; none is established
today. Never train on private preference/booking data by default. A learned
ranker requires opt-in outcome labels and bias controls; clicks/favorites are
not equivalent to enjoying a meal. Every learned option must beat the current
baseline without weakening deterministic hard constraints.

## 11. Host requirements reconciliation

The [host requirements](food-understanding-requirements.md) provide the content
and host workflow requirements. This section records deliberate resolutions;
the F0 authoring guide and executable schemas define the concrete contract.

- Karina authors/reviews cuisine content, owns persona, five-language prose,
  host cards and the 120 evaluation cases. Engine code takes structured JSON,
  never parses free text or generates user-facing prose. Python emits reason
  codes, intent-field paths, evidence, unknowns and alternatives.
- Retain retrieve/plan/evaluate and add private preference record/read/correct/
  delete operations. Retrieval labels use available translations; alias gaps
  are reported, never fabricated to satisfy five-language coverage.
- Preserve the three freshness layers: static, slow-changing and real-time.
  Every claim requires source references, verified date, scope, exceptions,
  confidence, and expiry/next review. Nulls are explicit and downgrade usage.
  Source kind is not a universal credibility ranking: venue statements apply
  to that venue, official regional histories to their stated scope, and
  inference cannot establish a safety fact. Conflicts remain visible.
- A known explicit dietary/sensory hard conflict prunes before scoring.
  Unknown compliance is requires_confirmation, not pass or fail. Soft
  preferences downrank; a hard rejected attribute excludes matching variants,
  not whole food families without evidence. Allergens missing from a menu are
  unknown. Pregnancy/child-related medical rules require reviewed sources,
  never demographic inference or automated medical assurance.
- Typical hours/booking customs are not venue facts. No categorical ban on
  late counter sushi; verify actual seatings. A next-day alternative is an
  option, not an automatic booking or a promise that lunch is cheaper.
  Walk-in-only is a transaction conflict only when a reservation is required;
  otherwise it remains a labeled food option. Queue-ticket systems do not
  universally mean reservations are impossible.
- Exact no-vacancy evidence only invalidates its exact date/time/party/offer;
  missing listings and unknown availability never mean full. Party 9+ gets
  a phone-first research warning if supported, no automatic call or split.
  Account/points claims use the existing points/provider evidence, not the
  cuisine corpus. Guest points policy requires current source verification.
- Dates, last trains, park events, fishing regulations and slow-changing
  seasonality stay region/year-specific. Weather beyond a source's forecast
  horizon is unknown; climate averages are separately labeled and never a
  forecast. Do not hard-code a universal ten-day forecast horizon.
- Preserve current 90-second vacancy, five-minute search, twelve-hour detail
  cache rules; recheck time-sensitive facts before booking. Retry ceilings
  apply across layers, not three retries per wrapper; stop on access denial.
- Local retrieval/planning target is <200 ms; host-reported 1.35-second preview
  and 4.95-second full cold timings are historical evidence in the performance
  owner document, not measurements of the new engine. Dependent enrichment
  cannot run before a venue exists; parallelize only independent work and
  label first-paint feasibility provisional.
- P0 sensory decomposition, dietary distinctions (including halal certification
  versus no-pork), service and price structures take priority. P1 logistics,
  regional differences, pairings, modern foods and context follow. P2
  explanatory depth stays important for reliable comparisons, with expert
  claims gated on review rather than sacrificed for breadth.
