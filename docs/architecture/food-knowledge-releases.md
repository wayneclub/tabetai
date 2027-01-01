# Global food knowledge and market releases

**Status:** P2 local-canary implementation, not a deployed or reviewed
knowledge release. The design started at `b5dfdcb4` (2026-12-31); the
canary is built on the validated Round 2 quality snapshot. It changes no
public feed, default search, D1 schema, shared translation store or R2
binding. The existing bundled inputs remain authoritative for the canary.
Section 8 describes the implemented local subset; the earlier sections
retain the target design and gates for any later reviewed publication.

## 1. Starting point and boundaries

The baseline has three distinct knowledge surfaces:

| Surface | Baseline | Meaning |
| --- | --- | --- |
| `knowledge/food-v2.json` | Revision 7; 226 IDs and 14 market configurations; 104,203 bytes | Search-only identities, parent graph, tags, translations, market picks and query rules |
| `knowledge/food_names.json` | 3,111 names-only IDs across en, ja, ko, zh-CN and zh-TW; 835,685 bytes | Lexical lookup, including unreviewed draft-derived names; no claims |
| `knowledge/regional-profiles.json` | 193 examples; 62,006 bytes | Typical recipes, not restaurant-specific facts or dietary certificates |

Paths above are relative to `src/tabetai/`. The counts and byte sizes are
from the baseline checkout, not live coverage measurements. All 14 market
codes occur in the search vocabulary; none establishes complete knowledge
coverage. The deeper records are governed by
`knowledge/schemas/food-records-v2.schema.json` and the authoring and
evidence rules in `docs/development/food-knowledge-authoring.md` and
`docs/architecture/food-understanding.md`. There is no shipped reviewed
corpus at this baseline.

`domain/market_food.py` builds a bundled `Vocabulary`. The existing
`food guide` and `food resolve` workflows use
`application/food/world.py`; `--refresh` conditionally reads `GET /v2/food`
through `providers/food_release.py`. That feed has a 256 KiB read limit and
an ETag keyed by revision. A successful newer vocabulary applies to the
current run only; a failed or incompatible read returns bundled data.
Neither this mechanism nor the V3 public feed implements a persistent
last-known-good market release.

`infra/learn` owns branch-title observations and their independent releases,
trend freshness, and aggregate coverage. `GET /v3/knowledge` reports counts
and feed paths, `/v3/recipes` returns typical examples, and the V3 index
returns branch identities. None is a reviewed culinary assertion store.
Do not extend the branch-title promotion algorithm into a factual review
gate or reinterpret `learning_release` revisions as food release revisions.

The target is a small offline core and one optional destination pack per
request, first piloted for JP, US, KR and TW. Keep search, menu evidence,
translation memory, trends, branch identity and private preference history
on their existing contracts. No new service, model, crawler or vector
index is necessary.

## 2. Identity, language and scope

A conceptual identity is permanent and never reassigned, regardless of
language, market, release or display label. The existing namespaces have
different purposes:

- A public search key such as `hot_pot` is a stable compatibility key.
  Editorial records already use namespaced IDs such as
  `dish_family:hot_pot_chinese`. Do not rename either namespace or rewrite
  saved preferences in place. Keep the approved
  `editorial/food-authoring/crosswalk.json` as the authority for the initial
  migration; the baseline tests cover all 226 public IDs. Round 2 uses the approved
  same-identity mapping in the local knowledge graph tooling; the P2
  compiler projects the approved crosswalk without duplicating an editable list.
- Only an approved `same` relation can identify one concept in both
  namespaces; the other relation values (`broader`, `narrower`,
  `related`, `none`) never imply interchangeable names or facts.
  Define any new canonical ID and its legacy mapping once in authoring.
  A market-specific dish not yet registered receives a new global ID with
  the appropriate family/variant relation before its pack can be published.
- Concepts are not strings. Index and normalize names for lookup while
  retaining the original display text. A collision is a set of candidates,
  not a reason to choose one silently. Preserve the existing v2 search-only
  alias uniqueness and market-default behavior for legacy search.
  New ambiguous aliases may be searchable as candidates outside that
  projection; they cannot be exact menu-item evidence or translations.
