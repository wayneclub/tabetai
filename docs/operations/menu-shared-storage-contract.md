# Shared menu snapshot contract and capacity replay

**Status: offline developer experiment only; do not enable shared storage.**
The prototype under `infra/pool/experimental/` uses Node's built-in SQLite
and an in-memory immutable object adapter. It is not an HTTP Worker, an
installed host feature, a migration, or a real D1/R2 integration. No network,
real menu records, provider credentials, customer data, model calls or actual
cloud operations enter the experiment. It follows the separate
[translation eligibility replay](menu-translation-eligibility.md), which
found no demonstrated real shared menu/derived-text grants in this
installation. Read the existing [directory storage review](../../infra/pool/rights.md):
directory/link grants do not cover menus or prices.

## Run locally

Use a Node version with built-in `node:sqlite` (verified on Node v26).

```sh
node --test infra/pool/experimental/menu-contract.test.mjs
node infra/pool/experimental/check-menu-capacity.mjs
node infra/pool/experimental/benchmark-menu-contract.mjs
```

No arguments, real source data, endpoint or account are required. The
capacity replay generates fictional inputs and prints aggregate JSON.
The benchmark and checker block external fetch, and there is no network
transport in this module. Tests use synthetic scope URLs under `.invalid`.
Production Pool schemas, routes, bindings, readers and jobs are unchanged.

## Contract tested

- Exact market, branch URL, provider, source URL, channel, menu book, daypart
  and timezone identify one scope. Only synthetic grants with verified
  fictional branches, a monotonically increasing revision, UTC validity
  interval and explicit independent retention, display and derivative
  field/target-locale permissions are accepted. Missing, expired, revoked
  or mismatched grants deny access before object reads. Prices and source
  provenance are not derivative fields.
- Inventory evidence includes observed time and every page ID/digest.
  A complete publication accounts for all row/notes/explicit-empty page
  dispositions. Incomplete/failed refreshes never install new data or
  extend old freshness. A separately observed changed page inventory also
  demotes the previous head to an unconfirmed state before new publication.
  The older snapshot may be returned only as stale
  when the grant allows it; stale prices are never current observations.
- A bounded single-use lease fences grant revision, head revision,
  observation, inventory and validity. A more recent in-flight observation
  cannot be displaced by an older one. Same-observation conflicts,
  backward timestamps, partial or malformed data and failed storage
  validation do not activate a new head. An unchanged exact observation
  validates the existing object but does not reset its source timestamp.
- The immutable object key is partitioned by scope, grant, snapshot revision,
  lease and compressed hash. Canonical UTF-8 JSON and deterministic gzip
  level 6 are checked for exact size, digest, schema, scope, inventory and
  field coverage. Limits: 1,000 items, 30 pages, 2 MiB decoded, 256 KiB
  compressed, 64 KiB manifest, 120-second lease and 64 MiB/512-object
  local store. Unknown fields (including account, preference, raw image,
  booking and translation fields), URL/email text and unsafe references
  are rejected. The synthetic schema is not complete production menu
  coverage or a replacement for Muse's current private workflow.
- Write staging and read-back verification precede transactional pointer
  activation; compare-and-set plus renewed rights/lease checks fence
  superseded work. A successful replacement removes its exact owned old
  object where possible; a known failed unpublished object may be removed.
  Corrupt/unknown object paths never become cleanup targets. Reads recheck
  rights and the head after object access. An exact fresh conditional read
  verifies object integrity before returning `not_modified`; stale data
  never returns a fresh conditional success. Revocation tombstones suppress
  old reads even after a matching validator. A higher synthetic grant needs
  its own validated publication.
- A derivative request verifies its specified fields and target locale
  before object access. It does not create a localized derivative, export
  selected model fields or authorize passing other retained/displayed
  fields to another consumer. The read result is a scoped source snapshot.
  This prototype does not implement authenticated remote publishers or
  downstream derivative enforcement.
- Revocation gates reads immediately but the in-memory object is not
  physically removed by the tombstone itself. It remains bounded and
  unreachable through the contract, and a later validated replacement can
  remove the owned old object. Physical retention/withdrawal cleanup,
  durable orphan recovery, expiry sweeps, backup and coordinated deletion
  require separate implementation and rights review before real use.

## Measured local capacity

