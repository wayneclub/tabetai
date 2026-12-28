# V2.1 evidence and reproduction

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

Reviewed c3556ec on 2026-12-28 from a clean detached main snapshot. The [original V2 findings](v2-validation.md) refer to older revisions. Retest before treating any F item as outstanding. The [ten-market register](../integrations/v21-market-evidence.md) contains public reader checks and study limitations.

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
