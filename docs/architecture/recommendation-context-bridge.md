# Reviewed context in ordinary recommendations

The normal recommend path remains the owner of discovery, shortlist,
availability, selected offers, ranking, cards and delivery. Reviewed meal
context is a request-scoped evidence adapter, not a second recommender.

## Invocation

The normal CLI now constructs a validated v2 meal context from the already
known destination, explicit party and meal period, and validated venue-local
visit instant. A default party or missing date is not a fact. No additional
provider or weather calls occur. Reviewed context runs in apply mode by
default. It contributes only under the existing trusted release and
case-specific evidence gates; fallback status means the ordinary score was
retained. --context-mode shadow records evidence without changing
scores; --context-mode off returns the exact ordinary scoring policy.

recommend --meal-context context.json optionally supplies the same
validated v2 context, including proven weather or an explicit occasion,
without changing the directory query. Repeatable --occasion-id takes exact
typed identifiers from explicit user intent; it neither establishes a dated
event occurrence nor invents one from a generic holiday flag. No alternate database, raw claim file
or host-generated source attestation can confer trust.

Date/time, party size, market and time zone must match the ordinary command;
the adapter never fills missing query fields. A destination scope comes from
the existing exact locality resolver, e.g. `place:au:nsw:sydney`. Weather
requires the original observation/forecast provenance, matching target time,
and explicit `--context-weather-area` for the same city. Optional
`--context-precipitation-mm` is an amount, never a rain probability.

Restrictions, hard preferences and constraints that cannot be represented in
the ordinary query are refused rather than silently treated as hints. Ordinary
explicit food, dietary and preference arguments retain precedence. User
context itself does not enter provider calls, analytics or host prompts.
Only a validated, selected public food search label becomes an ordinary query.

## One application pipeline

`recommend()` receives one optional `ContextRanking` per run. Pinned claim
retrieval and pure meal-context inference happen before constructing providers.
Exact source category or same-branch selected offer and actual menu labels resolve through the
existing lexical repository. Exact aliases are resolved and ambiguity-checked
before providers start, so a failed knowledge read falls back atomically and
no SQLite failure can partially apply a context boost mid-slate. An ambiguous identity, conflicting locality,
branch, explicit closure, or unsupported timed visit abstains. Weather and
regional signals require the candidate's own locality rather than the
requested search area.

The score component reuses the existing context cap: reviewed affinity can
raise the existing context component toward two points, by at most two points,
unless the legacy component already reaches two. The existing four-point cap
remains; reviewed and legacy points do not stack, nor do multiple claims.
It does not modify the quality, value, diet, booking or slot rules. Access
signals are not points. Shadow preserves the ordinary rank and cards; it
records only redacted proposal provenance in the private recommendation
summary. Apply can expose that provenance to the ordinary host
selection and delivery, labeled as general affinity rather than a restaurant
fact. No raw meal context, source weather ID, personal preference record,
review text or additional provider request is introduced.

## Provisional directions and review comparison

Both the local guide and ordinary recommend use the same pinned [context
guidance service](context-guidance.md). A separate admitted provisional projection supplies
source-linked, explicitly unreviewed directions, not a second rank model.
Names-only identities may provide exact native search labels, never recipes
or dietary-safety evidence. The host may select a currently applicable
direction with its claim ID, using the same date, place and occasion.
This supplies the existing SearchQuery once, before discovery, and does
not overwrite an explicit user food or constraints. An ingredient or
dessert association is not a verified complete meal; do not automatically
substitute it for the requested meal. A matching explicit named food may use the native exact search term and
the same strict source-qualified candidate path without changing its subject
or receiving draft points.

For selected directions, actual source menu/category evidence governs
candidate relevance through the existing pipeline, without draft points
or padding to five. The host must distinguish general context directions,
verified venue menu-name matches, missing evidence and other alternatives.
Branch geography is actual source-bound locality, not the query area or an
address substring. Exact and guarded composite menu titles attest mentions,
not ingredient origin, harvest, availability or safety. Timed meals still
require ordinary opening/slot evidence. Existing rank, budget, dietary and
booking constraints remain authoritative. An unadmitted or ambiguous
release cannot select a direction or change rank. The private summary and
host delivery distinguish context_recommendation, context_directions,
context_candidate_matches, context_fit and provisional_context.
Context-selected native Muse detach uses the existing text handoff (or
direct finished delivery for zero matches). There is no generic prewarm,
host slate expansion or extra provider pass by default. The explicit
flexible-directory exception is bounded as described below.

