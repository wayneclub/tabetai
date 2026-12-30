# Cloudflare candidate directory and reviewed lists

The production tabetai-pool Worker and APAC D1 are separate from the v1 JP
single-restaurant index. The bundled reader enables broad mixed recommendations
for the exact aliases in `shared_pool._PUBLIC`. Southeast Asian scopes include
Singapore, Bangkok, Chiang Mai, Phuket, Pattaya, Kuala Lumpur, Ho Chi Minh City,
Manila, Jakarta and Bali. For known cuisine IDs the client reads the same
area-wide directory and matches the editorial cuisine locally. No cuisine or free text
is sent to the production directory. Unknown genres, dish and keyword searches,
explicit party sizes, dates, budgets and unsupported areas bypass it. All platforms
still run their normal live discovery. A configured scope may have zero verified links.

## Adding a provider

The client derives eligible URL readers from the registered profiles with a public
host and detail support. Only the requested market's routed catalogs can supply
links. Add a canonical area to `_PUBLIC` for a new market. The local Worker
check derives its route matrix from these same scopes. A provider that encodes
a market in its URLs should implement `directory_url_matches`.

Verify an official restaurant website and the destination branch before adding
a query-free link to `sources.json`. Enrollment starts unverified. The scheduled
check must find the outbound link before the Worker can serve it. Keep live
search enabled when a restaurant has no approved links.

Run `python3 -m unittest discover -s tests -p test_sea_directory.py` with
`PYTHONPATH=src`, then `node infra/pool/check.mjs` with Wrangler available.
Run `python3 tools/benchmark_directory.py --samples 1 --all-areas` after rollout.
The report lists eligible platforms and those with no usable links per area.
Record missing coverage separately from adapter support and working card fields.

## Production scope

The directory contains our selections of individual links from restaurant
websites. It stores a public restaurant name, our cuisine label, city scope,
official site and outbound link without tracking parameters, provider, internal
id and verification metadata. No marketplace result lists, prices, photos,
reviews, ratings, availability, personal records or preferences are stored.
No commercial source has a full-list grant. Yelp, Resy and OpenTable in NYC,
Yelp, Resy and OpenTable in LA, TableCheck in Japan and Seoul, Ikyu in Japan, Catchtable in Seoul and inline in Taiwan are link destinations only. All eligible
catalogs still run live. Directory hits enter ranking by URL at freeze and are
reported separately in coverage.slots[provider].directory. Late reads are
discarded. Seoul TableCheck and Catchtable entries appear in coverage.directory_only without
adding a live slot or initiating a Japanese discovery search. A hit cannot certify coverage, dietary safety or availability.

The GET endpoint /v2/pool/US/nyc/all/tw returns 200 with sources, 204 for
missing data and 405 on writes. Requests contain only canonical market, city,
category and locale. The edge sees IP for rate limiting. Set TABETAI_NO_CACHE=1
or TABETAI_POOL_ORIGIN to an empty string to disable reads. The host stores
no shared DB. A test origin can exercise licensed full lists separately.

## Lifecycle and deployment

Apply [lifecycle.sql](lifecycle.sql) to the existing Pool D1 before updating the Worker.
It adds four metadata tables and leaves all restaurant rows intact. Fresh installations
use [schema.sql](schema.sql). Older installations also need [directory-job.sql](directory-job.sql)
if they lack the six job slots. The legacy directory deadline is ignored. Do not roll
back to a Worker that deletes rows based on it. Commercial pool grants and their
expiry rules remain separate and unchanged.

A five-minute tick claims a time bucket, handles at most ten due editorial links
with four concurrent origin reads, and tries two due branch directories. The last
six job records are diagnostic. Feed leases recover after ten minutes. A group page
is checked daily at first, backing off to weekly after stable reads. Individual
links graduate from seven to thirty days. Failure retries start in an hour and
back off to seven days. The scheduler never runs in a customer request.

- Official pages may take up to two HTTPS redirects within the reviewed host or its www alias, with no change in query string. A new editorial link enters with verified=0 and is visible after a successful
  exact link match. Reviewed group parsers can add branches without a manifest
  edit. They require a matching destination, location and group. Empty or malformed
  pages cannot replace a valid snapshot. Changed identities need review.
