# Public menu learning

The learning Worker owns scheduled dispatch. The Python runner reads the same catalog adapters as the CLI. D1 stores aggregate daily reports, trend feeds and coverage counts. Shared restaurant/branch title evidence is withheld: the installation has no verified source-and-channel grant to retain or display those menu titles. Personal food history never enters this pipeline.

|UTC|Job|
|---|---|
|01:37 daily|Run platform probes and a fixed aggregate market panel|
|03:37 daily|Retry missing aggregate reports|
|06:23 daily|Verify restaurant directory links|
|05:41 Wednesday|Validate and replace each successful D1 trend feed|

## Evidence and identity

The panel covers search and recommendation separately for 27 queries across the 14 bundled food markets (54 cases). It disables the published overlay. The lease advertises its exact provider and case lists, empty title source list and `aggregate_only: true` contract. The runner must negotiate that contract before platform reads; it sends only counts and provider outcome enums. Old/unrecognized leases must not trigger title capture. An already in-flight client with the exact old title-source keys may submit a count report, but the Worker discards branch IDs, title strings and source digests rather than persisting them.

The local knowledge index links the original topology, multilingual catalog, search vocabulary and typical recipes. Weekly JP, TW, KR and US data are read using the existing freshness and validation rules. Graph edges, trends, categories, typical examples and aggregate coverage cannot confirm an individual dish or restaurant menu. On-demand selected-restaurant menu evidence stays source-linked and local.

## Shared title publication withheld

The previous title-panel evaluator remains an offline quality fixture only. Its title matches and independent replay were not a source-specific grant. No automatic branch-title recheck, title revision write, cross-user title overlay, learned source cache read or public release is active in the new source. An environment opt-in cannot supply rights. The authored directory's narrow outbound-link permission in [the directory storage review](../pool/rights.md) does not grant LEARN menu bodies, title extracts or marketplace branch membership.

For deployment compatibility, `GET /menus` returns an empty entries map with `scope: source_rights_unverified` and private/no-store; `GET /learning` preserves only historical release revision/day metadata, zero active entries and withheld status. `GET /health` exposes daily aggregate probe health. Authenticated `GET /report` selects only the allowed numeric/enum fields, not branch/title data, including for reports written before this gate; `GET /changes` returns an empty list. Study/evaluate/withdrawal/retry return a withheld decision without dispatch, title processing or writing a new revision. The caller retains ordinary live discovery and on-demand menu readers.

Existing D1 rows are **not** purged by this code. The preexisting scheduled expiry policy is unchanged; separately authorize a scoped historical-retention remediation after reviewing actual source grants, including old `menus`, `revisions`, `candidates`, title-bearing reports and `learning_release` entries. Do not export these raw records or restore an older Worker to make them visible again.

## Knowledge V3 public views

`GET /v3/knowledge` exposes the thin generated SQLite release metadata (core/market/profile counts and release digest), active feed paths and aggregate coverage scan. It does not serve a culinary recipe or vocabulary database.

The coverage runner may skip a duplicate only when today’s public aggregate has the exact current database semantic digest, scan contract, all expected areas and platforms, and no failed or partial observations. Older, incomplete, unknown or different-release scans are attempted normally. The authenticated `POST /v3/scan` validates that optional provenance marker against the generated release and records bounded counts of platform coverage, menu reader outcomes, recognized food identifiers and city coverage. A city read failure is omitted (unknown); an observed empty city is reported as zero. The scanner does not persist raw restaurant responses or create unreviewed food entities. Optional menuDetails records source-observed text, advertised-complete categories, partial, image-only, link-only, hints-only, empty or failed reads with item, photo and link counts. Source-row, priced, categorized, described, noted and variant-row counts measure structured field coverage without storing the raw full menus. This records source scope rather than claiming a restaurant serves only those items. Older Workers retain the legacy aggregates only. New food entities and broader link coverage remain separate evidence-driven work; the panel and scan are not a guarantee that every platform or area has results.

## Verification

Run `node infra/learn/check.mjs` and `python3 tools/run_tests.py test_menu_release.py test_daily_learning.py`. Use `schema.sql` for a new local fixture; the aggregate-only gate requires no additional columns or tables on an existing matching installation. Keep the Python panel and Worker manifest aligned. The application release workflow does not deploy a Worker. The scheduled runner needs LEARN_KEY and the Worker also needs APP_PKCS8 for scoped installation tokens; check only binding presence, not their values.

### Deployment preflight (operator authorization required)

1. Verify the remote main commit, actual deployed Worker version, the three configured D1 bindings and existing table schemas with read-only metadata queries. Record current public `/health` and `/v3/knowledge` responses, not title payloads. The source change is not a deployment receipt.
2. Verify the count-only lease, rights denial and old-response suppression against isolated fixtures, including the actual deployed client's contract. Before a separately authorized deployment, record the current D1 Time Travel bookmark and aggregate counts; do not export unlicensed title bodies. D1's [Time Travel](https://developers.cloudflare.com/d1/reference/time-travel/) recovery window depends on the plan. Code rollback does not roll back connected D1 resources.
3. Deploy the fail-closed Worker and matching aggregate-only runner together only when authorized, then check public health, metadata, empty title feed and aggregate report completion. Verify independently that the official-link Pool/Index directory and local food catalogue still function. No R2 binding, new D1 database, new remote knowledge artifact route or title grant is required.
4. If a replacement fails, prefer a corrected forward version or roll back to a version carrying the same deny gate. A pre-gate version would expose historical data again; do not use it as a normal rollback. No schema/data restore or historical purge is part of this deployment. Always confirm the final version and public statuses after propagation.

Muse uses the verified local SQLite database for food knowledge. The public SQLite release is inactive; the old culinary JSON endpoints are not served by the new source. `food_db_projection.mjs` is generated from the same authoring authority, not independently editable. `check_food_db_artifact.mjs` tests the exact database/manifest wire protocol locally; no artifact route is activated.
GET /trends/{jp,tw,kr,us} serves unexpired D1 feeds. Authenticated POST /trends updates one market and
rejects invalid data. Older dates cannot replace newer data. The historical /menus path is denial-only.
The topology and lexical catalog remain local references for discovery.

## On-demand Muse menu review

The host prepares only the selected restaurant's explicitly requested menu. Native document text and published structured rows are preferred; otherwise a bounded, deduplicated set of raster pages is read by the existing Muse host. No separate OCR package, model, runtime or paid service is installed. Review output remains source-linked and local; missing pages and uncertain fields stay explicit. The normal Learning Worker never requests image review or publishes its results automatically.