The existing publication pass runs descriptive review analysis on the
already-read candidate details: platform difference, distribution, aspects,
review frequency and 90-day trend. Each feature reports observed, neutral
or insufficient coverage. A neutral review_recommendation rank mode means
no independent blinded outcome study has passed the production gate.
Do not promote, demote or accuse a venue from anomalies or missing evidence.
--review-mode off disables this comparison analysis and its comparative
signals; ordinary provider opinions, ratings, booking and card contracts
remain. No second provider pass, new raw-review retention, or additional
rating score is introduced.

## Legacy compatibility

`food evaluate` remains an explicit developer/compatibility operation for
the full validated JSON corpus and versioned offer plan. It has offer-level
conditions, restrictions, identity, trace, fees and bounded slot semantics.
The reviewed SQLite repository is a bounded projection, not a substitute for
that full corpus. Passing the SQLite file as a legacy corpus fails with
`corpus_missing` and the ordinary context recommendation path as a fallback.
Replacing the legacy evaluator requires end-to-end parity for those offer and
constraint contracts, not a second ranking formula.

## Strict contextual search and flexible leads

The CLI preserves raw food intent before category resolution. A recognized
explicit venue genre is a separate source-evidence filter; a known incompatible
food or ambiguous named identity cannot be replaced. A selected direction may
coexist with the exact same named food, and a matching explicit contextual
dish uses the guide's native query label. This is not a new ranking bonus.
Names-only subjects without known category taxonomy must not be classified
by guesswork; the explicit venue filter must be observed at the actual branch.

Explicit named `--dish` and exact lexical item `--keyword` also preserve the
native term without a seasonal/occasion claim. Broad cuisine searches retain
their existing route. Ordinary named-food results require a positive printed
same-branch menu title or native offer title; review or list-category mentions
cannot fill the official slate. Where typed source locality is unavailable,
an ordinary menu match does not prove a regional-context claim; contradictory
locality is excluded. The host receives finished evidence-checked delivery
instead of a generic pre-menu slate. Existing menu reads are made once within
the bounded discovery path, and an empty result offers verification or a
broader search rather than unrelated cards.

A selected direction still requires exact source identity, branch scope,
actual printed menu/course name, and any requested visit evidence. OpenTable
shortlist details now retain independently observed same-profile locality;
contradictory or mismatched profile details cannot qualify. Tabelog native
course titles qualify only with an independently linked exact same-branch
course URL. Do not use reviews or course summaries as food proof.

Only explicit flexible exploration can use --context-flexible, and not an
explicit dish, named keyword or hard restriction. The already enriched
ordinary eligible pool can yield at most three separately marked general
leads, capped by the number of unfilled primary card slots. These are never
primary cards, comparison entries, selected-food matches or automatic picks.
Use that pool first. With room left, a capable primary can make one ordinary
directory check in the original area. If the guest did not fix a provider and
the primary has no such operation, the optional pass may use **one** capable
native reader already participating in that destination's discovery route.
For example, the US route can retain Maps as primary and read general leads
from its OpenTable discovery reader. The reader must have returned a usable
listing for the original query (an empty successful response is usable).
Link-only readers, host integrations and booking partners are not eligible.
A fixed unsupported provider stays unsupported. A failed primary, a recorded
refusal or rate-limit on the chosen route, or a previous normal primary
skipped for a refusal does not trigger another provider attempt.

This pass reads at most five distinct new branch details, all from the same
source. An exact availability request can use at most five additional branch
slot checks, never an assumed party size. A result lacking native branch
locality evidence is withheld. The counters in `discovery.context_fallback`
count adapter operations, not HTTP requests. `primary_provider` identifies the
unchanged target search; `directory_provider` is null until a reader is
selected. `source_selection` is `none`, `primary` or `connected_discovery`.
If a source blocks selection, `blocked_provider` identifies it. A refusal
during the operation stops the pass and discards its partial leads.
No unconfirmed visit is presented as available. Where nothing qualifies, offer
verification or a different search without silently relaxing the constraints.

