# Cloudflare candidate directory and reviewed lists

The production tabetai-pool Worker and APAC D1 are separate from the v1 JP
single-restaurant index. The bundled reader enables broad mixed recommendations
in New York, Los Angeles and Taipei. Other cities and filtered requests stay
live. The development route matrix covers ten markets. It is not a data license.

## Production scope

The directory contains our selections of individual links from restaurant
websites. It stores a public restaurant name, our cuisine label, city scope,
official site and outbound link without tracking parameters, provider, internal
id and verification metadata. No marketplace result lists, prices, photos,
reviews, ratings, availability, personal records or preferences are stored.
No commercial source has a full-list grant. Yelp, Resy and OpenTable in NYC,
Yelp in LA and inline in Taipei are link destinations only. All eligible
catalogs still run live. Directory hits enter ranking by URL at freeze and are
reported separately in coverage.slots[provider].directory. Late reads are
discarded. A hit cannot certify coverage, dietary safety or availability.

The GET endpoint /v2/pool/US/nyc/all/tw returns 200 with sources, 204 for
missing data and 405 on writes. Requests contain only canonical market, city,
category and locale. The edge sees IP for rate limiting. Set TABETAI_NO_CACHE=1
or TABETAI_POOL_ORIGIN to an empty string to disable reads. The host stores
no shared DB. A test origin can exercise licensed full lists separately.

Cron runs at minute 17 of every UTC hour. After 12 hours it checks the exact
outbound link on the official page without redirects. A successful page
without the link invalidates the candidate. Transport errors never renew it.
Reads enforce 24 hours even if cron fails. Editorial review expires after 90
days for the initial batch. The sources.json manifest enrolls reviewed site links with verified=0.
Only a matching link on the restaurant site makes a candidate visible. A new
site or link must use a new listing key. Never accept submissions from a client.
The scheduler handles ten due sites per hour in groups of four. Attempt order
prevents dead links from monopolizing the queue. Review capacity before 100 sites.
At hours 00, 06, 12 and 18 UTC a separate feed reads the restaurant group's
[own directory](https://www.momofuku.com/). It can add previously unseen
OpenTable handoffs without a release, only for NYC and LA. Both the address
and link must identify the same city. Failed parsing cannot extend validity.
A missing branch in a valid snapshot is hidden. Existing identities cannot
change their name or URL through that feed. Its mf- key prefix is reserved.

Disable by setting enabled=0. The disabled row remains as a tombstone until
the review deadline to prevent reenrollment. Review both feed deadlines
before 2027-03-28 UTC. Each response includes up to 20 per provider and
80 total, interleaved by provider. The v1 deployment needs only upgrade.sql
before deploying the current directory Worker. Fresh databases use schema.sql.
Roll back the Worker if needed. Keep the additive attempts table in place.
See [storage review](rights.md) for source-specific decisions.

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
