# Public menu learning

The learning Worker owns scheduled dispatch. The Python runner reads the same catalog adapters as the CLI. D1 stores public branch evidence and daily reports. The personal food history never enters this pipeline.

|UTC|Job|
|---|---|
|01:37 daily|Run platform probes and a fixed market panel, then recheck evidence gaps|
|03:37 daily|Retry missing reports or evaluations|
|06:23 daily|Verify restaurant directory links|
|05:41 Wednesday|Validate and replace each successful D1 trend feed|

## Evidence and identity

The panel covers search and recommendation separately for 13 queries in TW, US, KR and CA. It disables the published overlay. A missing observation is keyed by market, provider, branch ID and query. IDs from recommendation summaries come from the nested place. Up to 40 distinct branches are selected by position, repeated gaps, existing evidence and discovery signals. This is a branch budget, not a network request count.

The local knowledge index links the original topology, multilingual catalog, V2 vocabulary and typical recipes. Weekly JP, TW, KR and US data are read using the existing freshness and validation rules. Unresolved terms are included in the private evaluation record. Graph edges, trends, categories and recipes cannot confirm a dish.

Automatic evidence currently comes from Naver and Kakao menu panels and Google Maps branch websites with branch identity checks. Do not use a rating, a review, an option or a plain drink to assert an exact menu variant. A failed read does not count as a removed item.

## Promotion and recovery

The Python client replays the same ordered branch IDs with and without proposed observations. The Worker checks an independent title pattern, the original report, per-market counts and agreement with that replay. One improvement and no losses on a complete panel are required to add evidence. A missing confirmed dish withdraws the affected observations and blocks additions for that cycle. Other observations remain in place. Entries expire after seven days. The decision concerns exact menu coverage only. It cannot measure satisfaction or change rankings.

The public GET /menus endpoint serves one bounded release. The CLI sends no search terms or IDs, caches the response for two minutes and falls back to bundled data on failure. GET /learning exposes paired totals and GET /health exposes daily probe health. Detailed reports, the planned study and the withdrawal simulation require the runner secret. POST /simulate-withdrawal evaluates one missing item against the current panel without writing a revision. Revisions are append-only within the 90-day retention window. An expected revision and unique day prevent concurrent publication.

## Verification

Run node infra/learn/check.mjs and python3 tools/run_tests.py test_menu_release.py test_daily_learning.py. Apply schema.sql to the configured D1 binding before deployment. Keep the Python panel, manifest.json and Worker patterns aligned. Deploy the Worker before enabling the workflow. The scheduled runner needs LEARN_KEY and the Worker also needs APP_PKCS8 for scoped installation tokens.

Muse uses the learning Worker for all food updates. GET /v2/food serves the packaged vocabulary with an ETag.
GET /trends/{jp,tw,kr,us} serves unexpired D1 feeds. Authenticated POST /trends updates one market and
rejects invalid data. Older dates cannot replace newer data. GET /menus serves verified branch titles.
The topology and lexical catalog remain local references for discovery.
