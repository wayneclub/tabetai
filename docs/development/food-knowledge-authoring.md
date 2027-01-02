# Food knowledge authoring

**Status:** authoring record contract v2 and optional v3 SQLite projection;
one canonical authoring registry. The legacy F3–F5 runtime commands can read
an explicit separate developer corpus; see [architecture](../architecture/food-understanding.md#implementation-status).
No reviewed release exists yet. This guide owns runnable authoring steps, schema interpretation
and verification. [Architecture](../architecture/food-understanding.md) owns
the design and [host requirements](../architecture/food-understanding-requirements.md)
record the original input and its resolved conflicts.

## Start here for Karina

1. Use `src/tabetai/knowledge/schemas/food-records-v2.schema.json` as the executable
   contract. Select `#/$defs/entity`, `claim`, `source`, `explanation`, `case`,
   `context`, `direction`, or `preference` for that record. `fragment` and
   `manifest` are tooling records. No external schema lookup is needed.
2. Copy the synthetic `entity.json`, `claim.json`, and `source.json` examples
   in `src/tabetai/knowledge/examples/` into an editorial workspace outside
   the checkout. They are invented shape examples, not culinary facts. Replace
   every synthetic identity, source and reviewer before claiming review.
3. Use the canonical authoring registry below. Do not hand-copy the
   graph into a second unsourced knowledge list or edit generated assets.
4. Resolve entity classification and source evidence before promotion. Author
   P0 body-versus-oil, sauce/stock/technique decomposition, dietary distinctions,
   service and price records first. GPT owns tools/schema, Karina owns content
   and human review. Changes to either shared contract require compatibility
   review; schema major versions are not silently changed.
5. Submit JSONL with one record per nonblank line, plus explanations/cases as
   needed. Run draft build and validation. Use JSON error paths to correct
   records. A structurally valid draft is not a verified statement.

Do not commit private preference files, booking records, real-user cases or
copied material without redistribution rights. No content is sent to another
person or host by these tools. Share the reviewed artifact through the user's
chosen process; bundle staging does not install or publish it.

## One authoring entry

`editorial/food-authoring/manifest.json` is the only editable registry for
food identities, market configuration, examples, crosswalk, categories,
legacy topology/labels/drafts, regional evidence and selected learning
shards. Edit the listed source records under that directory; a new source
file must be explicitly registered. The generated `src/tabetai/knowledge/food.db` and `food-manifest.json` form the only installed culinary data. The thin generated `infra/learn/food_db_projection.mjs` serves Worker counts and approved search IDs, not a second editable source. The source files, reference-only evidence and quarantined claims
are excluded from installed bundles.

Run from the checkout with Python 3.12+ and no additional packages:

```sh
python3 tools/food_knowledge.py inventory
python3 tools/food_knowledge.py check
python3 tools/food_knowledge.py sync --write
python3 tools/food_knowledge.py build-draft \
  --out /tmp/food-draft-review --as-of 2027-01-01T03:00:00Z
python3 tools/food_knowledge.py build-db \
  --out /tmp/food-market-preview --sequence 5 --as-of 2027-01-01T03:00:00Z
```

`inventory`, `check` and `sync` without `--write` never modify the checkout.
`check` validates the complete canonical inputs and reports any missing,
unsafe or different generated paths. Run explicit `sync --write` only after
reviewing intended authoring changes; it plans the fixed DB, manifest and thin Worker projection first,
locks and checks source/output digests, and rolls back ordinary write errors.
After an interrupted machine/process, run `check` and then explicit `sync`
to repair an incomplete generated set. No command deploys or publishes.
A selected alternative checkout is explicit, e.g.
`python3 tools/food_knowledge.py --checkout /path/to/checkout check`.

The build timestamp is an explicit clock, not a claim verification date.
Builds require new directories outside the checkout; generated artifacts
are not committed. `build-draft` emits the quarantine corpus and validation
counts; `build-db` emits one local-preview SQLite database and adjacent exact manifest. Both read canonical sources directly, can preview reviewed edits without syncing tracked output, and reject source changes during the build.
The former must not pass strict publication validation until independently
reviewed and rights-cleared.

For a separate reviewed JSONL workspace, low-level validation and release
building remain specialized offline tools, not another editable authority:

```sh
python3 tools/validate_food_knowledge.py \
  --corpus /tmp/food-draft-review --as-of 2027-01-01T03:00:00Z
python3 tools/validate_food_knowledge.py \
  --corpus /tmp/food-draft-review --as-of 2027-01-01T03:00:00Z --publish
```

The second validation is expected to reject the unreviewed quarantine.
Legacy machine-drafted labels and topics listed in the canonical manifest
still carry their inference source and draft status: they are not verified
translations or factual claims. Existing labels win; do not overwrite them
with uncertain candidates.

Topic file rules:

- A draft may not redefine an existing entity. Use `extra_names` to add
  synonyms to one, as `legacy-composition.json` does.
- Topics may refer to one another. Every name, in every language, must resolve
  to exactly one entity.
- A variant repeats its family's ingredients. The engine does not lend them, so
  an omission would hide an allergen. State `may_use_ingredient` when a recipe
  varies.
- An ingredient that is not listed is unknown, never absent.

Edit editorial JSONL in the input directory. Its old manifest checksums will
no longer match after edits: use **build** to regenerate a new manifest from
the edited files, then validate the output. Build does not trust the input
manifest or mutate input files. It only reads the documented JSONL names.
Unknown files (including import reports) are not included in a release.

`--publish` on build/validation is a stricter gate, not a deployment command.
It requires reviewed entities/claims/explanations, current verified evidence,
resolved classifications, explicit rights review/attribution, a published
manifest and no raw quarantined fragments or held-out evaluation cases.
Remove quarantined raw fragments from the release input after preserving
them privately. An unresolved draft cannot be published by adding a manifest
flag. Failed builds do not create the requested output directory.

Every tool emits JSON on stdout and exits 0 on success, 1 for invalid data,
or 2 for command-line usage errors. Diagnostics include record IDs or JSON
paths and reason codes. No HTTP calls, LLM calls, browser use or booking
actions occur. The runtime `food` commands accept an unpublished directory
only with `--allow-draft`, and label every claim from it `unverified`.

## Reviewed evidence for schema v3 (foundation)

The v3 compiler consumes an explicit extension of the canonical authoring
manifest, never the draft ledger inventory. Current distributed data remains
v2. Do not promote drafts just to test the compiler. A v3 release requires
at least one accepted claim or trend. In a selected isolated authoring
checkout, declare release.schema_version: 3 and a sorted reviewed_claims list
of ordinary reviewed-claims/<name>.json paths. Each ledger has only
schema_version: 1, status: "reviewed", market, sources, claims, trends and
review_receipt.

- Sources use the existing v2 source record. Requires actual retrieval
  timestamp/content digest and explicit redistribution rights/attribution.
- Claims use the existing v2 claim record, typed identity references,
  source statement or expert description, supported/strong confidence,
  non-disputed assertion, reviewer, actual verified/reviewed timestamps,
  freshness deadline and exact source IDs/evidence locators.
- Trend observations contain id (trend-prefixed), entity_id, optional
  region_id, metric, basis, unit, value, coverage, window_start, window_end,
  observed_at, expires_at, verified_at, reviewed_at, reviewer, review_status,
  source_ids and evidence. Allowed metric/basis/unit triples are
  search_interest_index/search_interest/index (0–100);
  search_yoy_ratio/search_interest/ratio; reported_sales/reported_sales/count;
  observed_orders/observed_orders/count. Reported coverage must distinguish
  search interest from actual sales or orders.
- Use the existing developer CLI's read-only review-inventory command with
  --ledger reviewed-claims/<name>.json to receive canonical SHA256 maps of
  source, claim and trend records. An independently authorized editor
  inspects source identity/content, exact locators, rights, attribution,
  conflicting evidence, entity and scope. They add review_receipt:
  schema_version: 1, actual reviewer ID (reviewer-prefixed pseudonymous
  identifier), reviewed_at, sources/claims/trends exact hash maps, and
  checks array containing conflicts_resolved, locators_checked,
  redistribution_rights_checked, source_identity_checked in that order.
  The CLI never writes a receipt or approval; the compiler validates
  declaration/chronology/row hashes rather than proving human identity or truth.
  Any changed reviewed record requires a new acceptance. Receipt time must
  follow record review and source rights checks. Source disagreements
  require genuine editorial resolution, not a machine-generated approval.

All typed food/value references already exist in the approved identity
registry. No food alias, classification or identity is inferred from the
ledger. Region IDs are exact editorial place-prefixed identifiers matched
against the verified destination route. The existing route resolver generates
place:<market>:<subdivision-or-_>:<canonical-city-slug> for a confirmed city
with the correct time zone (e.g. place:au:nsw:sydney). The application must
not invent ancestry or guess a translated city, and unrecognized or
contradictory source locality remains unknown. Regions/months are OR within dimensions,
year/conditions are AND. Different groups use separate claims. Unknown
location does not match regional evidence. The compiler limits raw bytes,
ledger and record inventory, evidence links, scope expansion and the final
database under the unchanged 8 MiB cap; it rejects rights failures,
dangling identities, reordered chronology, unrelated supersession,
or inconsistent derived projections.

The existing check/sync/build-db workflow remains the one compiler. An
external v3 preview validates projection but cannot assert trusted reviewed
evidence. Only a compatible verified installed package can serve it.
FoodRepository.claims(subject=..., market=..., as_of=..., limit=24),
context_claims(market, as_of, month=..., year=..., region_ids=...),
and trends(market, as_of, region_id=...) provide bounded evidence records.
P3 condition/exception evaluation remains independent of candidate selection.
Typical food profiles are not venue menu or dietary guarantees. All three
queries return empty for current v2. Tests use fictional acceptance fixtures;
no production promotion is implied.

## Regional candidates

The fourteen market evidence ledgers under
`editorial/food-authoring/regional-candidates/` retain source records, exact name locators,
scoped draft claims and any additional editorial place identities. The matching
`editorial/food-authoring/legacy/drafts/regional-expansion-*.json` files project only short observed
food names (including shared identities and explicit aliases). Run `python3 tools/food_knowledge.py check`, then `sync --write` if needed,
to regenerate the names-only lookup; do not hand-edit its output. Missing language labels remain absent rather than
becoming invented translations. On resolve, an available fallback label is
reported separately with its actual locale.

Build a fresh merged authoring workspace:

```sh
python3 tools/food_knowledge.py build-draft \
  --out /tmp/food-region-candidate-review --as-of 2027-01-01T03:00:00Z
python3 tools/validate_food_knowledge.py \
  --corpus /tmp/food-region-candidate-review --as-of 2027-01-01T03:00:00Z
```

This merges validated source and claim records with the existing imported
quarantine corpus and checks that every admitted label exists on the exact
entity ID. Page-level reference-only evidence is summarized as original,
scoped statements. Open-data catalogue license metadata without acquired
record content cannot support a claim or a lexical record. No source body,
image, recipe, private data, review attestation or fabricated content hash
is shipped. The output remains quarantine: running validation with
`--publish` must reject it. This adds no reviewed corpus, restaurant
ingredient evidence or new v2 search identity.

The following coverage snapshot distinguishes packaged v2 search picks and
typical recipe examples from newly admitted names-only IDs and draft factual
claims. The first two columns are the historical baseline before the deeper three-market
profile tranche; both earlier lexical candidate waves left them unchanged.
Some existing IDs gained source locators or exact source-language labels, but
are not counted as new IDs. The shared Taiwan/US dolphinfish identity is counted
once under Taiwan.

| Market | Existing v2 picks | Typical profiles | New names-only IDs | New draft claims |
| --- | ---: | ---: | ---: | ---: |
| JP | 11 | 11 | 6 | 32 |
| US | 34 | 34 | 8 | 10 |
| KR | 41 | 41 | 14 | 20 |
| TW | 34 | 34 | 12 | 17 |
| HK | 9 | 8 | 3 | 9 |
| SG | 8 | 8 | 6 | 8 |
| TH | 8 | 8 | 8 | 8 |
| CN | 8 | 7 | 5 | 8 |
| FR | 8 | 8 | 5 | 6 |
| GB | 8 | 8 | 8 | 8 |
| IT | 8 | 7 | 7 | 7 |
| ES | 7 | 7 | 8 | 8 |
| CA | 7 | 6 | 8 | 8 |
| AU | 8 | 6 | 8 | 8 |

This is incremental coverage, not a complete cuisine catalogue. All fourteen
markets still need reviewed regional identities, ingredient and technique
decomposition, variant boundaries, alternate local names, translations,
seasonal/freshness evidence and claim rights verification. Market picks and
typical profiles remain the existing small search/examples layer. In
particular, missing profiles for existing picks and additional city/regional
coverage require independent authoring rather than automatic promotion from
these ledgers.

To move an individual candidate into a factual release, an authorized editor
must inspect the cited source and locator, acquire exact content through a
permitted source, confirm redistribution scope and attribution, resolve
semantic conflicts and variants, validate each translated label independently,
and record the actual verification/review timestamps, reviewer and freshness
deadline. Keep uncertain or reference-only material in quarantine, do not
promote a market association into a venue fact or infer dietary safety, and
run the publish validator against a separately reviewed corpus. Publication
then follows the compatible immutable release/manifest contract in
[Food knowledge releases](../architecture/food-knowledge-releases.md), not the
local canary compiler or the draft merge tool.

## Parallel learning and lexical projection

Six independently scoped US/KR/TW source-backed learning shards live in
the `editorial/food-authoring/parallel-learning` directory. The optional KR menu-label
shard links eight exact missing display-label examples to an acquired
first-party KFPI workbook (its actual SHA-256 and cell locators are
recorded; the raw workbook and descriptions are not included). The
developer-only row/index reconciliation is in
`editorial/food-authoring/references/kr-menu-800.json`, not a runtime fact asset.

Run the aggregate authoring gate, then explicitly sync any reviewed projection changes:

    python3 tools/food_knowledge.py check
    python3 tools/food_knowledge.py sync --write

The lexical-projection.json manifest pins the prior names-only digest,
all declared shard byte hashes, exact selected lexical-row hashes and
explicit held names. A missing, changed or ambiguous selection fails
closed. The compiler preserves established labels; it only projects
selected additions and never promotes mapped identities or claims.
The existing regional candidate builder also includes the frozen shard
entities and claims, canonicalizes exact repeated source references with
the same evidence group, and keeps the full quarantine review boundary.
Do not edit the generated food.db, duplicate the shards into editable
topic files, or treat the proposed mapping queue as owner approval.

The initial parallel learning snapshot records 70 proposed core mappings,
107 acquired/reference source rows, 76 draft entities (including place
references), 165 draft structured claims and 122 lexical evidence rows.
Nine repeated source references share prior evidence groups and are
deduplicated in the merged corpus; there are no duplicate claim triples.
71 selected lexical rows add 34 distinct names-only IDs and enrich 16
existing IDs; 10 lexical rows remain on hold. The 70 mapping proposals
remain unapproved and independent of these lexical counts. The existing search vocabulary, typical examples and approved crosswalk are preserved; the SQLite projection merges only approved exact-same identities.
The old Japanese-oriented topic drafts remain a useful source of exact
legacy IDs and search labels, not reviewed foreign-market cultural claims.

### Source-attributed example projection

The four priority-market depth shards can carry `reference_examples`. Their
full claims and proposed mappings stay draft. An explicit `reference_rows`
selection pins individual example-row hashes separately from lexical
admission. The compiler requires a known exact identity, a language-tagged
source name with no normalized or folded cross-canonical collision, local
source IDs, source locators, and checked rights metadata. Select only
independently authored, limited factual observations; exclude unsupported or
restricted text, copied recipes, quantities, venue data and safety claims.
The selected factual summaries are independently authored and keep source links;
`reference_only` is not a redistribution grant for source content. No full source corpus is installed.

The installed SQLite release stores these bounded examples by canonical ID;
`food resolve --reference-examples` reads only the matching identity and
explicit market. Its exact typed reference ID or original attested label is
required: a broad synonym cannot activate an example. No flag means no
example lookup or output. Preview artifacts cannot authorize examples.
This is a separate `draft_reference` scope, unreviewed and requiring a menu
check; it does not change core/profile, ranking, dietary or translation
policy. See [identity corrections](food-identity-corrections.md) for the
specific Korean/Japanese clam soup distinction.

## Migrating earlier records

Keep the original release. Validate its manifest, checksums and references
with `tools/validate_food_knowledge.py` before loading it. Readers accept
version 1 and convert validated records in memory. To persist a new release,
use the build command above with a fresh output directory and release name.
Review status, rights and claim locators survive conversion. Publication
still requires the existing review gate.

A version 1 context defaults to JP. Its preferences and nested case contexts
are upgraded too. Directions use `search_terms` in place of `search_terms_ja`.
Rebuild old plans before evaluation. The policy version and corpus digest
protect the new plan against stale decisions. A local memory read does not
rewrite a file. The next user-authorized write stores version 2.

The canonical core source uses `food-v2.schema.json` and a separate revision
counter. The Worker receives only a thin generated ID/count projection. Never send an editorial
corpus, a case, meal context, or preference record to the release endpoint.

## Record definitions

Objects reject unknown fields. Major version is `schema_version: 2`; new
schema versions need a migration and tests. IDs are stable namespaced ASCII
strings (e.g. `dish_variant:example-clear-broth`). Labels and aliases use language tags such as
`fr`, `th` or `zh-TW`. Omit missing translations or preserve null labels and
empty alias lists. Alias collision/disambiguation search is a
later retrieval concern, not solved by a shape validator.

### Entity

An entity describes a concept, not a recommendation. Kinds distinguish dish
family/variant, ingredient/variant/cut, technique/preparation, seasoning/stock/
sauce, sensory descriptor, place, tradition/occasion, venue format, service
style, beverage/pairing and legacy contextual concepts. `classification_candidates`
must be empty before publication. `legacy` retains raw attributes, source
hash and locators; it is not a factual property of the food.

### Source

Record the actual publisher/title/URL, language, acquisition/publication date,
content hash, rights status/terms/check date/attribution and evidence lineage.
`kind` is official/venue/publication/inference/legacy, not an ordinal trust
score. Different sources copying the same origin share `evidence_group`.
Inference and legacy sources cannot support published factual claims.
Unknown source metadata stays null. A source timestamp is not the claim's
verification date. The tools never fetch URLs or determine legal rights.

### Claim

Required evidence fields:

| Field | Meaning |
| --- | --- |
| `source_ids`, `evidence` | References to registered sources, each with a locator/section; the two sets must agree |
| `verified_at` | Actual verification timestamp, null for unverified imports |
| `scope` | Region IDs, months, year if relevant, and structured intent conditions |
| `exceptions` | Explicit limits to the statement; empty means none recorded, not no exceptions possible |
| `freshness` | Layer and explicit `expires_at` and `next_review_at`, at least one nonnull before review |
| `confidence` | unknown/tentative/supported/strong; not a probability, review state or graph weight |

`review_status` is draft/reviewed/reference_only/quarantined/retired. Reviewed
claims require `reviewer`, `reviewed_at`, verification and deadline. Changing
these fields is an editor attestation; the validator cannot prove review
occurred. `assertion` documented/typical/possible/disputed is separate.
`basis` identifies source statement, expert description, recipe inference or
legacy import. Never use recipe inference to establish dietary safety.

Predicate controls value shape:

| Predicate | `value.kind` and content |
| --- | --- |
| variant_of, uses_ingredient, may_use_ingredient, uses_technique, associated_with_place, contrasts_with, substitutable_for, explained_by, contextual_affinity | `entity_ref`, target entity ID; qualifications belong in scope/exceptions |
| has_sensory_profile | `sensory`, independent dimensions plus aroma/texture IDs and temperature |
| seasonal_window | `season`, harvest/fishing/commercial/cultural months, regional offset, supply type; reviewed claims require a regional scope |
| has_service_parameters | `service`, booking window, duration, queue, last-order offset, breaks, closing days, party/children/accessibility policy; optional structured opening intervals support cross-midnight hours |
| has_price_structure | `price`, JPY range, meal period, per-person basis, tax, service/seat/otoshi fees, minimum spend, inclusions and premium |
| has_dietary_status | `dietary`, restriction type, ingredient, status, certifier and cross-contact uncertainty |
| legacy_relation | `entity_ref`, original relation retained in legacy metadata; unresolved semantics are not runtime rules |

Use decomposition claims to connect a dish to its stock, sauce and main
ingredient, then to a preparation/technique. Do not replace that structure
with "light". Ordinal sensory ranges are 0–4 (absent/low/moderate/high/dominant)
and ordered `[low, high]`; null/omission means unknown. `body` and `fat_coating`
are independent. These are perceived attributes, not nutrition measurements.
Temperature and texture are separate. Certification requires a named certifier;
no-pork is not halal, vegetarian is not necessarily vegan/no-alliums, and a
documented ingredient exclusion is not a cross-contact guarantee.

Scope conditions use JSON-pointer-like `intent_path`, an operator (eq/in/gte/
lte) and a scalar or string-list value. These are declarative content; F0–F1
stores/validates them but does not execute inference. Regional/recipe claims
never establish an individual venue's current hours, prices or ingredients.

### Freshness and conflicts

- **Static:** review annually or after a correction. A verification deadline
  is mandatory before reviewed status, not fabricated during legacy import.
- **Slow-changing:** recheck seasonal/year-specific announcements; record
  geography, season type and scope. A regional offset is an attributed value,
  not a generic national rule. Forecasts remain distinct from climate averages.
- **Real-time:** target-specific observations, not timeless cuisine knowledge.
  Existing runtime HTTP TTLs remain unchanged. Recheck before booking.

`domain.food.claim_readiness` returns `evidence_current` or `unverified` plus
reason codes, including expired/future/missing verification, missing source,
unknown confidence, conflict and forbidden safety inference. "Current" means
the evidence gates pass; it does not mean objectively true or safe. Corpus
validation reports stale claims; publication rejects them. Incomparable or
conflicting claims stay separate and flagged/disputed until human review.

### Explanations and cases

`explanation` records have entity/claim links, language, review status and
definition/structure/mechanisms/variants/contrasts/misunderstandings/exceptions
sections. This F0 representation uses JSONL instead of Markdown front matter
so authors can submit one validated format. It does not generate prose.

`case` records must be synthetic and include utterance, structured context,
relevant claims, acceptable entities, forbidden deductions, correction and
split (authoring/held_out). Host parses utterances; engine never does. Keep
held-out cases in the private evaluation corpus, not a published retrieval
release. The host's full 120 cases are still outstanding.

### Context, directions and private preferences

Context carries a two-letter destination `market`, an IANA `timezone`,
one of six meal periods and explicit unknown values. Only Japan accepts
the yen budget and runs dated seat checks. Elsewhere the destination
directory receives an undated search and availability stays unconfirmed.
It carries structured budget, party, travel/wait limits, recent/rejected food
IDs and restrictions. Optional craving/occasion/member IDs, departure deadline
and attributed weather are supported. `restriction:no_alcohol` covers
abstention and driving. A direction supplies entity/claim IDs,
intent paths, unknowns and local `search_terms`.

Preference records include member, target, direction, strength, hard/soft,
meal/trip/persistent scope, explicit/inferred source, evidence turn and dates.
Meal/trip events require expiry. Inference cannot create a hard or persistent
rule. `food preference` stores them; persistent taste needs `--agreed`.

## Legacy migration behavior

Importer preserves all nodes and edge occurrences. Exact triples coalesce;
different weights or notes are reported and quarantined, never averaged.
All weights remain legacy metadata, never confidence or sensory strength.
Each source file is hashed; every edge/node retains its original locator.
Companion Markdown and graph meta/inference instructions become quarantined
fragments, not facts or system instructions. Content is never executed.

Only narrow relation mappings are attempted; original relation is retained.
Ambiguous dish/variant classification stays unresolved, including venue/service/
beverage concepts embedded in legacy dishes. Rule edges (avoid_when,
not_available_at, booking_rule, reserve_next_day) are quarantined. Other edges
are reference-only. Missing source dates/rights/confidence are not invented.
The two host copies are imported separately; byte-identical sources produce
the same stable IDs and records, not two independent supporting sources.

Importer outputs `entities.jsonl`, `claims.jsonl`, `sources.jsonl`,
`legacy-fragments.jsonl`, `manifest.json` and `import-report.json`. The report
contains relation counts, duplicate locations, conflicting variants, ID map,
classification candidates and input hashes. Validation checks checksums,
duplicate IDs/claims and dangling references. Publication has separate gates.

Limits: 16 MiB/file, 64 MiB/corpus, 256 KiB/record, 20,000 records. No input
symlinks, path traversal or overwrite. Duplicate JSON keys, non-finite numbers,
unknown fields, unsupported major versions and invalid timestamps fail. The
built-in schema interpreter intentionally supports only the committed schema
keywords; adding a keyword requires implementing/testing it first.

## Verification and remaining work

The legacy import yields 202 entities and 680 claims from 756 edges, with 76
duplicate occurrences and 37 quarantined rule claims. The 13 draft
topics add 2,987 entities and 2,944 claims. None of it is publishable: evidence,
rights and culinary review are outstanding.

Run focused authoring tests first, then the required suite:

```sh
python3 -m unittest discover -s tests -p test_food_knowledge.py -v
python3 -m unittest discover -s tests -v
git diff --check
```

Next: source and review P0 records, have native speakers check the drafted
names, and author the 120 cases. Never describe the imported or drafted corpus
as verified knowledge.

## The food graph

The legacy topology and prose are authoritative inputs under `editorial/food-authoring/legacy/`, retained for draft evidence and compact Japan topic lookup. The host follows `references/food-guide.md` and asks the database-backed `food guide --area 福岡 --topic 宵夜`. The installed package never carries the legacy JSON/Markdown as duplicate culinary data. The SQLite guide reads its own context, not the whole source graph.

### Trends in Japan

`python3 tools/learn_food_trends.py` writes `editorial/food-authoring/context/food-trends-jp.json` in about two minutes. A dish is
adopted when restaurant searches (the monthly Hot Pepper Gourmet report) are at least 1.5 times those of a year ago
and either the readers of its Japanese Wikipedia article grew by 1.2 times or more, corrected for the whole site, or
the searches were that high in two of the last four reports. Its weekly Google searches in Japan must also reach 60%
of the best quarter of the year. This check is skipped when Google refuses or has too few searches. `waiting` holds the other dishes with high searches. The program does not use them. A trend adds one direction and
never removes a usual one. The file expires after 45 days. The data covers Japan as a whole, not one city.

The learning Worker dispatches `.github/workflows/food-trends.yml` on Wednesdays. The runner validates
each successful market and posts it to D1 through the authenticated Worker. Muse and daily learning
read `GET /trends/{market}` at most once a day per cache. Feeds expire after 45 days.

### Trends in Taiwan, Korea and the US

`python3 tools/learn_market_trends.py TW` (or `KR`, `US`) writes `food-trends-tw.json`. It reads the weekly Google
Trends numbers in the food category for each dish in `src/tabetai/knowledge/food-watch.json`. A dish is adopted when the last 13 weeks are at least 1.5 times the
same weeks of a year ago, the last five weeks are too, so is an earlier part, and
the last five weeks reach 60% of the best quarter of the year. In December 2026 Dubai chocolate was at four times last
year but at a fifth of its spring peak, so it is no trend. So a winter dish, one loud week and
a fading fad stay out. The run also prints dishes among the rising food searches that are not listed
(`NEW?`). The program does not use them, because some are home cooking: add a restaurant dish to `food-watch.json` with
the wishes it suits, and the `names` that shops and menus use. Those names also decide whether a place serves the dish.
Korea is counted by the public Naver DataLab page instead, without a key, and by Google when that page fails. The tool
sends about 35 requests a week with pauses. List every spelling and
former name of a Korean dish under `searched`: 두쫀쿠 alone looked like a new craze, and with its old name it was at 1% of
its peak. Give each watched dish that the canonical lexical authority lacks a
`labels` entry with `en`, `zh-TW` and `zh-CN`: a reader in Taipei cannot read 훠궈. Every request carries 마라탕, so that all dishes share one scale. The growth
of a dish is divided by the middle growth of all listed dishes, because people search Naver for food less than before:
0.78 in December 2026, while Google showed no fall.
A word with too few searches in Google's food category is counted over all searches. Google is the only source. A run
that is refused changes nothing. Someone with a food restriction or a disliked food gets no trend here, because
nobody has checked what these dishes contain. The same weekly workflow runs all markets, and one that fails does not
stop the others.

### Node types

| Type | Count | Examples |
|---|---|---|
| region / city | 9 / 26 | Kansai, Kyoto, Ginza→Tokyo |
| dish | 74 | oden, shabu-shabu, tonkotsu ramen, takoyaki |
| ingredient | 30 | snow crab, matsutake, Amaou strawberry, Shine Muscat |
| season / weather | 4 / 7 | winter, cold (<10°C), hot (>25°C), rain, dry 乾燥， humid 潮濕 |
| meal_time / service | 6 / 5 | 早上/中午/下午/晚上/宵夜/深夜； counter 板前， walk-in-only 現場排 |
| festival | 14 | cherry blossom, fireworks, foliage, New Year, Golden Week |
| theme_park | 10 | Tokyo Disney Resort, USJ, Fuji-Q, Huis Ten Bosch |
| context | 14 | solo, date, family/kids, late night, after theme park |
| taste | 3 | light 清淡 / medium / rich 油膩 |

### Edge types (relations)

`in_region`, `specialty_of` (dish→place), `from_region` (ingredient→place),
`in_season`, `suits_weather`, `suits_context`, `has_taste`, `made_with`,
`festival_food`, `occurs_in`, `book_early`, `near_city` (park→city),
`nearby_food` (park→dish), `leads_to` (park→after-park context),
`lighter_alternative`, `avoid_when` (prune rule), `similar_to`,
`suits_meal_time`, `not_available_at` (prune: no 板前 at 宵夜）,
`reserve_next_day`, `booking_rule` (walk-in-only = never promise).
Edges carry a `weight` (0–1) and sometimes a human `note`.

### Adding to it

Add knowledge as nodes/edges, not paragraphs: a new local dish =
one dish node + `specialty_of` + `has_taste` + season/weather/context
edges. Keep authoritative `legacy/FOOD-KNOWLEDGE.md` for the prose detail behind an edge
(hours, last order, ramen schools, crab varieties, fruit seasons).
Festival dates shift yearly — the graph stores months only; verify the
specific year's dates before stating them.

### Regional vocabulary and branch menu observations

Revision 3 adds 16 food and eight drink search concepts in each of Taiwan,
the US and Korea. English, Traditional Chinese and Korean names resolve to
the same ID. Use the destination's search term even if the display language
differs. These are discovery terms. They do not establish origin, ingredients,
allergen absence or a restaurant's current inventory.

Examples for the staged CLI:

```sh
python3 bin/tabelog.py food guide --area 台中 --topic 飲品 --language zh-TW
python3 bin/tabelog.py food resolve --market US --term 水牛城雞翅
python3 bin/tabelog.py food guide --area 서울 --topic 음료 --language zh-TW
```

For regional terminology, consult [Taiwan Tourism](https://eng.taiwan.net.tw/m1.aspx?sNo=0024013),
[Visit the USA](https://www.visittheusa.com/trip/low-slow-delicious-regional-guide-to-u-s-barbecue-styles/),
and the Korea Tourism Organization's [street food](https://english.visitkorea.or.kr/svc/contents/contentsView.do?menuSn=205&vcontsId=140730)
and [drinks](https://english.visitkorea.or.kr/svc/contents/infoBscView.do?menuSn=206&vcontsId=140731)
guides. These references are starting points for editorial review.

For an observed menu in `providers/menu_evidence.py`, check the exact store,
market, place ID, name and dish. Preserve the source URL, scope and actual
observation date. The first batch expires after 90 days. Keep future batches
on their own dates. Never extend the whole batch when reviewing one entry.
Distinguish a named item, selectable option, section, delivery listing and
brand menu. A brand menu alone cannot promote an individual branch. Never
construct menu rows, prices or dietary guarantees from a section heading.

Restaurant pages in `OFFICIAL_LAYOUTS` can be read again with
`python3 tools/check_official_menus.py --live`. Add a page only after its layout
returns the cited title. The parser accepts schema.org menus anywhere, and
the other layouts only for these known pages. The tool never renews a date.

Give each entity a `zh-CN` label and simplified aliases beside the Traditional
ones. Naver serves Simplified Chinese menus to Taiwanese readers. A test
checks both scripts. A new alcoholic drink also needs both scripts in
`domain/food_policy.py`, or the no-alcohol rule misses it.

### Regional recipe examples

`editorial/food-authoring/crosswalk.json` maps each public search identity to the older name list. It is the sole editable map; its approved relationships are projected into SQLite. The user approved it on 2026-12-29.
`old` is `same`, `narrower`, `broader` or `related`, seen from the older entry. `different` names lookalikes that
must never be merged. A shared name or ID is not proof: `dakgalbi` in the older list is the cheese version.
The graph audit and SQLite compiler read the approved map. Review a changed entry before regenerating projections.

The canonical `context/food-situations.json` (projected into SQLite) lists typical dishes for a wish (late at night, with children, a date) in
every country but Japan. A wish that no listed dish suits is left out. Best comes first, except that a dish of the user's city leads. Use only
that market's `picks`. Some picks have no example profile; missing or example-only coverage cannot establish dietary exclusions. A list describes dishes,
never a restaurant. It ships with the program, so the Worker contract stays the same.

The canonical `profiles.json` projects origin recipe rows into SQLite by the public core ID.
Use `food resolve --market KR --term 甜米露` or
`food guide --market US --topic 風味：煙香`. Topic prefixes include
`食材`, `製法`, `風味` and the field names `ingredients`, `method`, `flavor`.
Search the Traditional Chinese field text. The recipe language stays explicit
when the name or local search term is in another language.

The original 193 examples are editorial drafts. The 2027-01-01 depth
tranche adds nine independent examples (US +4, KR +3, TW +2), corrects
the existing milkfish soup example, and adds source-grounded city/locality
picks. There are now 202 examples; US, KR and TW have 38, 44 and 36
picks/profiles. All remain search/discovery examples, not reviewed facts.
Every new or corrected example has explicit example-only check scope,
an exact canonical profile digest and source locators in its market's
regional evidence ledger. The builder rejects missing or mismatched
evidence. Restrictive queries exclude these examples even if a concern
is absent from their check list; non-restrictive guide and ingredient/method
queries can show them as unverified and requiring menu confirmation.

The next substantive identity expansion is documented in the
[unapproved food-depth review queue](food-depth-review-queue.md). It does not
change the approved core crosswalk.

A check is a possible concern
across variants. It only helps exclude suggestions. It cannot establish
presence, absence, cross-contact, medical suitability or religious certification.
Check the actual menu and preparation with the venue. Keep the source of a
restaurant item separate from this material. The profile file stays local to
the public client bundle and does not change the Worker vocabulary contract.

Examples of reference material for further review include
[Taiwanese braised pork rice](https://thewoksoflife.com/lu-rou-fan-taiwanese-braised-pork-rice-bowl/),
[three cup chicken](https://thewoksoflife.com/three-cup-chicken-san-bei-ji/),
[American pancakes](https://www.kingarthurbaking.com/recipes/simply-perfect-pancakes-recipe),
[Japchae](https://www.maangchi.com/recipe/japchae),
[Sweet Rice Punch](https://english.visitkorea.or.kr/svc/contents/contentsView.do?vcontsId=180000)
and [FDA allergen guidance](https://www.fda.gov/consumers/consumer-updates/have-food-allergies-read-label).
Coverage tests check the shape of every record. Individual recipes still
require source-by-source editorial review before promotion.

### Explicit provisional context admission (not review)

A small set of independently source-checked cultural observations can be
made available as **provisional, qualitative context**. This is a separate
read lane; it does not change editorial review status, create a receipt,
authorize a dietary assertion, enter a reviewed claim/trend table, or
modify a numerical ranking. No absence or missing data implies a penalty.
An official site alone is not proof of redistribution rights.

The optional authoring manifest key `provisional_claims` names an ordered,
explicit list of `provisional-claims/<market>.json` files. Each ledger is
an object with `schema_version: 1`, `status: "provisional"`, an exact market,
and `claims` (an array of admissions). Each admission binds:

- `claim_id` and `claim_sha256` (canonical authored claim row);
- `source_sha256` (exact canonical authored source rows, keyed by source ID;
  these are **row** hashes, not website document hashes);
- `checked_at` and `valid_until`, timezone-qualified timestamps, maximum
  admission lifetime 366 days and no extension beyond authored freshness;
- `rights`, one entry per source with `source_id`, `basis`
  (`open_license`, `public_domain` or `independent_factual_observation`),
  `terms_url` identical to the checked source policy, and a concise
  independently verified `evidence` explanation.

An admission is a developer/editor declaration of evidence and rights;
the compiler validates exact declared bytes and provenance, not the truth
of a website or legal permission itself. Review the source's actual
terms and locator independently before creating it. Do not copy protected
prose, source images, recipe/menu text, datasets or snapshots without
an applicable license, and do not treat a source marked reference-only as
a license. A source record may remain reference-only where the admitted
output is only an independently authored factual observation. Do not
invent a content hash or rewrite a draft as reviewed.

Only a static (or slow-changing seasonal) source-statement, non-disputed draft with a bounded exact region
and an existing approved dish or ingredient subject is eligible. Beverage and
trend observations remain outside this contextual rollout. Supported predicates
are `contextual_affinity`, `seasonal_window` and
`associated_with_place`. Context/occasion/place object IDs are scoped
context keys only, never added to the lexical identity registry. Weather
and seasonal contexts need explicit authored conditions/months, and an
occasion requires exact user intent or independently dated calendar
evidence. A regional association is not an origin or availability
guarantee for any particular restaurant.

`food.db` remains a single immutable artifact with an optional
`provisional_context:<market>` context row, up to 64 admitted observations
per market and the existing payload/DB size bounds. Both physical schema
2 and 3 support this optional partition. A schema-2 release does **not**
contain reviewed claim evidence; schema-3 still requires real reviewed
records and exact receipts. The compiler re-derives each projected row
and validates its exact provenance. The preview reader independently
validates the partition but exposes no provisional or reviewed facts
from external snapshots; the installed pinned artifact alone enables
`FoodRepository.provisional_context_claims(...)`. Existing generic context,
reviewed claim, and trend reads do not expose these rows.

To revoke or correct an observation, remove its explicit admission (or
author a corrected row and new exact admission), increment the authored
artifact sequence and rebuild/check all generated assets with
`python tools/food_knowledge.py`. An expired admission never reaches a
context response. Keep the ordinary recommendation rollback path available,
and test both schemas, provenance mismatch, scope mismatch, expired
admission, untrusted preview and source withdrawal. Do not promise
reviewed status, availability, safety, or superiority over a search engine.