Context diagnostics distinguish ranked reviewed signals from assessed,
identity-verified, geography, native menu, visit and emitted stages. The
number of source-scoped verified context candidates may be zero even when
the pinned guide has a legitimate provisional direction.

## Results below the verified threshold

Across named-food and explicitly flexible searches there are three independent kinds of output. Only
`restaurants` (and its ranked backups, `more_restaurants`) are compared,
counted as matches, eligible for the host picker, or used to start the normal
booking flow. A menu match does not prove stock, seat availability or food safety.

| Collection | What its evidence says | What the guest sees |
| --- | --- | --- |
| `restaurants` | The branch has qualifying evidence for the request. | The existing ranked cards. |
| `named_food_advisories` | An attributed public source names a specialty at this branch. | Source and literal dish title; ask the venue about current service. |
| `context_alternatives` | The guest opted into a flexible meal and a general restaurant satisfies the retained constraints. | Separate general alternatives, not matches for the requested dish. |

For selected or strict searches, the summary and finished host delivery include
`food_leads_html` and `food_leads_label` only when at least one lead survives.
The separate widget follows the ranked cards; it can be the only widget in a
zero-match answer. It does not introduce new rank or selection IDs. Neither a
source listing nor the absence of a result proves whether a dish is available.
`discovery.named_food_evidence_counts` records the candidates assessed before
publication; `named_food_recommendation.advisories_shown` is the final visible
count after branch de-duplication. Already-ready source evidence is preferred;
deferred native specialty and opt-in (`TABETAI_BRANCH_MENUS=1`) supplemental
branch reads share one logical operation per strict named run. Existing
ordinary runs are not opted into those reads. The existing dietary confirmation
also applies to this handoff. Empty evidence
does not trigger a generic search without explicit flexible permission.

Named-food reads are scheduled after inspecting available evidence. Within a
native directory's existing shortlist slots, reserve one for the highest-priority
eligible branch already in the filtered candidate pool (no extra search or other
source displaced). A structured dish-name hint for this exact native query,
then a branch-name or category match, guides that choice. Without those signals,
prefer an exact optional branch menu (when enabled), then native query position
before mixed-list reputation. Stable ties retain shortlist order. Do not use
review text, the provider's result count or a search hit as a printed item.
The cold budget is **one branch across sources**, not one per source: for iFoodie
this reads one branch detail and at most two dish pages, not galleries or
reviews. This caps upstream waits without promising an end-to-end latency. If
the chosen branch has no eligible evidence, stop rather than sweep every branch.

For diagnostics, `providers_in_pool` counts the filtered mixed pool;
`providers_assessed` counts the rows actually judged by the named stage. Neither
is a count of reliable dish matches. `deferred_probe` reports the distinct
planned branches, the scheduling reason and provider (or null), and the number
of eligible native branches left uninspected. For the selected native read it
counts normalized native item rows, rows with source IDs, typed same-branch
title receipts, and matching titles
before service-condition vetoes. The outcome distinguishes missing or failed
reads, wrong identity, missing item ID/provenance, no matching title, vetoes
and a qualifying lead. A pool row with no evidence is not proof of absence: a
trace with zero matching titles describes only the inspected branch. Profile-only
lists count as zero native rows. No user, review, location or raw title text is
copied into these counters.

To validate an installation, exercise both an empty native dish listing and a
provider-shaped branch detail containing a named specialty but no verified menu.
Check the on-disk summary, finished host delivery, widget text in all six locales,
and zero pick/comparison candidates in a leads-only reply. Review populations and
the learning/report pipeline are independent; a fixture is not live venue proof.

For native public-specialty titles only, resolve the named request against the
existing bundled names-only lexical identity and retain its unique exact aliases.
The application owns repository access and collision handling; the domain matcher
consumes resolved labels and has no storage dependency.
A dish-family or variant requires the complete exact label; a requested ingredient
may occur at its positive title-token boundary. Before this check, allow at most
two leading neutral presentation labels or a 1–4 digit product label (immediately
before CJK text). Do not accept arbitrary interior substrings, ambiguous identities,
flavor-only, negated or missing title receipts. The literal source title is
unchanged in the advisory. No new reviewed ingredient relation, menu rank,
current availability or dietary claim is inferred.
