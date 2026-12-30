# V2.1 evidence and reproduction

## Knowledge V2 live trials on 512769b with local changes

2026-12-29 UTC. The baseline and final runs each used one area and one
keyword per market, a fresh CLI process and temporary home per request,
no application cache, five requested results and two markets at a time.
Recommendations used all available catalogs, one page and no backup or
prefetch slots. No booking or dated availability request was made.
Run `python3 tools/food_market_audit.py --live` to repeat the current
queries sequentially. The script prints aggregates only.

Every number in the table is out of five. Food means a match in the
listing name or category using the terms in the audit script. Location
means an address match, with station text also accepted for the Ginza
search. Both requires both signals on the same recommendation. Missing
evidence counts as a miss. A roast duck name is only a proxy for the
Beijing request. No result here proves current menu availability.

| Market | Area | Keyword | Search food | Earlier recommendation food | Final recommendation food | Location | Both |
|---|---|---|---:|---:|---:|---:|---:|
| JP | 銀座 | 寿司 | 5 | 4 | 4 | 4 | 3 |
| TW | Taipei | 牛肉麵 | 3 | 4 | 5 | 5 | 5 |
| KR | Seoul | 삼계탕 | 4 | 4 | 5 | 5 | 5 |
| US | New York | steak | 1 | 3 | 5 | 3 | 3 |
| HK | Hong Kong | 點心 | 3 | 1 | 5 | 5 | 5 |
| SG | Singapore | Hainanese chicken rice | 5 | 5 | 5 | 5 | 5 |
| TH | Bangkok | ผัดไทย | 3 | 4 | 5 | 5 | 5 |
| FR | Paris | crêpe | 5 | 2 | 5 | 5 | 5 |
| GB | London | fish and chips | 3 | 4 | 5 | 5 | 5 |
| AU | Sydney | brunch | 1 | 0 | 1 | 5 | 1 |
| IT | Rome | pizza | 3 | 4 | 4 | 5 | 4 |
| ES | Barcelona | tapas | 3 | 2 | 2 | 5 | 2 |
| CA | Toronto | poutine | 1 | 1 | 1 | 5 | 1 |
| CN | Beijing | 北京烤鸭 | 5 | 5 | 5 | 4 | 4 |

All 28 final calls returned five links each, with distinct URLs within
each list. URLs alone cannot rule out duplicate businesses across sellers.
The final searches had 45/70 food matches and 69/70 location matches.
The recommendations had 57/70 food matches and 66/70 location matches.
53/70 had both. First-result food matches rose from 8/14 to 14/14.
The earlier recommendation sample had 43/70 food matches. Live lists
changed between runs, so this comparison cannot isolate a ranking effect.
Median CLI wall times were 1.1 seconds for search and 5.2 seconds for
recommendation, from samples rounded to tenths. These are local CLI
measurements and exclude Muse interaction.

Toronto poutine and Sydney brunch each had one explicit recommendation
match. Barcelona tapas had two. In these cases check menus before relying
on the remaining cards. One Ginza recommendation had a Shimbashi address.
Two New York results lacked addresses. A Beijing result lacked an explicit
city in its address.

The public Worker version `80530672-b6e9-419e-a4cc-1be73a101f77` served
revision 2. An older validator received the exact packaged JSON and the
current validator received 304. The empty grants table was added using
the existing schema. A missing Japanese identity returned 204. This
deployment added no venue permissions or private records.

## All-platform discovery review on 7f16a9a

2026-12-28. This shipping baseline includes the two adapter changes after de9970b. Run from the repository root with project dependencies. These text specimens use fixtures and an in-memory database. No deployment or real reservation is involved.

~~~bash
PYTHONPATH=src:tests python3 -B -m unittest test_combined_ranking test_mixed_search test_partners test_destination test_registry test_market_index
PYTHONPATH=src python3 -B docs/development/v2-examples/checks/coverage.py.txt
python3 -B docs/development/v2-examples/checks/pool_review.py.txt
~~~

- 88 focused repository tests passed. [Coverage specimen](../development/v2-examples/checks/coverage.py.txt) passed eleven checks, including all 78,125 combinations of seven slots across hit, empty, stale, partial and late. This verifies count arithmetic, not provider behavior. Its route, page-failure and permutation probes exercise current code. Remaining checks model proposed behavior. They do not benchmark live inventory or prove implementation.
- JP has five configured direct discovery routes before query eligibility. US has one, plus three partner lookups. In the R0 reader a fake second page timed out and the first page survived with status ok. The updated probe checks the R3 partial outcome. Separate late partner failures from discovery. The current permutation fixture produced one stable order over 720 inputs and respected the strict tier.
- Synthetic seven-source case with five hits scheduled two updates. A live and an explicit empty result produced 7/7 current. Replacing the empty result with permitted stale data gave 6/7 current and 7/7 usable. A late slot with no fallback gave 6/7 for both. Other checks cover zero sources, force-live, hard stops, rights, a late unique winner, duplicate evidence, withdrawal and hard filters.
- Toy reranking of eight synthetic candidates changed five displayed IDs from abcde to abfgc. Style count rose from one to three, mean fixture utility fell from 0.980 to 0.975 and overlap was 3/5. This example is not a validated improvement. Keep the production ranker until judged trials pass. The illustrative 0.02 penalty and 0.04 cap are not runtime defaults.
- [Publication probe](../development/v2-examples/checks/pool_review.py.txt) found that old SQL returned rows after a move, changed scope, equal-size member swap, position gap, changed grant source or reactivation of a blocked version. Explicit revocation, policy rotation and market disablement suppressed pool reads. A disposable manifest and transition guard retained only the positive control. It checks one pool in SQLite. Require per-generation transactional proof and edge withdrawal tests before real reuse.
- Reran the 11 + 6 archived checks and D1 emulation. Indexed lookup read nine rows versus 50,008. One lease won, rollback kept generation two and revoked reads were empty. Warm v1 simulation still returned 200 after withdrawal until purge. Do not authorize deployment from these results.
- R0 carryover from de9970b pending fresh verification before related changes. The F1 overwrite reproduction had cleared. F2 conflicting coordinates, F3 missing timestamp or offset mismatch, F4 DST ambiguity, F6 explicit-source fan-out and F7 required worker exception remain regression targets. Do not infer fixes from unrelated adapter commits.

## Comparison protocol

Freeze source observations, grants, plan depth, deadline, eligibility labels and seed. Replay all eligible sources without reuse, then with logical source reuse and integrated projections. Same ranker in each pair. Define retrieval recall as the fraction of baseline qualified top-five branch IDs surviving in the post-fill candidate union. Also report final top-five overlap with the same ranker. Retain the 95% gate for both on nonempty baselines. Report empty baselines, hard failures, partial sources, missing branches, priority-tier violations and full-list rate separately.

