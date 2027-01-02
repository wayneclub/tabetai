# Food knowledge: one SQLite release

**Status:** implemented local SQLite architecture. No reviewed public database
publication, cloud activation, or deployment is part of this change. This
replaces the experimental five-object market-pack layout rather than adding
another installed knowledge store. The historical P2 canary, P1b eligibility
and P3 menu storage experiments remain local evidence, not production rights
or capacity commitments.

## One authority, one runtime asset

`editorial/food-authoring/manifest.json` lists the canonical editable sources:
core search vocabulary, profiles, approved crosswalk, categories, legacy
source graph/prose, labels and topics, contextual guide/trend inputs,
regional ledgers, learning shards, explicit lexical admissions and source
reference reports. See the developer food knowledge authoring guide.
The developer entry builds exactly three tracked generated outputs:

- `src/tabetai/knowledge/food.db`: the one installed static culinary database.
- `src/tabetai/knowledge/food-manifest.json`: its tiny exact size/hash/sequence descriptor.
- `infra/learn/food_db_projection.mjs`: a thin generated Worker projection
  of IDs, market ordering and release metadata. It is not a second editable
  source, not a recipe database, and not bundled in the installed skill.

The previous 226 core search IDs, 3,251 lexical reference IDs, 202 typical
examples and 14 market configurations survive migration. The approved `same`
relations merge 155 lexical references into existing core canonical IDs; the
result is 3,322 canonical identities and 3,477 origin/evidence references.
Every non-same relation remains distinct. Candidate/draft claims, raw source material, review queues and raw acquired
workbook are not installed. An optional v3 compiler projects only explicit
accepted claim/source review metadata into the same database; production
remains v2. See the [runtime decision](../decisions/0003-food-knowledge-runtime.md)
and the reviewed-evidence section of the developer authoring guide.

Selected priority-market source examples are a separate opt-in context
projection, not reviewed recipes or full source records. Exact resolved
reference IDs or attested language-tagged names in the explicitly requested
market can return a bounded original source summary with row/source hashes,
locators and rights metadata. Default resolve, guide, dietary eligibility,
menu localization and previews do not consume this context.

## Schema and provenance

Tables `entity`, `ref`, `lookup`, `relation`, `menu`, `market`, `profile`,
`context` and `meta` separate canonical identity, immutable original reference
payloads, indexed exact normalized/folded lookup, approved relations, the
trusted exact menu-label guard, destination routing, origin recipe examples
and orthogonal context. SQLite foreign keys, application ID/schema version,
validation of every record, exact crosswalk proof, order-preserving projection
and a reproducible logical semantic digest guard the compiler. The original
names/labels/source roles remain available through `matched_refs`; a market
default or query synonym never proves identity. 108 normalized forms remain
intentionally ambiguous rather than collapsing broader/narrower concepts.

Resolution returns a single `entity` only for one canonical match; ambiguous
lookups return all `candidates` with `entity: null`; unmatched terms return
neither. There is no duplicate singleton. Display name, actual `name_language`,
`name_fallback` and `name_source` are explicit. Names-only references do not
supply recipe, dietary or restaurant evidence, even if approved same means
their canonical ID is also a core search concept. Actual core matches use
search-only labels and typical examples with their authored origin, never a
restaurant's exact ingredients or safety. Different Chinese locale tags are
not silently interchangeable.

The SQLite reader in `tabetai.knowledge` is a neutral, read-only standard
library leaf. Indexed point queries avoid parsing the full lexical list;
market-specific queries read only their requested routing/configuration.
The ordinary Python CLI import opens no culinary database. Per-command
profile lookups cache only the selected immutable release and preserve the
origin market even for cross-origin examples. Japan's seasonal guide reads
one context row; the installed host reads procedural `references/food-guide.md`,
not a full graph or culinary Markdown file.

## Build, check and local preview