- Maintain one label record per (concept ID, exact locale, optional
  market scope). Legacy projections may emit duplicates for compatibility;
  these are generated views, not independently edited translations.
  An absent translation remains absent. Search aliases, romanizations,
  transliterations and market search terms are not automatically equivalent
  localized display labels. The owner must review the exact source and
  target labels and their semantic identity before using them as approved
  deterministic translations.
- Market selects the resolved destination, not the reader's language,
  the provider or a dish's origin. A Japanese search rendered in zh-TW
  and in English uses the same JP knowledge and ID. Locale selects a
  display label; zh-TW and zh-CN are distinct. Explicit language/script
  fallback rules may choose a display label and disclose the actual
  language, but a fallback is not a new verified translation. If no
  acceptable exact label is available, keep the original or ask Muse.
- A family and a variant are not the same identity. A string containing
  extra ingredients, preparation or serving details cannot be replaced by
  a matched substring. For example, a match to the hot-pot family must
  preserve the distinctions in 麻辣牛肉火鍋. Similarly, the existing ID map
  distinguishes popcorn chicken from Taiwanese chicken cutlets.

Use the current editorial record schema to define claims. A claim retains
its own ID, subject, predicate, value, source locators, review state, scope,
exceptions, and freshness. Global does not mean universal: regional,
seasonal and recipe qualifications remain attached even in the core.
It is possible for multiple scoped, non-equivalent claims to coexist.
An unresolved conflict is not resolved by pack load order.

## 3. Pack composition

| Install/load unit | Allowed data |
| --- | --- |
| Global core | Stable identity registry, curated search vocabulary, common labels and aliases, taxonomy, legacy compatibility map, and any approved globally applicable records. Retain a small bundled search baseline for every previously supported market during migration. |
| Market overlay | References to global IDs, destination query rules, picks, city/region associations, approved market-scoped labels, claims, sources and explanations such as typical methods, flavor, culture and seasons. Include a scoped status for non-factual example or names-only data if present. |
| Private authoring input | Drafts, unresolved claims, evidence candidates, review notes, quarantined material and held-out evaluations. Never part of a public read pack. |

Keep identity and its shared labels in the core. A market overlay may add
market-scoped labels, aliases, picks and claims but not redefine an ID,
kind, parent graph, global label or global claim. A regional technique,
recipe or preference is a scoped record rather than a replacement for the
global concept. If a shared record is intentionally reused, reference its
ID; do not independently edit a duplicate. The compiler rejects dangling
references to any entity, claim or source after composition, conflicting
definitions of the same record ID, duplicate label keys, invalid scopes,
cycles and unsupported schemas. Market A must never depend on loading
market B; promote a genuinely common dependency to the core. Preserve
legacy Japanese topical content and local search behavior until migrated
and measured; do not drop it merely to shrink a package.

The existing names-only index remains a compatibility search input, not
evidence. The initial split of files must not introduce a reviewed status
that the inputs lack. Keep typical recipe examples explicitly
`typical_example`, `dietary_status: unverified` and venue-confirmation
required. A reviewed regional culinary statement likewise cannot prove a
particular branch offers a dish, uses an ingredient, excludes an allergen,
has an available price or seat, or meets a dietary certification. An
omitted ingredient is unknown, not absent. Restaurant observations remain
in the branch/menu pipeline; live seller records decide time-sensitive
service, inventory and price.

## 4. One authoring and publication pipeline

Use `editorial/food-authoring/manifest.json` as the only editable authority
and `python3 tools/food_knowledge.py` for inventory, read-only check,
explicit `sync --write`, `build-draft` and `build-canary`. The existing
importer, validators and name/corpus compilers are internal or specialized
helpers. Reuse the approved ID crosswalk and preserve upstream source
hashes. Generated runtime and host projections are never independent
editable databases or name lists.

    Candidate term/evidence -> private authoring -> reviewer attestation
        -> validate reviewed records and scope -> deterministic projections
        -> immutable artifacts -> validate entire release -> publish pointer