Hold the union fixed for ranking changes. Compare shipped, penalty-off and bounded alternatives. Pre-register primary relevance and diversity metrics by request type. Blind the reviewers to source order. Use paired query bootstrap intervals. Keep qualification and safety gates below, require no material judged relevance loss and a demonstrated diversity gain on flexible requests. Report overlap and manually review displaced branches. Keep the shipped ranker if inconclusive. Evaluate narrow requests separately. Neither popularity nor style spread excuses a hard violation.

Require complete accounting on every run. For each planned provider exercise warm hit, authorized empty, stale plus failed refresh, revoked while queued, partial pagination, provider timeout, cancellation and late arrival. Track nonempty and unique yield independently. A missed source makes a partial answer, never a smaller denominator. Run cold and warm trials, include deferred network work, and compare real device latency and bytes. No live acceptance was conducted in this review.

## Original routing baseline

Reviewed c3556ec on 2026-12-28 from a clean detached main snapshot. The original V2 findings (removed, in Git history before 2026-12-29) refer to older revisions. Retest before treating any F item as outstanding. The [ten-market register](../integrations/v21-market-evidence.md) contains public reader checks and study limitations.

## Local tests

From repository root, with project dependencies installed, the following ran 170 tests successfully.

~~~bash
PYTHONPATH=src:tests python3 -B -m unittest test_destination test_google_maps test_google_places test_google_reviews test_market_index test_opentable test_opentable_connector test_partners test_registry test_resy test_snapshot test_yelp
~~~

The connector suite now exists on main. These tests do not establish live host access. Reproduce the following without sending a provider request.

~~~bash
PYTHONPATH=src python3 -B - <<'PY'
from tabetai.providers.markets import market_of, covers
from tabetai.domain.destination import time_zone
for area in 'Tokyo|New York|Taipei|Seoul|London|Sydney|Paris|Hong Kong|Singapore|Bangkok|Portland|Springfield|Paris, Texas|London, Ontario|Perth|Brisbane|Chiang Mai|Kaohsiung|Busan|Lyon|Manchester|Kowloon|Jurong|XYZ-unknown'.split('|'):
    market = market_of(area)
    print(area, market, time_zone(area, market), [p for p in ('google_maps','opentable','tablecheck','yelp','resy') if covers(p, market)])
print(market_of('Sydney','US'), time_zone('Sydney','US'))
PY
~~~

| Check | Result | Required regression |
|---|---|---|
| Ten first cities | All ten returned expected country and zone. | Preserve each and add aliases across supported scripts. |
| Profile coverage | Among these markets Google Maps and Yelp passed covers everywhere, OpenTable only JP/US, TableCheck JP, Resy US. | Distinguish capability, automatic selection and actual market coverage. Validate before widening. |
| Secondary locations | Chiang Mai, Kaohsiung, Busan and Kowloon resolved correctly. Perth, Brisbane, Lyon, Manchester and Jurong fell back to JP. | Resolve with corroborated region or ask before any calls. |
| Ambiguity | Portland, Springfield and the unknown sentinel fell back to JP. Paris, Texas selected FR and London, Ontario selected GB. | Honor qualified places. Ambiguity must cause zero calls including prewarm. |
| Conflict | Explicit US with Sydney returned US and Australia/Sydney. | Reject inconsistent geography and time zone before date checks. |

## Pool isolation experiment

~~~bash
python3 -B - <<'PY'
import pathlib, sqlite3
db = sqlite3.connect(':memory:')
db.execute('PRAGMA foreign_keys=ON')
db.executescript(pathlib.Path('docs/development/v2-examples/design/schema.sql').read_text())
for m in 'JP US TW KR GB AU FR HK SG TH'.split():
    db.execute('insert into v2_markets values(?,?,1,1)',(m,'TEST'))
    db.execute("insert into v2_areas values(?,'a','city',null,'UTC',1)",(m,))
    for pool in ('mixed','source1'):
        try:
            db.execute("insert into v2_candidate_pools values(?,?,'a','sushi','dinner','v1',0,0)",(m,pool))
        except sqlite3.IntegrityError as error:
            print(m, pool, error)
print(db.execute('select count(*),count(distinct market) from v2_candidate_pools').fetchone())
PY
~~~

Ten integrated rows coexisted. Every second row hit the unique scope constraint despite a different pool ID. This is expected for the old schema. Verify separate source tables with two providers, two channels each and one integrated generation per market. Expect 40 source and 10 integrated keys with no cross-market joins. Withdraw one grant, rotate policy during publish and attempt stale cursor, restore and conditional reads.

A second in-memory feasibility probe kept the ten integrated rows and added a disposable source table with a composite key of market, area, cuisine, meal, scope, provider, channel and query version. Each market had providers A/B and channels X/Y. Joining on all five shared scope fields with allowed=1 returned 40 rows. Disabling only JP/A/X left 39 rows, three in JP and four in every other market. Foreign-key checks were clean. This checks key isolation only. Immutable generation publication, edge invalidation and production authorization remain open.

Reran both offline V2 suites (11 + 6 passed) and local Wrangler D1 stress. One lease winner, generation two survived induced rollback and revoked reads were empty. Exact lookup read 50,008 rows without the index hint and nine with it. Simulated v1 still returned cached 200 after withdrawal and 204 after purge. No remote D1 writes, booking attempts, production latency or real phone measurements.

## Trial gates

Before promotion compare paired cases within city, task and consented audience group. Start at 30 pairs per scenario and increase for interval precision. Include missing connector, redirects, duplicate chains, aliases, rate limits, stale facts, no reuse rights, unsupported currency, DST and allergy uncertainty. No wrong branch, false exact offer, rights bypass, private disclosure or lost record is acceptable. Require post-fill branch recall at least 95% and a lower 95% interval bound on qualification change of at least −2 percentage points. Report fill and empty baselines.

Target warm candidates P50 at most one second and five visible cards under ten seconds at P95 on a real host. Require improved end-to-end P95 and fewer requests per successful delivery including refresh, verification and failed calls. Count bytes and cost per thousand successes. No production claim until measured. Disable any failing channel, task, city or pool layer independently. Preserve safe original receipt management and revocation state during rollback.

## Local R3 and R4 checks

Run from the checkout with synthetic restaurants and receipts.

~~~sh
PYTHONPATH=src:tests python3 -B -m unittest test_discovery_scope test_mixed_search test_private_safety test_booking_records test_choose_platform
PYTHONPATH=src python3 -B docs/development/v2-examples/checks/coverage.py.txt
~~~

Use the private recommendation summary's discovery.coverage at choice time.
The counts current and usable share eligible as their denominator. For zero
eligible providers both counts are null. The legacy sources map describes
adapter availability and can change after ranking. Never use it to calculate
coverage. Operations on a known restaurant do not add discovery slots.
A source with incomplete planned depth can contribute usable rows. Inspect
the pages, dish outcome, truncated flag and freshness independently.