- A failed read leaves the last verified identity available. A missing link becomes
  unconfirmed. A transport error or a check older than 30 days marks it stale.
  Neither status proves availability. A later exact match restores verification.
  The one-hour response lease limits reuse of the response only.
- Record explicit permanent closure in directory_closure using the existing listing
  and URL, public evidence URL and confirmation timestamp. Review evidence per
  branch. Remove the closure record on confirmed reopening. A holiday, temporary
  shutdown, unavailable seats or missing link never count as permanent closure.
  Administrative removal uses enabled=0, a persistent hold that prevents re-enrollment.
- Default reads return up to 20 links per provider. Clients requesting X-Directory-Limit
  80 can consume up to 80 across the area. Sources are interleaved. Never send
  customer or marketplace search results to this directory.

For monitoring, inspect directory_feed for due times and failures, directory_health
for link attempts and directory_job for recent completion. A finished job alone
does not prove individual links were refreshed. See [storage review](rights.md).

## Data owner

Use schema.sql only in an isolated empty database. Existing experiments
without cards and public_cards need a fresh fixture or a separately reviewed
migration including the invalidation trigger. Do not run this on the JP index.
Keep the DB and LIMIT bindings separate. The trust boundary is the existing
internal publisher. The manifest and independently staged ordered rows must
agree. Both may additionally include exactly matching cards, one per listing,
with only listing, name, url, address, cuisine, rating, reviews and photo_url.
Require a distinct public_cards grant as well as all existing rights. The
projection and membership change in the same fenced update. Withdrawing or
changing rights clears both. Hard expiry is enforced on read. The scheduled
handler deletes expired projections and memberships at the same interval.

Before enabling commercial full lists, approve each source and field, verify completeness and ranking
parity against live discovery, configure independent production review and refresh
inputs, establish refresh and cleanup schedules, test withdrawal and cost and
pass the R8 release checks. No client can authorize a platform by asking for it.
Rollback disables the reader by setting the origin to an empty string. Withdraw grants separately.

## Verification

With Wrangler available to Node, run node infra/pool/check.mjs from the project
root. It uses a temporary local D1 binding, synthetic grants and public examples.
It publishes two fixture sources, exercises the Worker, then passes the exact
response bytes to tools/check_shared_pool.py. That script intercepts HTTP and
stops the recommendation command after the secondary lists are wired. It asserts
two provider hits, one mocked live fallback, and two admitted candidates.
This is not a remote Worker, full ranking, mobile or real-user measurement.

Local smoke run with two one-row sources, ten warmups and 100 timed reads
including Worker JSON decoding gave P50 4.02 ms and P95 6.26 ms. Network,
upstream fetches and rendering are excluded. Recheck in the target environment.

## Previous production check, 2026-12-28 UTC

Worker e58ea527-c99c-4286-841f-5f33d66c0239. Cloudflare registered the cron.
The local runner read eight real official pages and matched all eight links
on retry (seven on the first attempt). Writes in that check were simulated.
Confirm remote cron by comparing verified and revision after the first due run.
Use Wrangler with the local wrangler.jsonc and a read-only D1 query such as
`SELECT provider,count(*),min(verified),min(revision) FROM directory GROUP BY provider`.

The following are single CLI observations using tools/market_pilot.py --pool,
one page, five cards, no embedded images. Times are wall seconds including
process startup. The initial sample did not isolate the HTTP cache outside
the Pool. The current pilot uses a new temporary cache directory per run.
Cold refers to no valid directory entries, partial to one NYC source, warm
to all configured NYC directory sources. All marketplace searches stayed live.

| Area | Directory hits | Wall | Discovery | Responding | Top five sources | Cuisine labels |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NYC cold | 0 | 4.040 | 1.792 | 5/5 | 5 | 5 |
| NYC partial | 1 | 4.097 | 2.459 | 5/5 | 4 | 5 |
| NYC warm | 6 | 5.011 | 1.792 | 5/5 | 5 | 5 |
| NYC warm repeat | 6 | 3.656 | 2.108 | 5/5 | 5 | 5 |
| Taipei | 1 | 1.789 | 1.093 | 4/4 | 3 | 5 |
| Los Angeles | 1 | 4.387 | 2.454 | 5/5 | 4 | 5 |