The existing Learning runner may supply redacted candidate terms or coverage
counts for the editorial queue; it does not approve culinary content. A
candidate is not visible as a new fact. Keep the reviewed authoring revision
as the authoritative source for the core and overlays. Compatibility
projections and generated indexes are build outputs. Until the migration
is accepted, existing v2 vocabulary and examples retain their current
authoring responsibility; introduce one compiler at the cutover, not
two synchronized editable sets.

Publication preserves the authoring contract's explicit reviewer,
verification date, evidence grouping, conflict handling, source rights
review, attribution and review/expiration date for every published
factual claim. An inference or a legacy note is not a publishable
factual source. A successful model translation or menu extraction does
not create an approved concept label or claim. Apply
`domain.food.claim_readiness` at read time too: a published claim that
has reached either freshness deadline is unverified. Private cases,
preferences, raw menu assets and quarantine fragments stay out of public
artifacts and scan/translation feeds.

The future release operation must check the recorded source reuse and
attribution scope for the exact artifact, including derived explanations
and labels. A public URL, successful source read or content hash alone is
not a reuse grant. `infra/pool/rights.md` records current directory limits;
this design does not extend those grants or place marketplace menus,
images, prices or reviews in culinary packs. Unknown or withdrawn scope
blocks publication of the affected content. Retain the evidence-to-record
and record-to-artifact mapping so that a correction or withdrawal can be
located in all affected projections.

The approved, built artifacts and their manifests are immutable files.
Initially distribute them from the existing versioned release assets via
the existing Learning Worker only if needed; validate local fixtures
first. D1 is not another editable copy of the facts. If dynamic publication
metadata is later needed, use the existing learning D1 for a distinct
food publication record (sequence, manifest hash, review reference,
publication state/time and active pointer), recording candidate/evidence
references only where the authoring process requires it. No new D1
schema is part of Phase 1. Existing branch-title tables and scan tables
keep their responsibilities. R2 is a later optional storage location for
the same immutable larger artifacts, not the source of truth. Neither
R2 nor AWS is needed for the first release fixture or pilot.

## 5. Release and reader contract (proposed)

Introduce a separate, versioned public release manifest rather than
changing the shape or semantics of `/v2/food` or `/v3/recipes`. The
existing Worker and conditional-read adapter are extension seams;
do not add request endpoints in Phase 1. The proposed manifest contains:

| Field | Contract |
| --- | --- |
| `schema_version` | Manifest schema understood by the reader. Reject unknown versions. Artifact schemas are explicit and independent. |
| `sequence` | Monotonically increasing publication sequence, even for rollback. Not the v2 vocabulary revision or a learning branch release revision. |
| `authoring_revision`, `published_at` | Auditable reviewed build identity and UTC publication time. |
| `global` | Core version, artifact schema, exact byte size and SHA-256, immutable object key. |
| `markets[market]` | Market version, artifact schema, size and hash, object key, and the exact compatible core hash(es), validated at build time. Absent pack means no deep overlay, not no dishes. |
| `withdrawals` | Cumulative revoked artifact hashes and stable record/revision identifiers needed to prevent re-serving the withdrawn data, including known derived views. |

A separate market version can advance without changing the core or another
market's artifact. A core update may reuse a prior pack only if the exact
new hash is listed as compatible after revalidation. A new manifest is
published only after every advertised combination validates; independent
market updates reference the unchanged core and unaffected packs. The
reader caches validated compatible pairs keyed by artifact digest rather
than by a mutable filename. Retain the current and one previous allowed
pair per recently used market for recovery (initial proposal); evict cold
market packs with a bounded byte cap. Never remove artifacts still
referenced by a current, non-revoked recovery manifest. Set concrete cap
and pack limits after measuring the baseline; validate max record/file and
aggregate sizes at or below the existing corpus loader bounds. No image
data belongs in these packs.

