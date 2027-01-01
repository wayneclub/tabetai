# Public menu learning

The learning Worker owns scheduled dispatch. The Python runner reads the same catalog adapters as the CLI. D1 stores public branch evidence and daily reports. The personal food history never enters this pipeline.

|UTC|Job|
|---|---|
|01:37 daily|Run platform probes and a fixed market panel, then recheck evidence gaps|
|03:37 daily|Retry missing reports or evaluations|
|06:23 daily|Verify restaurant directory links|
|05:41 Wednesday|Validate and replace each successful D1 trend feed|

## Evidence and identity

The panel covers search and recommendation separately for 27 queries across the 14 bundled food markets (54 cases). It disables the published overlay. A missing observation is keyed by market, provider, branch ID and query. IDs from recommendation summaries come from the nested place. Up to 40 distinct branches are selected by position, repeated gaps, existing evidence and discovery signals. This is a branch budget, not a network request count. Half of the budget is selected round-robin from healthy candidates in JP, US, KR and TW; the remainder follows the existing evidence and gap scores.

The local knowledge index links the original topology, multilingual catalog, V2 vocabulary and typical recipes. Weekly JP, TW, KR and US data are read using the existing freshness and validation rules. Unresolved terms are included in the private evaluation record. Graph edges, trends, categories and recipes cannot confirm a dish.

Automatic evidence comes from Naver and Kakao menu panels, Google Maps branch websites and supported catalog menu readers, with branch ID and canonical URL checks. The runner skips readers without verifiable evidence. Do not use a rating, a review, an option or a plain drink to assert an exact menu variant. A failed or incomplete read does not count as a removed item. An explicitly denied or unavailable dish and a flavored snack named after a dish cannot promote that dish. Existing evidence expires after seven days; only positive title observations refresh it. A lease advertises its exact panel cases; the Python runner also supports the previous 46-case lease protocol during rollout. Unknown case sets stop rather than submitting an incompatible report.

## Promotion and recovery

The Python client replays the same ordered branch IDs with and without proposed observations. The Worker checks an independent title pattern, the original report, per-market counts and agreement with that replay. One improvement and no losses on a complete panel are required to add evidence. A missing confirmed dish withdraws the affected observations and blocks additions for that cycle. Other observations remain in place. The Worker supports that withdrawal contract, but the current runner does not infer removals from rereads: the saved entry carries the branch, term, title and date, not the source/channel that supplied the original observation. The runner would need same-branch, same-source/channel provenance and a verified complete current scope to report a missing title; loaded or empty results alone are not that proof. Until then, old entries expire after seven days unless positively reconfirmed. The decision concerns exact menu coverage only. It cannot measure satisfaction or change rankings.

The public GET /menus endpoint serves one bounded release. The CLI sends no search terms or IDs, caches the response for two minutes and falls back to bundled data on failure. GET /learning exposes paired totals and GET /health exposes daily probe health. Detailed reports, the planned study and the withdrawal simulation require the runner secret. POST /simulate-withdrawal evaluates one missing item against the current panel without writing a revision. Revisions are append-only within the 90-day retention window. An expected revision and unique day prevent concurrent publication.

## Knowledge V3 public views

`GET /v3/knowledge` exposes bundled knowledge counts, feed paths and the latest aggregate coverage scan. `GET /v3/recipes` serves typical recipe examples, not restaurant-specific ingredient or dietary guarantees. `GET /v3/index/{market}/{area}` joins the approved public directory and active index grants for a canonical public area; revoked, disabled or unverified links do not become branch evidence. Linked platform URLs share an identity only where the reviewed branch mapping establishes it. CLI name lookups and eligible recommendation results consume these links by exact matching, falling back to live results when the index is missing, invalid or late. A result without a matching link is not assigned an inferred branch ID.

The authenticated `POST /v3/scan` records bounded counts of platform coverage, menu reader outcomes, recognized food identifiers and city coverage. A city read failure is omitted (unknown); an observed empty city is reported as zero. The scanner does not persist raw restaurant responses or create unreviewed food entities. Optional menuDetails records source-observed text, advertised-complete categories, partial, image-only, link-only, hints-only, empty or failed reads with item, photo and link counts. Source-row, priced, categorized, described, noted and variant-row counts measure structured field coverage without storing the raw full menus. This records source scope rather than claiming a restaurant serves only those items. Older Workers retain the legacy aggregates only. New food entities and broader link coverage remain separate evidence-driven work; the panel and scan are not a guarantee that every platform or area has results.

## Verification

Run node infra/learn/check.mjs and python3 tools/run_tests.py test_menu_release.py test_daily_learning.py. Apply schema.sql to the configured D1 binding before deployment. Keep the Python panel, manifest.json and Worker patterns aligned. The prior lease protocol remains supported during a main-first rollout. Apply the configured schema locally and deploy the Worker before expecting the expanded panel or menuDetails to be served. The application release workflow does not deploy a Worker. The scheduled runner needs LEARN_KEY and the Worker also needs APP_PKCS8 for scoped installation tokens.

Muse uses the learning Worker for all food updates. GET /v2/food serves the packaged vocabulary with an ETag.
GET /trends/{jp,tw,kr,us} serves unexpired D1 feeds. Authenticated POST /trends updates one market and
rejects invalid data. Older dates cannot replace newer data. GET /menus serves verified branch titles.
The topology and lexical catalog remain local references for discovery.

## On-demand Muse menu review

The host prepares only the selected restaurant's explicitly requested menu. Native document text and published structured rows are preferred; otherwise a bounded, deduplicated set of raster pages is read by the existing Muse host. No separate OCR package, model, runtime or paid service is installed. Review output remains source-linked and local; missing pages and uncertain fields stay explicit. The normal Learning Worker never requests image review or publishes its results automatically.
