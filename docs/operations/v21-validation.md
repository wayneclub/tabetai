# V2.1 evidence and reproduction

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