Use canonical deterministic UTF-8 JSON/JSONL for the artifacts. Hash
exact issued bytes (the decoded payload, before parse; if compressed,
bound both transport and expanded size). Validate schema, bytes and all
references, not just the hash. Use HTTPS and the existing trusted release
origin, immutable artifact keys and bounded reads; reject arbitrary
manifest URLs, redirects to other origins, paths outside the release
namespace, oversized decompressed content and unknown schema. Hashes
detect changed/corrupted bytes, not source authorization. If artifacts
are moved to R2, keep the same manifest and trust boundary.

Reader flow:

1. Resolve the destination market independently of output locale; use
   the bundled baseline immediately if no optional update is available.
2. Read a small manifest conditionally (ETag); a 304 reuses a previously
   verified manifest, never an unvalidated local file. Use a bounded
   freshness window and existing explicit refresh behavior; do not add
   a required network request to ordinary restaurant search.
3. Compare the sequence to the highest validated sequence already
   observed; reject older pointers and same-sequence manifests with
   different contents. Verify the manifest before accepting withdrawal
   information. Persist accepted withdrawals independently of the active
   content pointer, even if downloading its replacement artifacts fails.
4. Stage only the required core and selected market overlay (plus any
   approved fallback pair). Validate the complete pair and every exposed
   claim first; activate it with one atomic local pointer transition.
   An in-flight food resolve/plan/evaluate sequence pins its artifact
   pair; pass that identity through the existing corpus/plan digest
   checks so a newer release cannot silently change the plan.
5. On concurrent update, guard the pointer transition against stale
   sequence writes. Partial data remains invisible and temporary files
   can be cleaned up. Keep independent older valid pairs for other
   markets. Changing display locale does not cause another pack fetch.
6. If the selected market has no valid pair, use the last allowed
   compatible pair or the bundled search baseline, with explicit
   source/status and unknown depth. Do not report a successful full
   knowledge update or replace an older valid pair because a fetch timed
   out. New clients with an old Worker should fall back to existing v2
   and bundled search; old clients continue to use their current
   endpoints unchanged.

Normal failure recovery can select the previous allowed pair. An operator
rollback instead publishes a new higher sequence referencing formerly
validated compatible artifacts; old manifests cannot replace newer
pointers. Never use recovery to undo a withdrawal. If any artifact includes
withdrawn content, make it unavailable and choose an allowed replacement
or downgrade to a safely filtered lexical core. Persist deny information
locally so an already known withdrawn identity/claim revision/label is
not revived by an older pack, archived corpus, legacy bundled projection
or dependent deterministic translation. Retire IDs using a tombstone,
never reassign them; a corrected claim is a new reviewed revision under
its stable identity. A legitimately reapproved revision is not the
previously revoked one.

Completely disconnected or legacy readers cannot learn new withdrawals
immediately. Check deadlines for factual retrieval on disk; fail closed
for known revoked or expired claims, expose stale/partial status for the
rest, and refresh revocations before serving deep facts once connected.
If a built-in old reader cannot apply a withdrawal, publish a corrected
bundle and do not claim remote recall of installed bytes. Preserve all
known local withdrawals across pointer rollback and GC.

## 6. Translation and menu integration

A menu item retains its exact original text, branch, source, channel and
observed prices, regardless of food knowledge identity. Resolve known
whole-label names against approved locale-specific labels before asking
Muse; use only exact, unambiguous equivalence. Existing search-only
vocabulary can still support discovery and explicitly curated lexical
matching under the current contract; it is not a reviewed translation
or factual store. Unknown, mixed-language, ambiguous or modified labels
go to the existing Muse path.

A generated translation belongs to translation memory, not to this
corpus. If an approved label is corrected, the next deterministic lookup
uses the corrected label; invalidate only cache entries dependent on
that withdrawn/revised label, not a whole market or the original menu
recognition. A label derived from a pack carries the label identity and
revision if it is cached. Neither packs nor their invalidation keys
contain restaurant prices or user identity. Keep existing local/live
fallbacks and do not introduce a dependency from the menu cache into the
food release service.

## 7. Implementation sequence and gates