Broad JP recommendations use `--also all`. Specifying `--provider` selects
one catalog. Do not combine these options. The private live path retains
existing adapter eligibility. No new public grants or pool reads are enabled.
Page limits bound list operations. They do not count internal HTTP calls.
Cancellation prevents further pages and cannot interrupt a blocking adapter.

Named lookups isolate evidence by provider and URL. Branch conflicts veto
linked matches. Offers require a recent check in the requested context.
Deadline state uses explicit offsets or JST. Unknown deadlines never imply
free cancellation. A receipt naming a different record or version must leave
the workspace file unchanged. Production access, venue accuracy and host
latency require separate pilots.

## Local R5 and R6 measurements

These checks use synthetic data. No production route, credential, grant, recurring job or deployment is added.
The existing v1 index is independent. The installed skill continues to use live discovery.
Use Node 26, Python 3 and Wrangler 4.177.0 available to Node's module resolver.

~~~sh
WRANGLER_SEND_METRICS=false node infra/pool/check.mjs
python3 -B tools/benchmark_variation.py
PYTHONPATH=src:tests TABETAI_VARIATION=bounded python3 -B -m unittest test_mixed_search.FifthProviderTest test_pool_ranking
~~~

### Pool service

Use a separate D1 database initialized with `infra/pool/schema.sql`. The service is an
internal binding for a trusted publisher. No public write path exists. Provision only
reviewed public IDs. An area is a canonical area ID, never an address or raw query.
The versioned scope includes the boundary, meal, category and policy. Select one approved
channel per provider, versioning locale-sensitive queries separately. The caller supplies
independently reviewed manifests and current rights. The service is not a license registry.
Do not connect real feeds until review, field-level deletion and production controls pass.

Each source holds one published ordered manifest. A lease fences writers. Publish checks
the complete staged rows, their order, scope, revision and expected generation. A failed
refresh leaves the old head subject to its original deadlines. Correct a move or split by
invalidating affected scopes before reviewing replacements. Revocation removes members.
Restore with a new review and generation. The integrated view is computed at read time
from one bounded query. Pass its generation vector back on follow-up reads. A 409 means
restart using local delivered IDs. Never reuse the vector as authorization or upload
those private IDs. New reads recheck rights. A caller must revalidate before hydration.
A trusted background runner owns refresh, independent of a Muse request. Trial limits
are 12 leases globally, three per provider and two per provider/channel. Tune before release.
One upstream operation may contain multiple HTTP requests. Production quotas and cancellation
inside external clients still require pilots.

The local Wrangler D1 emulator held 40 source keys (10 markets × 2 providers × 2 channels)
and produced ten distinct view vectors. The seven-source fixture extended one market
with five more keys. Two concurrent refresh callers with five hits caused two loads total.
Eight simultaneous claims returned one lease. The checks cover an equal-count swap,
reordered positions, incomplete staging, verified empty replacement, permission expiry,
rejected old writers, rollback by new publication, withdrawal, independent branch support,
cancellation, retry delay and cursor invalidation. Two sources polled hourly for 12 hours
required 24, 8 and 4 synthetic loads for 1, 3 and 6 hour schedules respectively.

With 50,000 unrelated rows, 20 warmups and 100 sequential samples, the local warm read
including JSON serialization measured P50 4.44 ms, P95 6.31 ms, P99 6.79 ms. One query
read 14 rows and serialized 3,070 bytes including diagnostic fields. At this fixture size
1,000 identical reads imply 14,000 rows and 3,070,000 bytes before transport overhead.
Seven lists of 20 yielded 110 branches. The synthetic private filter left 96 of 96
baseline branches and the same ordered top five. These timings exclude upstream reads,
hydration, network, model and rendering. Dollar cost and live recall remain unmeasured.

### Ranking and presentation

The independent US OpenTable list uses native listings. A Maps booking link alone does
not create an independent source. Taiwan inline discovery uses its supported city codes.
Keep listing and partner outcomes separate. Optional partner fan-out waits for selection.
The saved summary records the displayed ranks and IDs, plus aggregate card bytes and
comparison bytes. A missing card does not borrow the next card's image count.

The default is shipped. Set `TABETAI_VARIATION=off` or `bounded` for a final-order trial.
Admission remains fixed. Applying the experimental policy to pruning too lost an unrated
candidate before its detail rating could be read. The bounded policy excludes fixed
dimensions and those missing on more than 20% of rows. It caps the combined penalty at
six score points and never overrides eligibility tiers. Unset the variable to roll back.

100 seeded slates per scenario, 40 rows per slate. Each cell gives mean distinct known
styles in the first five followed by mean synthetic utility on the same inputs.

| Scenario | Shipped | Off | Bounded |
|---|---|---|---|
| Clustered | 4.10 / 92.92 | 1.00 / 94.29 | 3.71 / 93.41 |
| Mixed | 4.47 / 93.60 | 3.24 / 94.29 | 4.05 / 94.10 |
| Fixed style preference | 4.47 / 93.60 | 3.24 / 94.29 | 3.24 / 94.29 |
| Half missing style | 2.36 / 93.95 | 2.42 / 94.29 | 2.42 / 94.29 |

The bounded trial trades some variety for utility on dense lists. No claim of better
human relevance follows. Run blinded paired market trials before changing the default.
Synthetic HTML with five cards and one comparison used 65 bytes without images,
96,275 bytes with one image per file and 1,801,115 bytes with five. Inputs simulate
12 KB thumbnails and 45 KB originals. This measures embedding overhead, not mobile usage.

## R7 market pilots and R8 release review (2026-12-28)

**Hold all 12 cities.** Local base bac5a8a includes upstream OpenTable 6fa4cba.
Taipei failed before the inline weekday list fix (2.911 s). The table uses its successful retry.
One successful CLI run per cell, no pooled reads. Each returned five distinct provider/URL
pairs. Branch identity, sushi relevance and independence across platforms need separate review.

Run tools/market_pilot.py with the city names below as separate quoted arguments.
Repeat with --paired --photos 1 and separately --paired --genre sushi.
Each run starts a Python CLI with one search page, all configured sources, no backups,
no prefetch, no extra Google facts and application cache bypass requested. Upstream cache
state is unknown. Tokyo uses Ginza and Osaka uses Umeda. No party, date or dietary constraints.
Only public discovery was exercised live. Trace measurements include instrumentation overhead.

Times in seconds. Find is the broad discovery stage within Plain. Plain and Sushi omit
embedded photos. Photo includes a comparison page. KB is decimal generated HTML per
success (Plain / Photo), excluding transport. Pics counts the five cards only.
Coverage is current / usable / nonempty / planned for Plain and Sushi.
Styles counts normalized first genre labels (Plain / Photo), a proxy sensitive to generic labels.
Sources show Plain card counts. G = Google Maps, O = OpenTable, I = inline,
T = Tabelog, K = Ikyu, C = TableCheck.