```sh
python3 tools/food_knowledge.py inventory
python3 tools/food_knowledge.py check
python3 tools/food_knowledge.py sync --write
python3 tools/food_knowledge.py build-draft --out /tmp/food-draft --as-of 2027-01-01T03:00:00Z
python3 tools/food_knowledge.py build-db --out /tmp/food-preview --sequence 5 --as-of 2027-01-01T03:00:00Z
python3 tools/tabetai_cli.py food resolve --market KR --language en --term 콩나물국밥 --knowledge-db /tmp/food-preview/food.db
python3 tools/tabetai_cli.py food guide --market TW --language zh-TW --no-memory
```

`check` is read-only. Fixed-output `sync --write` fences the selected checkout's
source and output digests, stages files in private same-parent paths and
installs the database and its verification manifest last. Ordinary failures
restore previously owned bytes. This is not a multi-file crash-atomic
transaction: a torn set cannot pass manifest/DB/Worker verification and
explicit sync repairs it. The packaged database's actual bytes must always
match its descriptor SHA and size. Independent compilations by the same
SQLite producer reproduce bytes; other library versions may use different
page layouts, so the checker also proves exact schema/integrity and logical
semantic digest plus the actual issued binary descriptor. Semantic equality
does not churn a valid binary.

The new-directory preview contains only `food.db` and its adjacent
`food-manifest.json`; its channel is `local_preview`. It is explicitly opened
by `--knowledge-db`, never installed by default. The manifest has schema,
publication sequence, revision, authoring digest, build clock, database size,
byte digest, semantic digest and withdrawals. The reader verifies provenance,
manifest constraints, database integrity/schema and exact approved relation
proof; a corrupt, missing, incompatible or withdrawn preview fails closed to
the verified bundled release. `--knowledge-cache` is optional and explicit;
a private ledger prevents replay and retains the last compatible nonrevoked
verified preview. A higher publication sequence can deliberately point to
an older compatible database artifact. `TABETAI_NO_CACHE=1` avoids artifact
reuse/writes while respecting existing trust state. Default previews are
in-memory and write nothing. No preview can self-authorize deterministic
menu translations or positive dietary eligibility. Hard restrictions in an
unreviewed preview return no eligible suggestions (`unreviewed_preview`),
not an inferred safe menu. Ordinary typical examples stay visibly unverified.

## Public distribution and Worker boundary

No new D1, R2, AWS, model, crawler or vector index is required. Existing
Learning/Index source code uses the thin generated core/market projection
for aggregate counts, public directory links and trend feeds. Shared menu
title evidence is withheld while source rights remain unverified. The previous
large culinary JSON endpoints are not a runtime dependency. `--refresh`
reports `public_release_inactive` and uses bundled SQLite with no HTTP.
`node infra/learn/check_food_db_artifact.mjs` validates exact immutable
manifest/database GET, ETag and withdrawal in a local fixture only. It is not
a routable reviewed publication or deployment. A later public release requires
explicit authorization and rights/review, signed or otherwise trusted release
identity, monotonic sequence and withdrawal/rollback controls. No source
preview or unsourced culinary claim becomes public because its hash matches.

Menu translation uses the installed trusted exact label gate only; policy
`menu-text-v5` invalidates previous translation decisions; a source-specific
field attestation is required for an official native translation. Visual
recognition translations are ignored until the separate pending-text step.
Exact Food label reuse requires an unambiguous
explicit source locale and approved core label, ambiguous names stay original
or pending, and no cross-source entity/price/availability merge is inferred.
P1b shared translation eligibility and P3 menu snapshot experiments remain
synthetic-only and blocked for live activation without verified grants and
repeat-use evidence. See [shared menu eligibility](../operations/menu-translation-eligibility.md)
and [storage contract](../operations/menu-shared-storage-contract.md).

## Acceptance

Run the official Python offline suite, `food_knowledge.py check`, Learning
and Index checks, the local SQLite artifact fixture, independent source/DB
semantic parity, actual installed guide/resolve/menu workflow and negative
ambiguity/rights/preview/dietary tests. A strict publish validator must reject
the draft quarantine; source facts and review statuses are not promoted by
this architecture. Measure real indexed lookup and selected context query
plans, package raw/gzip bytes, cold/warm local timings, no hidden network and
no write sidecars. Do not interpret local fixture metrics as cloud bills or
live latency. Production push/deployment is separately authorized.