Fresh curl processes, median of three NYC GETs in seconds including TLS
were 0.457 cold, 0.507 partial and 0.511 warm. No speedup established.
The staged bundle outside the repository returned five NYC cards in 3.39
application seconds with a fresh HTTP cache. Muse inference and phone
delivery were not timed. Do not infer selected venues came from the directory.

## Expanded directory acceptance, 2026-12-28 UTC

Worker 35faf22c-a216-40b6-be87-e46de1b6d3fc at 100 percent traffic.
The initial request during propagation still showed the old total cap.
Subsequent NYC tw, en and kr reads all returned 31. The issuer checked
33 reviewed links and five restaurant group cards using local D1 and live
restaurant sites. One unverified link was withheld. Production D1 received
29 new verified entries without replacing the prior eight. No new
commercial listing grants. Public POST returned 405 and extra parameters
returned 404. The registered hourly schedule has not yet been observed.

| Live CLI after rollout | Shared rows | Wall seconds | Timely catalogs | Distinct top-five sources | Cuisine labels |
| --- | ---: | ---: | ---: | ---: | ---: |
| New York | 31 | 3.361 | 5/5 | 5 | 5 |
| Los Angeles | 5 | 3.461 | 5/5 | 4 | 5 |
| Taipei | 1 | 1.751 | 4/4 | 3 | 5 |

Use tools/market_pilot.py --pool with those city names. Fresh temporary HTTP
cache per run. The separate staged package yielded five NYC cards, 31 Pool
rows and 3.415 application seconds. Neither test includes Muse inference or
phone delivery. Same Yelp business, no HTTP cache, two reads per mode in
ABBA order gave 1.380/1.138 seconds serial and 0.586/0.619 concurrent.
All returned ten reviews with the requested business ID.

NYC controlled comparison used local D1 with actual verified records, the
Worker response replayed at the Python Pool reader, live marketplace calls
and fresh cache directories. Set verified to zero in the isolated database
for all rows (cold) or all but OpenTable (partial). Warm retained every
verified row. No production expiry mutations. Three runs each, rotating order.
These measurements exclude Cloudflare transit. They do not establish a
general speedup or estimate tail latency.

| State | Shared rows | Median wall seconds | Median ranking and enrichment | Timely slots | Top-five sources |
| --- | ---: | ---: | ---: | ---: | ---: |
| Cold | 0 | 3.446 | 0.821 | 15/15 | 5 |
| Partial | 10 | 4.128 | 1.693 | 14/15 | 4–5 |
| Warm | 31 | 3.310 | 0.878 | 14/15 | 4–5 |

All nine outputs had five distinct provider/URL pairs and five cuisine labels.
Resy arrived late once in each of the latter two modes. Do not treat a
directory link as proof of live reach or a confirmed restaurant identity.

## Japan and Taiwan expansion, 2026-12-29 UTC

The 15 added handoffs use the same 24-hour verification rule as the US
directory. Each scheduled batch reads each distinct origin URL once, then
validates each individual link independently. A removed link cannot invalidate
a sibling on the same page. English Ginza and Umeda map to their respective
districts. Tokyo and Osaka as whole cities never map to these district pools.
The launch snapshot has three Ginza restaurants, seven Umeda hotel venues
and five additional Taipei restaurants. Seven venues in a single hotel do
not establish district coverage. Do not count directory hits as live slots.

Korean discovery stays live with Naver, Kakao and Tripadvisor. Catchtable
is for cross-listing matches and is excluded from the discovery denominator.
A forced Naver 429 with live secondary catalogs produced five cards from
Kakao and Tripadvisor, with Naver marked limited. A named Naver request
does not opt into fallback. No Seoul venue is seeded from marketplace data.

Worker d67ea727-0a17-49f7-b444-6dd3b4449d8a. Production returned 53 fresh
links at acceptance. Each city below is a single live CLI observation before
and after, using tools/market_pilot.py --pool. Wall time includes process
startup. Inference, mobile delivery and embedded images are excluded.
Concurrent upstream changes and network variance preclude a causal claim.