|City|Find|Plain|Photo|Sushi|KB|Pics|Coverage plain → sushi|Styles|Sources|
|---|---:|---:|---:|---:|---:|---:|---|---|---|
|Tokyo|1.492|6.141|4.279|4.316|156/1421|5|4/4/4/5 → 4/5/5/5|4/4|T2 K2 C1|
|Osaka|1.292|3.807|4.867|4.822|153/723|5|4/4/4/5 → 4/5/5/5|5/5|K2 T2 C1|
|New York|1.642|6.366|5.673|6.791|112/328|4|2/2/2/2 → 2/2/2/2|5/5|O3 G2|
|Los Angeles|1.494|6.025|5.973|5.027|115/666|5|2/2/2/2 → 2/2/2/2|5/5|O3 G2|
|Taipei|1.091|2.719|3.061|2.890|136/1198|5|2/2/2/2 → 2/2/2/2|5/5|I3 G2|
|Seoul|1.076|3.686|3.972|4.652|109/861|5|1/1/1/1 → 1/1/1/1|5/2|G5|
|London|0.865|3.581|3.956|3.421|110/732|5|1/1/1/1 → 1/1/1/1|5/5|G5|
|Sydney|0.956|5.771|4.278|3.473|109/1427|5|1/1/1/1 → 1/1/1/1|4/4|G5|
|Paris|0.941|3.652|4.327|3.455|108/751|4|1/1/1/1 → 1/1/1/1|3/3|G5|
|Hong Kong|0.932|3.534|5.422|3.539|109/709|4|1/1/1/1 → 1/1/1/1|5/4|G5|
|Singapore|0.909|3.361|3.859|3.380|103/469|3|1/1/1/1 → 1/1/1/1|4/4|G5|
|Bangkok|0.822|3.439|4.187|3.539|112/1039|5|1/1/1/1 → 1/1/1/1|5/5|G5|

### Release decisions by task

- Retrieval. In both Japanese districts OMAKASE skipped broad queries without cuisine.
  Sushi included OMAKASE but Hot Pepper was partial. Osaka sushi had four card sources.
  US and Taiwan had two independent discovery channels each. Yelp and Resy partner
  lookups earn no retrieval credit. The remaining seven cities have a single Maps
  channel each. Do not interpret 1/1 as complete local coverage. Market maintainers
  should verify independent local inventory before expanding those routes.
- Ranking. Across 24 final-order comparisons on identical admitted candidates, bounded
  preserved first place and all five URLs with zero change in primary label count.
  Keep shipped ranking. This comparison cannot measure retrieval recall. Broad labels
  averaged 4.58 and fell to 4.25 on the separate photo run. Seoul changed from five to
  two. Results vary between fetches, so the difference cannot be attributed to photos.
  Blinded quality intervals are unavailable in every city. Require 30+ paired trials per
  city/scenario and the relevance, recall, overlap and safety gates above before promotion.
- Delivery. Across cities median Plain wall time was 3.669 s (discovery 1.016 s),
  Photo 4.279 s and Sushi 3.539 s. Median Plain HTML was 111 KB vs 741 KB with
  photos and comparison. Only 55/60 cards embedded a photo despite zero image errors.
  Host owners must measure visible cards, mobile wire bytes, calls including refresh,
  failures and cost per thousand successes. No city has host latency percentiles yet.
- Single-shop identity, direct handoff, allergy safety, availability and transactions
  remain unqualified in each city. Partner matches and listing links do not establish
  branch correctness or bookability. Require verified branch and destination checks
  before handoff. No bookings, changes, cancellations or monitoring jobs were issued.
- Recovery. Local infra/pool/check.mjs replay retained the top five among 96 qualified
  rows. 100 warm emulator reads measured 4.82 ms median and 10.64 ms P95, with a sample
  of 14 rows read and 3,070 bytes. This excludes public network and Muse.
  Run python3 tools/check_index_compat.py with Git history and Node to replay actual
  Worker responses with stubbed DB through e7acfb4 and current clients. Both accepted
  200 and treated withdrawal 204 as a miss. Cached old positives can survive withdrawal.
  Keep pools disabled, purge and verify stale keys, retain revocations and publish a new
  generation for recovery. Never restore an old permission snapshot. No deployment.

### Coverage correction after upstream d126a0c

The table counts automatic discovery only. It predates iFoodie 36b08a5 and
Tripadvisor d126a0c. Neither merged catalog changes the default market routes.
Count these observations separately from candidate supply.

|Market and provider|Automatic role|Read-only check after merge|
|---|---|---|
|TW iFoodie|Explicit catalog only|Taipei returned five listing URLs in 0.72 s|
|US Yelp|Known-place match|New York sushi suggestions yielded no business rows. A New York, NY named deli query returned one rated URL in 1.31 s|
|US Resy|Known-place match|The ny collection probe returned zero rows. Collection objects are not venues. A direct NYC venue URL returned a name, rating and URL in 2.47 s|

Times above cover one adapter invocation each. In the original plain runs Yelp
matched 2/5 NYC and 5/5 LA cards. Resy reported 5/5 unverified in each city.
Unverified does not establish an outage or lack of inventory. No automatic
routing changes or booking claims follow from these checks.

## Expanded discovery pilot after 8a583d8

This supersedes the routing counts above. No deployment, booking or production
pool access. Same CLI protocol as R7 with --paired on all three scenarios.
Use the twelve city arguments in table order. The first sweep used the new list
adapters. After integrating upstream OpenTable changes, we repeated US plain
and sushi and Taiwan plain. All photo runs below use the merged build with
300 px Tripadvisor thumbnails. One observation per cell. Test suite activity
overlapped some calls. Discovery is measured inside the plain run, all other
times include CLI startup. No controlled speedup or city percentile claim.

Coverage columns show current / usable / nonempty / planned at ranking freeze.
Source counts and primary genre counts refer to the five plain cards.
Photo KB includes five generated HTML cards plus comparison. Pics counts just
the five cards. A missing or late source can still supply a later card detail.