Phase 1 accepts this specification only. Subsequent P2 work starts with
an offline compiler and reader fixture, using the present JSONL schema
and reviewed crosswalk; do not enable a new network download, automatic
reclassification or publish a corpus before approval of actual content.
Keep `food-v2.json`, names-only, the Japanese guide assets and existing
API contracts available during the dual-read compatibility period.
Measure a core that keeps every supported market's search baseline before
reducing the installed files. Then pilot JP, US, KR and TW overlays;
other markets retain their existing baseline until their own pack is
ready. Do not infer completeness from the number of IDs or translated
names. Require an explicit owner-reviewed release before enabling a
network pilot; if no reviewed content exists, exercise versioning with
synthetic fixtures only.

The following tests are acceptance requirements for that later
implementation, not test results of this document:

| Fixture / entry point | Required result |
| --- | --- |
| Build twice from identical authoring input and explicit evaluation clock | Identical bytes and hashes; no duplicated editorial facts in multiple stores; same vs broader/narrower crosswalk tests pass. |
| One new regional variant and a shared ingredient in JP/TW | Variant has its own ID and family link; ingredient identity is shared; scoped claims coexist; unresolved label collision returns candidates. |
| `food guide --market JP --language zh-TW` then English | Same selected pair, identity and local search term; correct display locale, no second pack fetch, no accidental zh-CN substitution. |
| `food resolve` on hot-pot family, specific modified label, and lexical-only term | Keep variants distinct and modifiers intact; names-only is never a factual claim or proof of serving; ambiguous translation not promoted. |
| Pack references missing ID, redefines a core label, invents alias equivalence, includes unresolved/draft/expired or forbidden-source record | Reject publication or activation; existing validated allowed pair remains. |
| `food guide --refresh` with mocked Worker 304, malformed manifest, same sequence/different hash, wrong core/schema/market, oversized or partial response, failed disk rename | No partial activation. No unnecessary download under 304. Older compatible pair or safe bundled fallback; no user input transmitted. |
| Updating JP from sequence 8 to 9, KR unchanged; new core with incompatible KR pack | JP update reuses unchanged core/KR artifacts; incompatible advertised combination rejected; unaffected in-flight requests remain pinned. |
| Sequential/concurrent publish and read; old plan used after release switch | Only expected pointer revision advances; requests use one validated pair; stale plans rejected or evaluated against their original permitted pair. |
| Rollback with a newly revoked claim or localized label also present in the previous pack and derived cache | New sequence cannot reactivate revoked content; caches and known bundled projections respect persisted deny state; expiry and offline limitations explicit. |
| Current search/recommend/guide and installed Muse bundle | Existing IDs, search/branch contracts, market switching, no-memory behavior and legacy v2 clients remain compatible. Typical recipe data never confirms restaurant ingredients or safety. |
| Capacity and latency | Measure current and proposed bundle bytes, bytes per market, decoded memory, cold/warm p50/p95 load time, lookup hit/miss and evidence status by market; no extra fetch on normal search. Record bounds and fallback at cap before considering R2. |

Extend `tests/test_market_food_v2.py`, `tests/test_food_id_map.py`,
`tests/test_food_knowledge.py`, `tests/test_food_migration.py`,
`tests/test_food_understanding.py`, `tests/test_knowledge_v3.py`,
`tests/test_regional_profiles.py` and `infra/learn/check.mjs` at the
respective seams. Run `python3 tools/run_tests.py` and
`node infra/learn/check.mjs` for the later implementation, then rebuild
and check the portable Muse bundle with the actual CLI entry point.
Use sanitized fixtures; do not read live restaurant pages or publish
an artifact to prove a local pack contract.

Pause after local compatibility and release-validation tests; require
reviewed corpus evidence, measured size/coverage and an explicit
rollout/rollback rehearsal before enabling a shared artifact feed.
A failing pilot never changes global ranking, branch identity, source
menu evidence or the user-facing booking workflow.

## 8. Implemented local canary

Build an immutable directory from the existing vocabulary, approved
crosswalk, names-only validation input and typical recipe examples. The
compiler is intentionally pinned to bundled identities, labels, graph,
market vocabulary and examples. It cannot approve new culinary assertions,
labels or source rights. Pick order/revision can vary in controlled pilot
fixtures; a new authored corpus requires a different reviewed publisher.
The manifest contains `channel: local_canary`, `built_at`, a source digest,
sequence, exact artifact descriptors and hash-level withdrawals. It is not a
publication receipt or reviewer attestation.