Each independently created cohort contains 16 exact channel scopes:
JP, US, KR and TW, two fictional branch IDs per market, dine-in and
pickup. Each scope publishes two complete revisions, retaining 16 bodies
after normal replacement. There are 32 repeated read samples per condition
on the largest current fixture in each cohort. Menu names and populated
descriptions vary across the authored rows, but these remain template-based
synthetic fixtures, not representative real-world menu distributions.

| Items per snapshot | Mean canonical decoded bytes | Mean actual gzip6 stored bytes | Stored byte range | Hypothetical gzip9 mean |
| ---: | ---: | ---: | ---: | ---: |
| 25 | 9,825 | 1,892 | 1,723–1,989 | 1,860 |
| 100 | 37,641 | 4,986 | 4,719–5,212 | 4,757 |
| 1,000 | 373,285 | 38,812 | 37,991–39,857 | 36,317 |

The actual codec remains gzip6. SQLite page-count allocation after both
revisions was 81,920 / 81,920 / 122,880 bytes, including table and index
pages. The empty schema occupied 32,768 bytes. Local SQLite B-tree payload was
41,136 / 42,618 / 69,322 bytes, versus 1,216 empty. Incremental payload
and allocated page growth are separate proxies. Linear projection from
these 16-scope fixtures, excluding fixed schema overhead, for one retained
snapshot per exact scope:

| Items per snapshot | 100k scopes gzip6 decimal GB | SQLite payload increase GB | SQLite allocated increase GB |
| ---: | ---: | ---: | ---: |
| 25 | 0.189 | 0.250 | 0.307 |
| 100 | 0.499 | 0.259 | 0.307 |
| 1,000 | 3.881 | 0.426 | 0.563 |

At one million scopes, these linear proxies are ten times larger, not a
capacity commitment. They omit replicas, retained historical versions,
object-store metadata, indexes beyond the fixture schema, concurrent
staging, cleanup/orphan growth, backup and service overhead. They are not
Cloudflare billable database or object bytes.

## Operation counts

Local SQL statement executions/rows returned are not D1 billed rows
scanned or requests. Object operations are counters in the in-memory
adapter. No cloud pricing or live latency is measured.

| Scenario | SQLite SELECT executions | Object GET | PUT | DELETE | Snapshot response bytes |
| --- | ---: | ---: | ---: | ---: | --- |
| Fresh read | 4 | 1 | 0 | 0 | full source snapshot |
| Fresh matching conditional read | 4 | 1 | 0 | 0 | 0 |
| Revoked/denied read | 1 | 0 | 0 | 0 | 0 |
| 32 complete publications incl lease starts | 608 | 32 | 32 | 16 | not a serve operation |
| Exact unchanged publication incl lease | 13 | 1 | 0 | 0 | not a serve operation |
| Revocation tombstone | 1 | 0 | 0 | 0 | not a serve operation |
| Higher grant gap read | 2 | 0 | 0 | 0 | 0 |
| Higher grant replacement incl lease | 19 | 1 | 1 | 1 | not a serve operation |
| Failed source check | 1 | 0 | 0 | 0 | not a serve operation |
| Partial publication incl lease | 10 | 0 | 0 | 0 | not a serve operation |
| Read after failed/partial check, stale disabled | 2 | 0 | 0 | 0 | 0 |

Fresh and conditional reads made zero SQLite row changes and zero object
writes/deletes. The local conditional JSON envelope still occupies bytes;
the content-body savings are not zero response traffic, a skipped metadata
query or a skipped object GET. The three cohorts each used the same
operation-counter paths. The 32 complete publications made 176 mutating
statement executions/row changes and the unchanged publication 4.
Conditional reads require full body validation; local timing is reported by the runner with no
latency assertion; it does not include provider reads, network, distributed
storage, authentication or any host model processing.

## Decision gate

Keep existing local per-user menu workflow and all current live provider
behavior. No verified real shared menu rights have been demonstrated.
This prototype supplies neither rights nor editorial/semantic approval.
A future separately authorized rollout needs verified source-/field-specific
retention and derivative/display grants, exact attribution and deletion
requirements, a representative eligible workload with meaningful residual
reuse, versioned D1/R2 publication/revocation and rollback tests including
actual network failure, authenticated operator/publisher boundaries,
audited retention and cleanup (including in-flight revocation), measured
incremental costs and latency, and zero wrong-branch, wrong-price, stale
or unlicensed reuse. Do not collect or transmit real source-derived keys,
hashes or telemetry in anticipation of that approval. Local proof is not a
production service or a reason to create new infrastructure.
