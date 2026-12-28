# V2 validation and rollback

Historical reproductions only. See the V2.1 validation entry in the documentation index for current results.

The historical public baseline was 89dbc57. Development was cc52b63 plus unpublished edits. The latter cannot be reconstructed from the SHA alone. These are observations, not fixes.

| ID | Reproduction and outcome |
|---|---|
| F1 | Different confirmation numbers at the same place and time collapsed on main across and within providers. Development retained cross-provider records only. |
| F2 | Development accepted matching phone and address with a one-degree latitude conflict as proven. |
| F3 | Development could report exact_available despite a wrong RID, absent checked_at or equal wall times at different offsets. Explicit expiry was rejected. |
| F4 | At 2027-01-15 02:00 UTC main rejected LA Jan 14 at 19:00. It accepted Mar 14 02:30 and Nov 7 01:30 without DST resolution. |
| F5 | Simulated v1 returned 200 after withdrawal until purge, then 204. No edge propagation measurement. |
| F6 | Explicit Tabelog consulted the index and Ikyu passed other catalogs to search. |
| F7 | Development slow mock with a 50 ms budget took about 52 ms optional and 251 ms required. |

Both versions recognized 긴자, 스시 and 초밥 but missed ぎんざ. Alias coverage remains open.

## Disposable checks

Run from repository root in Bash with Python, Node and project dependencies. Review the text specimens before copying. Dependency installation needs network access. The fixtures use ephemeral databases. Never point these at production.

~~~bash
repo=$PWD
d=$(mktemp -d)
cp -R docs/development/v2-examples/. "$d/"
cp docs/architecture/v2-api.md "$d/design/api.md"
cd "$d" || exit 1
for f in design/*.txt checks/*.txt; do mv "$f" "${f%.txt}"; done
python3 -m venv .venv
.venv/bin/pip install jsonschema openapi-spec-validator
.venv/bin/python -B design/verify.py
.venv/bin/python -B checks/extra.py
npm install --no-save --prefix "$d" wrangler@4.177.0
WRANGLER_SEND_METRICS=false node checks/stress.cjs
export PYTHONPATH="$repo/src:$repo/tests"
python3 -B checks/flows.py
python3 -B checks/zones.py
node checks/stale.mjs "$repo/infra/index/worker.mjs"
~~~

Only in a compatible development checkout with test_opentable_connector run `python3 -B checks/flows.py dev` and `python3 -B checks/sessioncheck.py` with that checkout's PYTHONPATH. Probes print observations. Inspect output even on successful exit.

## Design results and limits

Eleven contract checks and six additional checks passed in the original isolated review. Local emulation does not establish production performance.

- D1. Named draft binds were converted to numbered parameters. One winner in 24 lease attempts. Interrupted publication preserved generation two. Use explicit ordered bindings and bounded writes in implementation.
- D2. With 50,001 synthetic aliases the exact lookup fell from 50,008 rows read to nine using v2_lookup. Guard at 100 for this fixture. Measure collisions, misses, batches and reverse lookups separately.
- D3. Filtering area before limit found the twentieth namesake. Read eleven for truncation detection. Parent areas and radius remain open.
- D4. Future aliases, old policies and active member mutations were rejected. Revocation emptied simulated reads. Verify generation digest, immutable evidence, scope version, earliest cross-page expiry and edge withdrawal separately.
- D5. Reject blank names, empty ambiguity and empty fresh pools. Validate price bounds and temporal ordering beyond schema checks. Inspect free text for private content.

## Decision gates

Historical data is directional. Of 148 scripted cold runs, 145 concerned yakiniku. Median elapsed, discovery and residual times were 3.513, 1.272 and 2.205 seconds. Across 211 traces, 118 successive pairs yielded 590 URL positions. Top 10/30/50/all recovered 489/517/529/545 positions and 59/70/77/85 complete sets. URLs cannot establish branch recall or actual Muse latency.

1. Require reproducible baselines and zero wrong branches, false exact offers, overwritten records, unauthorized transfers or sharing under fault injection. Keep synthetic-only until rights and recovery are demonstrated.
2. Separate Ginza, Umeda, Manhattan and Downtown LA by task and channel. Start with 30 paired cases per major scenario including budget, groups, dietary constraints, exclusions, namesakes, missing fields and outages. Freeze source observations, scoring and seed. Compare baseline, live fill, pool only and pool with allowed facts. Bootstrap by query with 95% intervals. Inadequate tail samples remain inconclusive.
3. Proposed minimum post-fill branch recall is 95% of actual baseline top-five IDs. Report empty baselines separately. The lower confidence bound for verified top-five qualification change must be at least −2 percentage points. Report fill, omissions, unknowns and new venues.
4. Target warm candidate P50 at most one second, improved delivery P95 and fewer upstream calls including refresh, failures and verification. Track cold starts, decision, inference, enrichment, first and last visible cards and failure rates. Price Worker, D1 rows and bandwidth per thousand successes.
5. On a physical phone compare text, one permitted thumbnail per card, comparison and pagination on matched networks. Separate host image fetch, HTML size and device transfer. Avoid repeated inline images. Device and live connector acceptance remain open.

## Recovery drill

Disable each pool, index, source, city and transaction entry independently. Preserve original-channel management. Block withdrawn data across v1, v2, batches, cursors, conditional reads and restores. Record remaining downloaded-copy TTL. Never roll back withdrawal protections. Shadow additive changes, stop new writes, reconcile revisions and counts, preserve new private records and revocations, then verify data recovery separately from code rollback. Never replay uncertain transactions. Log aggregate counts and versions only. Release and live transaction tests require separate approval.