|City|Discovery s|Plain s|Sushi s|Photo s|Coverage plain|Coverage sushi|Coverage photo|Genres|Sources|Pics|Photo KB|
|---|---:|---:|---:|---:|---|---|---|---:|---|---:|---:|
|Tokyo|1.248|4.206|4.033|4.476|5/5/5/6|5/6/6/6|5/5/5/6|5|tabelog2 tripadvisor2 ikyu1|5|1239|
|Osaka|1.680|4.188|3.960|3.614|5/5/5/6|5/6/6/6|5/5/5/6|5|ikyu2 tabelog1 tripadvisor1 tablecheck1|5|687|
|New York|2.305|7.202|5.052|6.796|4/4/4/4|4/4/4/4|4/4/4/4|5|resy1 opentable2 tripadvisor1 google_maps1|5|657|
|Los Angeles|2.184|7.685|3.778|6.687|4/4/4/4|4/4/4/4|4/4/4/4|5|resy2 opentable2 tripadvisor1|5|486|
|Taipei|1.196|1.863|2.871|2.635|4/4/4/4|4/4/4/4|4/4/4/4|5|tripadvisor2 inline2 ifoodie1|5|772|
|Seoul|0.785|2.096|1.785|2.218|2/2/2/2|2/2/2/2|2/2/2/2|5|tripadvisor3 google_maps2|5|725|
|London|0.871|2.048|1.998|2.294|2/2/2/2|2/2/2/2|2/2/2/2|5|tripadvisor3 google_maps2|5|548|
|Sydney|0.788|2.121|1.887|2.272|2/2/2/2|2/2/2/2|2/2/2/2|5|tripadvisor3 google_maps2|5|1243|
|Paris|0.890|2.328|2.075|2.348|2/2/2/2|2/2/2/2|2/2/2/2|3|tripadvisor3 google_maps2|5|663|
|Hong Kong|0.889|2.343|2.016|2.108|2/2/2/2|2/2/2/2|2/2/2/2|5|google_maps2 tripadvisor3|5|554|
|Singapore|0.886|2.657|2.118|1.829|2/2/2/2|2/2/2/2|2/2/2/2|5|tripadvisor3 google_maps2|5|479|
|Bangkok|0.964|2.188|2.131|2.214|2/2/2/2|2/2/2/2|2/2/2/2|4|tripadvisor3 google_maps2|5|637|

- Plain median 2.335 s, mean 4.75 first genre labels and 2.58 card sources.
  - Tokyo omakase no_cuisine
  - Osaka omakase no_cuisine
- Sushi median 2.124 s, mean 2.58 first genre labels and 2.67 card sources.
  - Tokyo hotpepper partial
  - Osaka hotpepper partial
- Photo median 2.321 s, mean 4.75 first genre labels and 2.58 card sources.
  - Tokyo omakase no_cuisine
  - Osaka omakase no_cuisine
- Plain median discovery 0.927 s. Photo cards embedded 60/60 images, median output 660 KB.

Genre counts measure labels, not blinded relevance or branch identity. A single
requested cuisine naturally narrows label variety. During development the LA
photo run missed Resy and Taipei missed iFoodie at the deadline. The earlier
photo run was interrupted in two cities during a merge. All twelve were rerun.
The 640-square Tripadvisor rendition returned HTTP 400. The same asset returned
JPEG at 300 square. Never extrapolate these samples to mobile wire usage.

### Provider findings and boundaries

- Resy venue search returned ten hits for both broad and sushi queries in each US
  pilot before locality filtering. Reject neighboring cities, malformed canonical
  links and duplicates. City collections instead contain editorial metadata.
  The adapter now handles array and object collection envelopes separately.
- Yelp suggestions returned zero business cards for each of restaurants, pizza
  and sushi in both cities. The public web list returned 403. Keep authorized
  named matches and card enrichment separate from discovery. No further web
  listing attempts or access workarounds. This does not test a licensed API.
- iFoodie adds independent Taiwan listings. Tripadvisor uses scoped areas across
  ten pilot markets. Osaka here means Umeda with address evidence. No automatic
  expansion to other districts, retention, booking or seat comparison.
- The local D1 test imports the configured market routes. Each source starts
  denied. Only synthetic grants and synthetic listing IDs are used to verify
  overlap, isolation and refresh. Real retention grants and live host latency
  remain unverified. Keep the R8 release hold.

### Interpretation and replay

- Plain and photo each returned 36 nonempty city/provider pairs out of 38 planned.
  Both Japanese broad queries lacked a cuisine for OMAKASE. Sushi returned 38/38
  nonempty, of which 36 were current and two partial. Never add Yelp counterpart
  reads to this total. Counts are scoped to the trials, not a share of local inventory.
- All 36 shadow comparisons preserved the first URL and the same five URLs under
  bounded ranking. No aggregate change in first genre count. Keep shipped ranking.
- New York spent 2.305 s discovering, 2.191 s ranking and enriching and 2.392 s in
  the photos/availability stage. Los Angeles spent 2.184, 1.945 and 3.248 s.
  A faster pool alone cannot address the time spent after discovery.
- In a staged Muse bundle outside the checkout, search --provider resy --market US
  --area "New York" --keyword sushi --limit 5 returned five named, rated venue URLs.
  This verifies the bundled CLI, not the actual Muse conversation.
- The final local emulator run passed all ten route plans. The separate seven-source
  synthetic warm benchmark measured P50 4.02 ms and P95 6.11 ms across 100 reads.
  These numbers exclude provider time. Earlier runs under load were slower.

## US preview latency and seven-market feasibility (2026-12-28)

Baseline bd4b514 includes upstream 8a583d8. Partner pages were already read in
parallel per card, but list verification preceded them and the first slate
waited for secondary searches. In the US, overlap independent list checks
with direct partner reads. Preserve verified matches from the pool. Defer
unlinked partner calls (including Yelp names) on the first undated slate.
A later selected run, dated search, explicit gallery or next batch gets the
full path. A missing badge is unknown. A list match alone never proves seats.
Direct page results are reused per partner within a run. No background task
is promised after CLI exit.

### Live comparison

Run tools/market_pilot.py --paired on each version in order New York, Los Angeles,
Los Angeles, New York. Repeat once per city with --photos 1 and separately
with --genre sushi. Plain ran baseline first, photos baseline first, sushi
candidate first. Extra scenarios used a clean git archive of the baseline.
Every run produced five cards. Times are process wall seconds, not host, model
or mobile times. The test requests one listing page with no date, personal
filters, backups or extra Google enrichment. Use medians only as pilot evidence.

|Scenario|Before|After|Nonempty slots before → after|Mean primary labels before → after|
|---|---:|---:|---|---|
|NY plain, two trials|6.694 / 6.841|4.317 / 6.578|8/8 → 8/8|5 → 5|
|LA plain, two trials|7.204 / 7.164|4.468 / 4.055|7/8 → 8/8|5 → 5|
|NY photo + comparison|7.231|4.472|4/4 → 4/4|5 → 5|
|LA photo + comparison|7.458|4.168|4/4 → 4/4|5 → 5|
|NY sushi|4.591|3.496|4/4 → 4/4|3 → 4|
|LA sushi|4.485|3.017|4/4 → 4/4|2 → 2|

