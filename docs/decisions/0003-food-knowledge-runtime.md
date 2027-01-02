# Food knowledge runtime and context redesign

Status: Phase P1 implementation; later schema and recommendation
changes are proposals and require their own acceptance.

## Decision

Keep one portable knowledge database and one venue recommendation pipeline.
Do not replace existing provider, identity, booking, card, update, or transport
modules to activate a second food engine. The current SQLite v2 artifact
contains names, search directions, typical examples and context. It does not
contain the reviewed factual claim corpus required by the optional legacy
retrieval workflow. Do not interpret either names-only coverage or a local
preview as reviewed culinary evidence.

### P1: current module boundaries

| Owner | Responsibility |
| --- | --- |
| `editorial/food-authoring/manifest.json`, `tools/food_knowledge.py` | Declared authoring inputs, deterministic compiler checks, database/manifest/projection generation. |
| `knowledge/catalog.py`, `knowledge/db_schema.py` | Single immutable SQLite release, exact schema/metadata/digest/preview trust and bounded read-only queries. |
| `storage/food_repository.py` | One selected catalog per query operation; canonical identity, display labels, strict labels, lexical references and bounded reference examples. Existing `storage/food_catalog.py` functions delegate to this owner. |
| `storage/food_index.py`, `storage/food_knowledge.py` | Explicit legacy developer/published-corpus interface and fixtures. Validate the exact loaded snapshot once; use the same name normalization as the catalog. A missing corpus remains missing. |
| `commands/food_read.py`, `commands/food_arguments.py`, `commands/parsing.py` | Lightweight guide/resolve command composition. Share existing option builder and date validation with the full CLI. |
| `application/food/world.py` | Scoped search directions and existing preferences; all identity and label reads use the repository. |
| `commands/food.py` | Legacy retrieve/plan/evaluate, history and preference composition; import venue evaluation/rendering only when required. |

The application may read a catalog selected by the command. No repository
operation caches the authority of an external preview or changes trust.
Keep the search-only routing vocabulary and the exact canonical identity
distinct. Keep the existing menu eligibility, source-label, folded-label and
ambiguity rules. Guide/resolve normal execution does not open a venue client,
import the ranking or renderer workflows, or create a worker. Editorial
resolve remains explicit and quarantined where applicable.

P1 does not change the SQLite schema, release bytes, provider behavior,
public JSON fields, current date/season/weather policy, or ranking. It does
not activate remote knowledge refresh. The older reference format stays
readable. Tests use fictional examples and an empty HOME; no live venues or
bookings are requested.

## Proposed P2+ model

The next schema should retain the canonical entity/reference IDs and approved
crosswalk, exact alias index, menu-role eligibility, market routing, and
release provenance. Add typed, normalized projections of the existing
authoring claims. Do not introduce a second database, an always-on service,
or a separate ontology. Countries/regions are scopes of evidence rather than
an exclusive property of an entity.

| Proposed records | Keys and semantics |
| --- | --- |
| `claim` | Stable ID; canonical subject FK, predicate, object FK or typed value, assertion, basis, confidence, review/verification time, expiry, exceptions. Keep non-query metadata in bounded canonical JSON. |
| `source`, `claim_source` | Stable source ID, publisher, locator, retrieval date, content digest, rights and claim-specific evidence links. |
| `claim_scope` | Scope-group ID; market, canonical region, month mask/year, condition/occasion. Unspecified context is unknown; preserve OR/AND grouping. |
| `context_link` | Compiler-derived indexed seed/relation/claim projection; never an independent fact. |
| `trend_snapshot` | Market/region, food, metric/basis/window, as-of, expiry, coverage and source; separately identify popularity searches versus observed sales. |

Use the existing indexed exact alias lookup first. Index claims by
`(subject, predicate)`, `(object, predicate)`, and bounded context retrieval
by `(market, seed, relation, claim_id)`. Retrieve a small candidate batch
before hydrating details. Do not scan or load the whole index per answer.
Preserve the existing bounded lexical fallback unless held-out measurements
justify another index. Evaluate realistic artifact size and validator limits
before changing the current 8 MiB database and other resource caps. Do not
approve arbitrary schema/index extensions in a preview.

The proposed repository operations are resolve, canonical labels, bounded
claims and neighbor queries, batch features, sources, market directions and
as-of trends. The repository owns retrieval; pure domain modules own context
and evidence evaluation. The current `MealContext`, request, plan and
evidence contracts provide the starting point, not another incompatible
context object. Context includes the validated destination/zone and meal
time, explicit dish and restrictions, preferences/companions, budget, and
optional weather observations with source, target time and basis. Unknown
conditions must be explicit. Rain logistics, temperature preferences and
local food seasonality are independent soft directions; none can replace a
named cuisine or a hard restriction. A typical recipe is never proof of a
venue's ingredients or menu.

A future plan pins release digest, context and policy version, and routes
into existing search/enrichment and availability. Keep the current
confirmed-hours gate and separate unconfirmed leads. Assess actual menu and
same-place evidence before rank; use existing reputation inputs once as a
quality prior. Retain existing Muse cards, selection and confirmation. The
host supplies language interpretation and renders results, not a duplicated
food engine. Private preferences, feedback, live weather and venue
observations remain separate from the public knowledge artifact.

## Migration and acceptance

1. Freeze held-out requests and evidence, validate legacy fixture outputs,
   and record separate local query, cold CLI and full provider latency.
2. Keep the P1 read facade and backward-compatible command contracts. Verify
   identity collisions, normalized spellings, source label fallback, local
   preview trust/withdrawal and exact corpus snapshot validation.
3. Implement the typed compiler/projections only after reviewed, rights-
   cleared source data is ready. Preserve canonical IDs and version the
   manifest/schema. Validate all rows, exact bytes, references, rights,
   supersession, and artifact/resource bounds. Quarantined drafts stay out.
4. Introduce opt-in structured recommendations using the existing provider
   pipeline; compare both modes with the same fixed evidence. Test multi-
   signal context, stale/missing information, explicit cravings, allergies,
   hours/last-order, local holidays and source failures. No invented claims.
5. Verify one real installed bundle outside checkout, six-language output,
   unchanged cards and all regression/privacy tests before adoption.

Compatibility and rollback are release-level: schema v3 requires a compatible
runtime; a v2 host keeps the last complete v2 bundle. Do not mix database
and manifest bytes from different releases. If a pinned plan becomes stale,
rebuild it rather than silently evaluating it with new evidence. Keep the
legacy recommendation path available under an opt-in transition until the
quality/latency gates are met. Roll back the entire verified artifact and
runtime together, without bypassing withdrawals. No public database channel
activation, version bump, data migration or release is part of P1.