```sh
python3 tools/food_knowledge.py build-canary --out /tmp/tabetai-market-canary --sequence 1 --as-of 2026-12-31T00:00:00Z
python3 tools/tabetai_cli.py food resolve --market JP --language zh-TW --term ramen --market-pack-dir /tmp/tabetai-market-canary --market-pack-cache /tmp/tabetai-market-cache
python3 tools/tabetai_cli.py food guide --market TW --language en --no-memory --topic 'ingredients:beef' --market-pack-dir /tmp/tabetai-market-canary --market-pack-cache /tmp/tabetai-market-cache
node infra/learn/check_food_market_artifacts.mjs /tmp/tabetai-market-canary
```

Choose new output and private cache directories; the builder refuses to
overwrite an existing destination. The output is a manifest and five
immutable digest-named objects: one core and four JP/US/KR/TW overlays.
Only the selected pair is composed. These generated artifacts are not
checked into the source tree or installed Muse bundle. The bundle still
carries the established v2, names-only, regional profiles and Japanese
guide assets for compatibility. Names-only matches stay lexical and
recipes stay `typical_example` / `dietary_status: unverified`; no new
reviewed claims are produced.

`--market-pack-dir` is an explicit local-only opt-in to `food guide` and
`food resolve`; `--refresh` cannot be combined with it. The destination
market determines the pair independently of display language. The local
canary uses bundled trends rather than calling public feeds. Without the
flag the existing commands, v2 source semantics, trend policy and result
shape remain unchanged. The opt-in result adds `market_pack` status,
market, mode, reason and validated sequence/hash provenance where present.
A missing, invalid, unsupported or withdrawn pair yields an explicit
bundled or permitted last-known-good fallback, never an invented claim.
Recipe `profile_source` distinguishes `market_pack` from
`bundled_cross_market` typical examples. When a requested label is absent,
`name_language` reports the actual display language and `name_fallback`
marks the opt-in fallback; language and evidence scope stay separate.
The existing editorial `food plan` / `food evaluate` contract is unchanged;
reviewed artifact plan pinning and record-level withdrawal are still later
publication work.

Caching is also opt-in. `--market-pack-cache` selects an owner-private
local directory with an exclusive process lock; a conditional manifest
read is only useful with previously validated bytes. The reader verifies
canonical schema, exact hashes, bounds and compatible references before
activation, persists the highest accepted sequence and artifact-deny
union before replacement data, and atomically records a validated active
pair. A lower sequence or conflicting same sequence cannot overwrite this
state. A higher sequence may select a previously validated pair only if its
hashes remain allowed. Limits are 64 KiB for the manifest, 256 KiB per
artifact and 4 MiB for managed cached files with reserved trust-state space.
Current and previous permitted pairs may be used for fallback; there is no
automatic physical cache GC or remote activation. Corrupt trust state,
unsafe paths, unavailable lock or cap fail closed rather than ignoring
withdrawals. Omitting the cache makes the invocation ephemeral. With
`TABETAI_NO_CACHE=1`, an explicitly named trust ledger can be read to honor
recorded denies but no new state or artifacts are saved; newly observed
withdrawals cannot persist in that mode. Removing all local state also
removes its historical knowledge, and the artifact hash deny list is not
a global record-level revocation system.

The standalone Worker artifact handler uses only fixture-supplied bytes;
it is not routed from the deployed Learning Worker. It checks exact
canonical JSON, descriptor/hash/size and local canary shape before serving
GET fixture responses or matching ETag 304s. Revoked or unreferenced
objects are unavailable. A valid withdrawal manifest can still be read
if its replacement artifact fails. Exact semantic equality with the
bundled vocabulary and approved crosswalk is enforced by the compiler
and Python reader; the fixture handler is not a reviewed publisher.
No web service, production D1 migration, credentials, AWS or R2 resource
is needed. Keep the separate Learning and Index checks and the actual
staged CLI in the final local gate before considering a reviewed pilot.