Plain median 7.003 → 4.393 s. The stage containing partner waits fell from
2.465 s median to 0.001 s. One NY ranking/enrichment stage still took 3.944 s.
All eight trials per version averaged 3.5 card providers. The photo runs embedded
10/10 primary cards per version. 88 counterpart decisions were deferred across
the eight new runs. This does not count network requests. One baseline LA
Resy list was late. Candidate sets can change between live reads. No claim
of improved ranking quality, provider reliability or tail latency.

### Local inventory assessment

Repeat the same plain trial once in each city. Both versions had 2/2 nonempty
sources (Maps and Tripadvisor) and unchanged first-label counts. These routes
did not change. Network variation, cache state and concurrent tests can affect
the times. Probes below are separate from the ranked cards. No automatic
activation or shared storage permissions follow from readable pages.

|City|Before → after (s)|Labels|Public read and decision|
|---|---|---:|---|
|Seoul|2.993 → 2.018|5|Existing unmerged Naver adapter, five named URLs for both broad (0.95 s) and sushi (0.87 s), five and three ratings. Reuse that work after merge and verify district and missing-rating behavior. [Official local search](https://developers.naver.com/docs/serviceapi/search/local/local.md) requires app credentials.|
|London|2.949 → 1.765|5|[TheFork](https://www.thefork.com/restaurants/london-c665790), [OpenTable UK](https://www.opentable.co.uk/london-restaurants) and [Michelin](https://guide.michelin.com/en/gb/greater-london/london/restaurants) returned 403. Require a permitted feed before automation.|
|Sydney|1.997 → 2.008|5|[First Table](https://www.firsttable.com.au/sydney) returned 11 distinct venue-shaped paths (0.24 s). Validate neighborhood boundaries and separate offers from general inventory.|
|Paris|2.470 → 1.934|3|[TheFork](https://www.thefork.fr/restaurants/paris-c415144) and [Michelin](https://guide.michelin.com/en/fr/ile-de-france/paris/restaurants) returned 403. Leave direct list access disabled.|
|Hong Kong|2.524 → 1.838|5|[OpenRice](https://www.openrice.com/en/hongkong/restaurants) returned 200 without anchor links. [Eatigo category](https://eatigo.com/en/regions/22/categories/14361) returned 21 branch paths (1.92 s).|
|Singapore|2.044 → 1.405|5|[Chope](https://www.chope.co/singapore-restaurants/list_of_restaurants) returned 1,918 distinct restaurant paths, 2.25 MB HTML in 2.69 s. Avoid a full directory fetch per query. Seek scoped queries or authorized refresh.|
|Bangkok|2.224 → 1.852|4|[Wongnai](https://www.wongnai.com/c/43/restaurants?categories=35&locale=en&regions=1) returned 403. [Eatigo tag](https://eatigo.com/en/regions/28/tags/12470) returned 21 branch paths (1.02 s).|

One detail per successful First Table, Chope and Eatigo path sample returned 200
with title, street, latitude and aggregate rating markers. Markers do not verify
values, canonical branch identity, complete inventory or availability. Eatigo's
city home pages exposed zero HK and two Bangkok branch paths. Use a common
adapter with market-specific category mappings and validate each branch.
No attempt to bypass refused listings. Keep R8 release gates in place.

## Knowledge V2 follow-up — listing and menu evidence

One live query per market via `python3 tools/food_market_audit.py --live`
with temporary homes and cache disabled. Each cell counts matches among the
first five. The arrows compare separate live runs before and after the change.
Provider inventories vary. The audit checks independent spelling patterns in
names and category labels. A later brunch category can now be displayed in
Sydney, so some gains reflect better visibility of existing evidence.
City checks use address text or the Japanese area label. Menu titles are
counted separately and can overlap listing matches.

|Market and query|Search labels|Recommended labels|City search / recommend|Recommended menu titles|
|---|---:|---:|---:|---:|
|Ginza sushi|5|4|5 / 4|0|
|Taipei beef noodles|3|5|5 / 5|0|
|Seoul samgyetang|command failed|5|— / 5|2|
|New York steak|1|5|5 / 3|1|
|Hong Kong dim sum|3|5|5 / 5|0|
|Singapore chicken rice|5|5|5 / 5|0|
|Bangkok pad thai|3|5|5 / 5|0|
|Paris crêpe|5|5|5 / 5|0|
|London fish and chips|3|5|5 / 5|0|
|Sydney brunch|1 → 5|1 → 5|5 / 5|0|
|Rome pizza|3|5|5 / 5|0|
|Barcelona tapas|3 → 4|2 → 5|5 / 5|0|
|Toronto poutine|1 → 3|1 → 2|5 / 5|0|
|Beijing roast duck|5|5|4 / 4|0|

Both city and food labels matched 47/65 search results across 13 successful
commands and 62/70 recommendations across 14. All 14 first recommendations
matched the food pattern. A separate staged bundle run returned five Seoul
search results with four food matches and five city matches. The bundle
excluded concurrent provider changes. A follow-up in the shared checkout
returned HTTP 429 from Naver Place. An explicit Kakao search returned four
distinct results, all matching both checks. Neither rerun enters the totals.

The three paired markets used at most one supplemental list when evidence
was sparse. Median local CLI time went from 1.49 to 1.57 seconds for search
and 5.50 to 6.03 seconds for recommendations. Three samples per action cannot
establish a stable latency change or Muse host timing.

The staged Toronto recommendation marked BIGBELLY unverified. A manual
[official menu check](https://www.bigbellygreek.com/) found a poutine
section. External menus are outside the automatic score. An unverified
result can still serve the dish, and a listing match cannot confirm today's menu.

## Food vocabulary revision 3 and live menu checks

The public Worker version `fa6af7ee-a4da-4152-9e0a-50c91ab3ffcd` returned
all 192 entities, matching the local JSON. Revision 2 clients received the
new body. Revision 3 conditional reads returned 304. The unpacked Muse CLI
resolved one alias per expanded market against the current version.
The menu observations and ranking logic ship with the client.

Run `python3 tools/food_market_audit.py --live --expanded` with network access.
Each query requests up to five results. The table uses the last four-market
rerun for TW, US, KR and CA after integrating fa9d558, and the preceding
14-market run for the other ten. The final staged client repeated the two
new Korean searches after the rating fix. Each cell shows search / recommendation.
The audit checks address strings, so an absent city is inconclusive.
Supported counts a row once if its name, category, menu title, section or
explicit menu option matches the independent query pattern. Title counts
include delivery titles. Options and sections never count as item titles.
Brand-wide claims alone do not count. These samples do not measure complete
menus, guaranteed availability or user satisfaction.

|Market and query|Returned|Labels|Titles|Of which delivery|Sections|Options|Supported|Supported with city|
|---|---|---|---|---|---|---|---|---|
|AU brunch|5 / 5|5 / 5|0 / 0|0 / 0|0 / 0|0 / 0|5 / 5|5 / 4|
|CA poutine|5 / 5|1 / 2|2 / 2|1 / 1|1 / 2|0 / 0|3 / 4|3 / 4|
|CN 北京烤鸭|5 / 5|5 / 5|0 / 0|0 / 0|0 / 0|0 / 0|5 / 5|4 / 4|
|ES tapas|5 / 5|4 / 5|0 / 0|0 / 0|1 / 1|0 / 0|4 / 5|4 / 5|
|FR crêpe|5 / 5|5 / 5|0 / 0|0 / 0|1 / 0|0 / 0|5 / 5|5 / 5|
|GB fish and chips|5 / 5|3 / 4|1 / 1|0 / 0|0 / 0|0 / 0|4 / 5|4 / 5|
|HK 點心|5 / 5|3 / 5|0 / 0|0 / 0|0 / 0|0 / 0|3 / 5|3 / 5|
|IT pizza|5 / 5|3 / 5|0 / 0|0 / 0|1 / 1|0 / 0|3 / 5|3 / 5|
|JP 寿司|5 / 5|5 / 4|0 / 0|0 / 0|0 / 0|0 / 0|5 / 4|5 / 3|
|KR 떡볶이|1 / 5|1 / 5|0 / 2|0 / 0|0 / 0|0 / 0|1 / 5|1 / 4|
|KR 삼계탕|4 / 5|4 / 5|0 / 2|0 / 0|0 / 0|0 / 0|4 / 5|4 / 5|
|KR 아이스 아메리카노|5 / 5|0 / 0|0 / 3|0 / 0|0 / 0|0 / 0|0 / 3|0 / 3|
|SG Hainanese chicken rice|5 / 5|5 / 5|0 / 0|0 / 0|0 / 0|0 / 0|5 / 5|5 / 5|
|TH ผัดไทย|5 / 5|3 / 5|0 / 0|0 / 0|0 / 0|0 / 0|3 / 5|3 / 5|
|TW 牛肉麵|5 / 5|3 / 5|0 / 0|0 / 0|0 / 0|0 / 0|3 / 5|3 / 5|
|TW 珍珠奶茶|5 / 5|5 / 5|1 / 0|1 / 0|0 / 0|0 / 0|5 / 5|5 / 5|
|TW 鹽酥雞|5 / 5|4 / 5|0 / 0|0 / 0|0 / 0|0 / 0|4 / 5|4 / 5|
|US Buffalo wings|5 / 5|0 / 3|0 / 0|0 / 0|0 / 0|2 / 2|2 / 5|2 / 5|
|US milkshake|5 / 5|1 / 1|1 / 2|1 / 1|0 / 0|0 / 0|2 / 3|1 / 3|
|US steak|5 / 5|4 / 5|1 / 1|0 / 0|0 / 0|0 / 0|5 / 5|5 / 3|
|Total|95 / 100|64 / 84|6 / 13|3 / 2|4 / 4|2 / 2|71 / 94|69 / 88|

KR 삼계탕 used kakao after naver returned 429.
KR 떡볶이 used kakao after naver returned 429.
KR 아이스 아메리카노 used kakao after naver returned 429.

Toronto search varied from five supported rows in the initial run to three
in the rerun. Both recommendation runs had four. The branch checks include
[Jaffna's menu](https://jaffnastreetfood.com/), [BIGBELLY's section](https://www.bigbellygreek.com/),
[Nom Nom Nom's menu](https://nomnomnom.ca/) and
[Poutine Hub's delivery listing](https://www.ubereats.com/ca/store/poutine-hub-%C2%B7-dundas/IHf4zjWrU1StJAZNMyuWlA).
The five Seoul iced Americano search results had no scores and no direct
food labels. Only a page with no ratings can bypass the implicit rating
floor on Kakao. An explicit minimum still excludes unknown scores.
Five of six tteokbokki results were below the default floor. The alternate
provider does not promise the requested result count.

## Regional recipes and branch evidence, 2026-12-29 UTC

The CLI audit used two market workers with the cases from
`python3 tools/food_market_audit.py --live --expanded`. We repeated the three
Korean searches with the final Naver menu lookup. The remaining results
come from the working checkout at 25b7f8e plus the Knowledge changes.
Each pair is search / recommendation out of five. A title can overlap a
listing match. Delivery is a subset of titles. Supported counts distinct
rows with a matching title, listing label, menu section or option. City
requires a matching address string as well. Unmatched addresses can be
incomplete. Medians were 1.92 s and 11.76 s on the local CLI.

|Query|Labels|Menu titles|Delivery|Sections|Options|Supported|Supported with city|
|---|---|---|---|---|---|---|---|
|AU brunch|5 / 2|0 / 0|0 / 0|0 / 0|0 / 0|5 / 2|5 / 2|
|CA poutine|2 / 2|4 / 3|3 / 2|1 / 2|0 / 0|5 / 5|5 / 5|
|CN 北京烤鸭|5 / 5|0 / 0|0 / 0|0 / 0|0 / 0|5 / 5|4 / 4|
|ES tapas|4 / 5|0 / 0|0 / 0|1 / 1|0 / 0|4 / 5|4 / 5|
|FR crêpe|5 / 5|0 / 0|0 / 0|1 / 0|0 / 0|5 / 5|5 / 5|
|GB fish and chips|3 / 4|1 / 1|0 / 0|0 / 0|0 / 0|4 / 5|4 / 5|
|HK 點心|3 / 5|0 / 0|0 / 0|0 / 0|0 / 0|3 / 5|3 / 5|
|IT pizza|3 / 5|0 / 0|0 / 0|1 / 1|0 / 0|3 / 5|3 / 5|
|JP 寿司|5 / 4|0 / 0|0 / 0|0 / 0|0 / 0|5 / 4|5 / 3|
|KR 떡볶이|5 / 5|0 / 4|0 / 0|0 / 0|0 / 0|5 / 5|5 / 5|
|KR 삼계탕|4 / 5|1 / 4|0 / 0|0 / 0|0 / 0|5 / 5|5 / 5|
|KR 아이스 아메리카노|0 / 0|0 / 2|0 / 0|0 / 0|0 / 0|0 / 2|0 / 2|
|SG Hainanese chicken rice|5 / 5|1 / 0|1 / 0|0 / 0|0 / 0|5 / 5|5 / 5|
|TH ผัดไทย|3 / 5|1 / 0|0 / 0|0 / 0|0 / 0|4 / 5|4 / 5|
|TW 牛肉麵|4 / 5|1 / 0|1 / 0|0 / 0|0 / 0|5 / 5|5 / 5|
|TW 珍珠奶茶|5 / 5|1 / 0|1 / 0|0 / 0|0 / 0|5 / 5|5 / 5|
|TW 鹽酥雞|4 / 5|1 / 1|1 / 1|0 / 0|0 / 0|4 / 5|4 / 5|
|US Buffalo wings|0 / 3|0 / 0|0 / 0|0 / 0|2 / 2|2 / 5|2 / 5|
|US milkshake|0 / 1|1 / 2|1 / 1|0 / 0|0 / 0|1 / 3|1 / 3|
|US steak|2 / 5|2 / 2|0 / 0|0 / 0|0 / 0|3 / 5|3 / 5|
|Total|67 / 81|14 / 19|8 / 4|4 / 4|2 / 2|78 / 91|77 / 89|

The separate unpacked bundle check included remote changes through 7153868.
Sydney brunch rose from two label matches to five in that run, still with
zero matching menu titles. Toronto poutine repeated five supported results
including two delivery titles, one restaurant item and two menu sections.
The reruns do not replace the first observations. Different platform
responses, pacing and client versions prevent a controlled ranking comparison.
Seoul iced Americano had no direct search matches and two menu matches in
recommendations. A subsequent diagnostic Naver detail request returned 429
and stopped. A venue category, menu option or delivery item does not establish
current dine-in availability.

Seven additional scoped observations link a place ID, name prefix, market
and food to a public URL. Examples include
[Sin and Redemption](https://www.skipthedishes.com/sin-and-redemption),
[Poutine Delight](https://www.skipthedishes.com/poutine-delight-415-parliament-street),
[Wuxing Street popcorn chicken](https://www.foodpanda.com.tw/restaurant/l231/zhong-ji-suan-xiang-xian-su-ji-tai-bei-wu-xing-dian),
[Brooklyn Chop House Downtown](https://www.brooklynchophouse.com/brooklyn-chop-house/),
[Hao Ji at Empress Market](https://www.foodpanda.sg/restaurant/cogx/hao-ji-hainanese-chicken-rice-empress-market)
and [Thipsamai](https://thipsamai.com/). These are dated observations. The
Korean search adapters can additionally read up to three place pages for
missing evidence. Popular dish hints and review text are excluded.

## Branch menus, Korean coffee and official pages, 2026-12-29 UTC

The same 20 queries ran again on the working checkout at 25b7f8e plus the
Knowledge changes and other uncommitted provider work. Hong Kong and Thailand
therefore used OpenRice and Wongnai as their search source. Counts are out of 100.

|Evidence|Search before|Search now|Recommendation before|Recommendation now|
|---|---|---|---|---|
|Named menu item|14|16|19|28|
|Any food evidence|78|77|91|96|

Taiwan, US and iced Americano recommendations come from the final code. Iced
Americano search and both samgyetang and tteokbokki rows predate the last Naver
fix. Results still vary between runs and by provider limits, so this is an
observation and not a controlled comparison. Hong Kong dim sum search had no
direct evidence, because OpenRice labels those venues as Cantonese only.

Korean coffee recommendations, menu items out of five, before and after two fixes:

|Query|Before|After|
|---|---|---|
|아이스 아메리카노|2|3|
|아이스 카페라떼|0|2|
|바닐라 라떼|2|5|
|아인슈페너|0|1|

- Naver answers `tw` readers in Simplified Chinese. The vocabulary had
  Traditional names only, so real menu items never matched. Every entity
  now has both scripts.
- Naver detail rows had `dishes` without `menu`. The ranking could not see them.
  The items appeared only after the order was final.
- Coffee search on Naver stays weak: iced Americano and iced latte had no
  match in the first three places read. One later run received a 429. The reader
  stopped, and Kakao answered.

`python3 tools/check_official_menus.py --live` read seven New York restaurant
pages and found every cited title. foodpanda answered 403 to a direct read.
Its entries rest on search-engine page text, and the Dazhi shop is matched by
name and district because that text showed no street address.

## Iced coffee and wishes abroad, 2026-12-29 UTC

Naver Seoul search, five results, old and new code run in turn with gaps, one run each:

|Query|Old: confirmed|New: confirmed|New: plain drink, iced not stated|
|---|---|---|---|
|아이스 아메리카노|0|1|2|
|아이스 카페라떼|0|0|4|

Most cafes print one "아메리카노" and no temperature. Such a title is now `base_item`,
which ranks below a listing match and never counts as confirmed. Naver reads five
places in one request. An earlier audit with many reads in a row received a 429, and
Kakao answered. That run says nothing about Naver.

`food guide --topic` gave no direction for late night, children, dates, solo meals
or low prices in Taiwan, Korea and the United States. `food-situations.json` now
gives two or more for each of 17 wishes. These are editorial choices of dishes. No
restaurant was checked against them.

## Branch menu checks and live recommendations, 2026-12-30 UTC

Read-only CLI, temporary home, no cache, five results per query. Recommendations
used `--also all --backup-limit 0 --prefetch-limit 0 --search-pages 1 --availability-days 1`.
Counts below require a matching dish title including delivery. They exclude venue names,
categories, options and drinks with unspecified temperature. The same venue may occur
in both columns. This measures evidence coverage, not taste, stock or dietary safety.

|City and query|Search / 5|Recommended / 5|
|---|---:|---:|
|Taipei 牛肉麵|2|1|
|Taipei 珍珠奶茶|2|1|
|Taipei 鹽酥雞|2|3|
|New York steak|3|1|
|New York milkshake|2|3|
|New York Buffalo wings|0|0|
|Seoul 아이스 아메리카노|1|4|
|Seoul 아이스 카페라떼|0|2|
|Seoul 바닐라 라떼|4|4|
|Seoul 아인슈페너|4|1|

An earlier run against the prior regional bundle gave Taipei 3/15 search and
1/15 recommendation titles, and New York 3/15 and 2/15. The providers and
candidates varied between runs. The Taiwan sample includes foodpanda delivery
evidence for [Huang Jin](https://www.foodpanda.com.tw/restaurant/vt1x/huang-jin-zhen-zhu-nai-cha-dian)
only at the matching Zhongxiao East Road branch. Direct foodpanda reads were
blocked. Indexed menu excerpts do not establish dine-in availability.

Naver returned four plain lattes. Kakao alone returned two explicit iced lattes
in each mode. Mixed recommendations initially missed both. After carrying the
dated menu evidence from [Gamu](https://place.map.kakao.com/10117321) and
[Gosen](https://place.map.kakao.com/10159026) into candidate selection, two
consecutive mixed runs placed both in the first two positions. The detail menus
confirmed both titles. The other three recommendations remained unverified.

New York wings had three search and two recommendation sauce options.
The seven first-party pages in `tools/check_official_menus.py --live` yielded
478 candidate titles across pages. All seven cited titles still matched with
portion and price normalization. A wings title alone does not verify the sauce.
A Yelp recommendation initially matched Prime Steak Tartare. After excluding
non-grilled preparations, the next two trials matched Prime Steak Frites.