| Area | Seconds before / after | Live responses before / after | Cuisine labels before / after | Pool after |
| --- | --- | --- | --- | ---: |
| Ginza | 4.164 / 4.063 | 6/7 / 6/7 | 4 / 4 | 3 |
| Umeda | 3.454 / 3.559 | 6/7 / 6/7 | 5 / 5 | 7 |
| Taipei | 2.177 / 2.295 | 4/4 / 4/4 | 5 / 5 | 6 |
| New York | 5.061 / 3.802 | 4/5 / 5/5 | 5 / 5 | 32 |
| Seoul | 9.231 / 8.150 | 3/3 / 3/3 | 5 / 5 | 0 |

OMAKASE lacked a cuisine on both Japan requests. OpenTable returned an empty
list in Umeda. Resy was late in the baseline. In a further live Seoul run Naver
was limited. Kakao and Tripadvisor still returned five recommendations in
5.403 seconds. The matched Catchtable menu path was tested with fixtures.

## Regional directory verification, 2026-12-29 UTC

D1 and the 15 production endpoints agreed on 109 unique links, up from 53.
Japan has 23 across four areas, Taiwan 44 across eight, Seoul five from a
single site, and the US 37 across two cities. This is link coverage. Multiple
sites can still describe one restaurant. No full-list grant was added.
Check the Seoul verification timestamp after a scheduled run before relying
on unattended refresh. The initial five entries came from the public hotel
HTML fetched separately and processed by the same parser and D1 emulator.

One run per area before and after, five cards, one page, no embedded photos,
no backups or prefetch. Times use CLI elapsed_s, excluding process startup
and Muse. The after run for Seoul used the built bundle with Naver cooling
down. A slot is current if live, empty or shared. The number of distinct
primary cuisine labels in the top five and current slots were unchanged.

| Area | Seconds before | Seconds after | Additional listings before / after | Labels | Current slots |
| --- | ---: | ---: | ---: | ---: | ---: |
| Seoul | 5.587 | 4.406 | 26 / 31 | 5 | 2/3 |
| Taipei | 1.600 | 1.777 | 66 / 76 | 5 | 4/4 |
| Taichung | 2.104 | 1.628 | 39 / 44 | 4 | 3/3 |
| Kaohsiung | 1.850 | 1.972 | 39 / 42 | 5 | 3/3 |
| Ginza | 3.989 | 3.940 | 87 / 87 | 4 | 6/7 |
| Umeda | 3.045 | 5.071 | 71 / 69 | 5 | 6/7 |
| Kyoto | 2.701 | 3.527 | 40 / 44 | 5 | 4/6 |
| Shinjuku | 3.162 | 3.530 | 63 / 72 | 5 | 5/6 |

Median elapsed time rose from 2.873 to 3.529 s. In Umeda the enrichment
stage rose from 0.940 to 3.084 s while discovery fell from 1.300 to 1.254 s.
A second alternating market_pilot pass (cache off / on) measured Umeda
2.776 / 2.810, Kyoto 3.360 / 2.651, Shinjuku 3.219 / 3.381 and Taipei
1.971 / 2.003 s. These small, time-varying samples cannot establish speedup.
On six Kakao Seoul listings, reusing the same live Catchtable responses for
both matchers produced 0 / 6 before and 2 / 6 after. Four keyword searches
returned no items. This measures matches, not independently labeled recall.

### Branch feed operations

Use `node infra/pool/bootstrap-groups.mjs` to preview the release seed from the
reviewed group sites. With Wrangler on PATH, `--apply` can seed the same links
when a Worker cannot reach those sites. It does not add arbitrary URLs, change
an existing identity, clear an administrative hold or set the cron success flag.
The Worker continues to retry. Check `directory_diagnostic` for the last outcome
per feed. It stores a bounded category, never an upstream body or error string.
A failed check older than a successful verification cannot make a link stale.

Run `python3 tools/benchmark_directory.py --samples 3` from the repository root
for live measurements. The tool reports distinct names, including separate
branches of a chain, before ranking. It measures eligible directory links, not
seat availability, independent brands or marketplace completeness.

### First-party venue discovery

The five-minute job takes at most two due sources per tick. The four additional
Taiwan group pages supply branch names, area and inline links from matching
store cards. The district-only page requires a reviewed district mapping.
For individual venues, `independent.mjs` pins the market, cuisine, public name,
website and expected venue identifier. The first successful read can create a
listing without a D1 edit. The job cannot approve new unrelated owners. A
different shop ID, uncertain identity or redirect outside the approved site
requires review. A matching ID is not proof of independent ownership.

The two sites that returned HTTP 403 have a second official page (Sushi Seki
reservations and Four Seasons Seoul's Korean dining page). A repeated 403
backs off at least one day and retains the last validated listing. The Korean
page reconciles localized links by shop ID. A release read is independent of
Worker feed health. Never mark a cron job successful from a release read.

Run `node infra/pool/bootstrap-discovery.mjs` to preview successful reads.
Inspect skips on stderr and validate new link shapes against the Python
catalogs. The release command requires Node, curl and Wrangler on PATH.
Append `--apply` to repeat the reads and insert only successful matches into
the production directory. No schema migration is needed. A mismatch cannot
overwrite an existing listing or lift a hold. No reservation requests are made.

The benchmark's five-brand count folds known chain prefixes in the fixed
sample. It estimates brand variety, not ownership or guaranteed availability.
It should be reviewed when adding groups. Live recommendations still run
in parallel and can differ from a list of directory links.

### Production comparison, 2026-12-30 UTC

Same four areas and eight cuisines as the previous release. Three no-cache
HTTP reads per area. The response is filtered by the host's actual catalog
parsers. Directory median was 406.0 / 416.5 ms before / after. At least one
name matched 17 / 19 of 32 queries, five names matched 2 / 8, five estimated
brands matched 1 / 6 (additional single-sample baseline for brand counts).
Counts are candidate coverage, not hit rates for real traffic.

| Area | Links before / after | Five-name categories after | Link providers after |
| --- | ---: | --- | --- |
| Ginza | 6 / 15 | French | TableCheck 14, Ikyu 1 |
| Taipei | 19 / 28 | Steak | inline 28 |
| Seoul | 8 / 14 | None | Catchtable 8, TableCheck 6 |
| New York | 37 / 58 | Sushi, steak, Italian, French, pizza, seafood | Resy 34, OpenTable 18, Yelp 6 |

Taipei steak and New York sushi do not reach five estimated brands.
Independent discovery is still weakest in Taipei and Seoul. Shared platform
breadth remains seven. The D1 release read grew from 126 to 182 unique URLs.

One CLI run per side with fresh output directories, all platforms, five
cards, one photo requested per card and TABETAI_GOOGLE=0. Every run produced
five unique URLs and no missing cards. Upstream latency and rankings change,
so a single pass cannot establish causality or Muse host speed.

| Request | Seconds before / after | Top-five URLs retained | Main platforms before / after |
| --- | ---: | ---: | ---: |
| Ginza French | 3.71 / 2.91 | 5 | 3 / 3 |
| Taipei steak | 5.03 / 3.24 | 4 | 3 / 4 |
| Seoul Italian | 5.51 / 5.86 | 5 | 3 / 3 |
| New York pizza | 4.90 / 4.31 | 4 | 4 / 4 |

### Automated checks for restricted origins

The read-only GitHub workflow `directory-check.yml` checks five official
pages daily (Sushi Seki, Four Seasons Seoul, La Mercerie, Taïrroir and Howlin’ Ray’s). It has no deployment credentials. The Worker attempts direct
discovery first. On repeat HTTP 403 it may confirm existing identities from
the latest completed main-branch check (schedule or manual dispatch, within
36 hours). Each site needs its own successful versioned job. The Worker
compares the pinned listing and URL identifiers again in D1 and uses the
workflow start time. It cannot import a submitted URL or renew a closure.
A successful secondary check records `verified_action`, distinct from a
direct parse. Change the job version whenever the reviewed ID set changes.
If the anonymous GitHub API is unavailable, require a successful aggregate
result for the versioned run on the public workflow page. All five sites must pass
for this fallback. A missing, older or failed check leaves the last known data in
place and the feed on backoff. The separate release tool remains optional.


Sushi Seki and Howlin’ Ray’s are managed exclusively by the feed scheduler.
The generic link checker skips those origins so a second check cannot stale
a successful fallback. Feed counts reflect rows inserted or renewed, excluding
disabled entries and idempotent repeats. The version 2 verifier covers eleven
pinned links and can never enroll a new venue. Unrecognized sibling links are
left untouched. Monitor per-source outcomes separately from benchmark results.
