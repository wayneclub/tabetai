# Search and booking latency

Historical baseline: the application performed serial network I/O. The renderers and score
functions are not the expected bottleneck. `recommend` can enrich up to 12
candidates at the default limit, including up to three gallery requests per
candidate, then check up to seven days for each of five primary results.
The baseline Tabelog client used a 0.2-second start gate (max 6 concurrent) within one
process. The external-menu fallback is a separate network path.

## Five-card reads and cross-platform directory reuse after decf13e

OpenRice, Kakao and Wongnai opt into gzip with limits on both wire and decoded bodies.
OpenRice reuses a complete shortlist entry for menu enrichment only when the POI ID
and locale match. Review reads and host pacing remain in place.

Live CLI samples below use one provider, five results, one photo link per card, no
Google supplement and no cache. Run order was baseline, candidate, candidate, baseline.
Each time includes command execution after loading the measurement harness. Single-page
search ran separately once per version, candidate first. Times are seconds.

| Query | Search old → new | Five cards old → new, pair 1 | Pair 2 | Requests per recommendation |
| --- | --- | --- | --- | --- |
| Hong Kong dim sum, OpenRice | 2.32 → 1.63 | 14.48 → 7.63 | 13.17 → 6.54 | 13 → 8 |
| Bangkok pad thai, Wongnai | 1.50 → 1.19 | 10.76 → 6.88 | 8.00 → 6.70 | 9 → 9 |
| Seoul sushi, Kakao | 1.40 → 1.20 | 8.09 → 7.24 | 7.07 → 7.05 | 13 → 13 |

OpenRice ranking and enrichment took 7.34 → 2.72 and 6.91 → 2.12 seconds.
Kakao still uses five panel and five review reads with the same host pacing.
All 15 URLs kept their positions across runs. Replaying the baseline provider
responses produced byte-identical HTML for all 15 cards. These samples do not
measure Muse inference, client image transfer, or typical production percentiles.

The production directory returned 58 current links across Ginza, Taipei, Seoul
and New York. Replay the same eight genres (sushi, ramen, steak, italian, french,
pizza, cafe, seafood) per area. A hit means at least one validated matching link
before live deduplication. Hits went from 0/32 to 11/32 (2, 2, 1, 6 in area order).
This is a fixed test matrix, not a traffic-weighted hit rate.

A separate local D1 trial enrolled eight more official links from `infra/pool/sources.json`,
verified the exact outbound URLs against the restaurant sites and checked expiry after
24 hours. Combining those results with the 58-link snapshot gave 17/32 matches
(4, 4, 2, 7). Only New York Italian reached five links. This trial deliberately
targeted gaps in that matrix. It is neither independent validation nor a production
count. The Worker must pick up the new manifest and verify links before serving them.

Live mixed recommendations with `--also all` added one inline link for Taipei
steak and one TableCheck link for Seoul Italian. Both retained all five ranks.
Taipei had four live slots plus partial Google Maps, Seoul two live slots plus
partial Naver, unchanged. A directory hit never counts as another live slot.
No Worker schema, cache lifetime or data retention changes are required.

## Request-reduction pass on main: 2026-12-22

These figures were measured on `main` before it was combined with the shortlist
and two-command flow. They are kept as history. The merged code no longer has
a preview stage, and reports `timings_s` instead of `stage_elapsed_s`.

Measured 2026-12-22 (cold cache, Shinjuku yakiniku, dinner, 2 people):
preview 2.80s and full `recommend` 29.4s over 121 cached pages before the
first speed pass; preview 1.35s and full 10.5s after it (106 requests).
After the second pass below: **preview 1.39s, full 4.95s cold standalone
(40 network requests)**, same query. Ginza sushi preview-then-full flow:
preview 1.50s wall, full 5.05s with search cache-hot (54 requests at the
3-day availability step; 2-day default cuts ~10 more JSON probes).
Stage timings ship in the summary as `stage_elapsed_s`, request counts as
`http_stats`. A 429 was observed once after repeated back-to-back
benchmark runs: the fix is fewer requests, never a higher request rate
(the 0.08s start gate / 12 in-flight cap are unchanged). `--muse-assist`
keeps its own measured 0.1s gate for that reason.

Second pass, in impact order (request count is the bottleneck: Tabelog
HTML pages take ~0.8-1.2s each, vacancy JSON ~0.5s):

1. **Gallery deferred by default** (-20 HTML requests). The detail page
   already embeds up to 8 hero photos for the strip; food/interior/
   exterior pages fetch on demand via `gallery` for a selected venue
   (`--with-gallery` opts back in). `gallery_status: "deferred"`.
2. **Embedded pickup reviews** (-10 HTML requests). The detail page
   embeds 3 reviews (title/rating/visit/excerpt); `dtlrvwlst/` is fetched
   only when they are missing. Excerpts are source-truncated as-is.
3. **Menu page fallback-only** (up to -10 HTML requests). It only decides
   the card when no priced course exists (menu-set fallback), or when
   menu text feeds a hard signal (AYCE filter, allergy/avoid/no-raw,
   preference matching) -- those queries still fetch it always.
4. **No search widening when ranks fill** (-4 search requests in dense
   low-rated areas). Pages 2-3 fetch only when page 1 of both searches
   cannot fill top-5 + backups, or budget/AYCE conditions starve the
   pool; threshold relaxation is disclosed as before.
5. **Availability preview 2 days** (target + next day; was 7), probed
   speculatively for all candidates overlapped with enrichment, which
   removes the post-ranking stage barrier (~2s tail). 7-day checks are
   on demand: `vacancy --days 7` for a selected restaurant
   (`--availability-days 7` opts back in). Target-day slots already
   seeded by the vacancy search are not re-probed.
6. **Compare card deferred by default** (Wayne's suggestion): options
   include "Compare these"; `compare` generates it only when tapped.
   It is local rendering (~0.18s wall including Python startup), so this
   saves a card presentation/token cost, not network time. Pick-for-me
   is still computed in `recommend`. `--with-compare` opts back in;
   `render-summaries` only refreshes an already-generated compare card.

First pass (still in effect): preview fetches page 1 only of both
searches; availability uses the official vacancy JSON API (meal-filtered
slots, empty stays `unknown`); enrichment is exactly the emitted 10
candidates; gzip, 0.08s start gate (0.03s JSON), 12 in flight, one shared
client; 401/403/429 stops the run. After a 429 the host may repeat it once, after the pause.

Remaining floor: ~40 requests at ~1s page latency and 12 in flight.
Warm cache (detail/courses/reviews/photos 12h, search 5min) makes
repeats and the preview-then-full flow much faster than cold standalone.

### After combining both branches: 2026-12-22

One cold run each of the two-call flow with a scripted host, five cards and
25 verified photos, 0.1 s gate, 12 in flight, machine load 14-20. Muse
inference, tool routing and publication are excluded.

| Query | Decision | Finish | Program total | Page requests |
| --- | ---: | ---: | ---: | ---: |
| Ueno ramen | 2.655 s | 0.719 s | 3.374 s | 15 |
| Kawaguchiko Station yakiniku | 2.653 s | 0.563 s | 3.217 s | 15 |
| Asakusa sushi | 3.182 s | 0.491 s | 3.674 s | 14 |
| Kyoto Station ramen | 2.669 s | 1.152 s | 3.821 s | 18 |

No run met two seconds and none was throttled. The vacancy API returned HTTP
400 for two of five dated venues. Those slots stay `unknown`.

### Request limit and shared pause: 2026-12-22

One 429 followed about six searches within a few minutes of testing, at the usual
pace. Its cause and the real limit are unknown. The next search, a few seconds
later in a new process, was answered. A 429 now starts a pause on disk that every
command respects: 60 s, then 5, 15, 30 and 60 minutes while limits keep coming within
30 minutes of the last pause, or the server's longer `Retry-After`. Requests limited
together count once. These lengths are choices, not measured limits.

### One choice for ranks 1-10: 2026-12-22

One cold run each with a scripted host that waits 1.5 s, then asks for the next
five at once. The host sees every eligible venue; seven are read before the decision.

| Query | Offered | Decision text | Decision | Finish | Ranks 6-10 ready to write | Page requests, first five + next |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Ueno ramen | 44 | 14,177 chars | 2.15 s | 0.10 s | 1.13 s after | 15 + 6 |
| Kawaguchiko Station yakiniku | 24 | 9,724 chars | 2.36 s | 0.88 s | 1.08 s after | 16 + 5 |

The second run chose an unread venue first. It was read in `finish`, which then
asked for its summary, and the cards followed in 0.14 s. The next five also add 25
photos, whether or not the user opens them. No run was throttled. Muse
inference on the longer list was not measured.

### Shorter path to the decision: 2026-12-22

Old (`341e589`) and new bundles, both precompiled, run in alternating order
with isolated caches. One run per version and query, scripted host waiting
1.5 s, 0.1 s gate, load 7-13. Finish excludes that wait.

| Query | Decision old | Decision new | Finish old | Finish new | Page requests, both |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ueno ramen | 2.48 s | 2.15 s | 0.24 s | 0.11 s | 15 |
| Kawaguchiko Station yakiniku | 3.27 s | 2.07 s | 0.24 s | 0.12 s | 15 |
| Asakusa sushi | 2.85 s | 2.08 s | 0.21 s | 0.10 s | 14 |
| Kyoto Station ramen | 2.25 s | 2.05 s | 0.24 s | 0.13 s | 18 |
| Ginza sushi | 2.31 s | 2.26 s | 0.24 s | 0.09 s | 10 |

No run reached a decision within two seconds. None was throttled, and all
cards had five verified photos. A host that replies instantly waits longer in
the second call, because photos and menus have no thinking time to overlap.

What changed, without more requests or a shorter gate:

- `tabetai.entry` answers the two host commands without loading the application.
- Connections open while modules load and while the gate holds a request.
- The requested cuisine list always takes the first gate slot.
- A partial course list is completed while the host decides, when the page
  language needs no translation.
- Without a date, one slow backup may miss the decision. The five leading
  restaurants never do.

What remains is mostly the provider: one list read, then restaurant reads that
depend on it, with the last of seven held 0.6 s by the gate. Starting pages
in a burst reached 1.97 s in one trace. It was removed because it raises the
short-term request rate, which this document rules out.

`PYTHONDONTWRITEBYTECODE=1` recompiles modules on every run. Unset it when timing.

### Time spent in the program itself: 2026-12-22

Ten offline runs each after one warm-up, no network, Python 3.14, load about 6.
Venues were fictional, so page parsing was timed separately on 60 saved pages.

| Step | Median |
| --- | ---: |
| Start Python | 0.028 s |
| Start Python and load the application | 0.149 s |
| Full `recommend --detach` to the decision, no network | 0.375 s |
| Parse one saved list page | 0.9 ms |
| Parse one saved venue page | 0.9 ms |

The live decision took 2.05-2.26 s, so a faster language can remove at most
about 0.4 s. Part of that already overlaps with opening connections.

## Smaller first-pass preview

Use `recommend --date YYYY-MM-DD --time HH:MM --availability-days 1` for the
requested day only, then `vacancy --days 7` for the selected venue when the user
wants alternatives. The default is now two days. This changes preview
coverage only: the discovery pool, ranking, course selection, and existing
backup behavior are unchanged. The offline test with five primary results and
no initial day slots records 35 vs 5 single-page slot probes and identical
ranking. Those 30 fewer requests remove about 45 seconds of *request-start
spacing* when all probes would otherwise run. That is not a measured live
wall-clock saving, and it excludes enrichment.

## Next steps, in order

1. **Measure the critical path.** Record durations and counts for initial
   discovery, enrichment, availability, rendering, and the booking step
   (either direct authorized API booking or official-page handoff, depending
   on provider capability and host—Muse AI or Gemini). All execution and user
   booking state remain local to each user's host environment with no central
   collection of user data. Separate transport/API
   time from user login, review and confirmation time.
   Report p50/p95 and requests per task on repeatable fixtures, then do limited
   read-only live checks. Do not record credentials, booking IDs, raw URLs with
   private query parameters, or dietary notes in traces.
2. **Cut requests before adding workers.** Prototype gallery loading after
   the shortlist or only for a selected venue. Three gallery requests per
   candidate are independent of the main score; first prove that removing
   them does not change ranking, card fallback or error handling. Persist no
   availability across runs; identical in-flight reads in one task may be
   coalesced. Directory metadata and verified booking URLs can be cached by
   provider separately from availability.
3. **Parallelize independent reads only.** Cross-provider reads are the best
   starting point if both integrations are authorized. For a single provider,
   keep one shared per-provider start-rate gate and a small in-flight limit
   (start with two only where supported); do not create separate limits per
   worker. Preserve ranking order on tie and merge partial failures explicitly.
   Use a deadline, stop on access denial or throttling, and never fall back
   to parallel bursts. This can overlap long waits but cannot eliminate the
   request-start spacing. Do not parallelize session-bound booking steps.
4. **Optimize booking execution and handoff safely.** Reuse the selected result
   and its verified booking target. Check only the selected time and party
   size; do not re-run the recommendation. Collect known details once and
   reconcile exact live time, price, fees, payment and cancellation terms before
   final confirmation. For hosts using authorized direct-booking APIs (Muse AI
   and future Gemini integrations) as well as browser-handoff flows, keep
   confirmation and any authentication in the same session. If submission gets
   an ambiguous result, verify booking history before considering any retry.
   No repeated submit, hidden hold or real reservation during performance tests.

Acceptance: compare old and new rank/course outputs, distinguish unknown
availability from unavailable, confirm no increase in provider request rate,
and measure time to first usable choices and time from selection to an official
booking confirmation screen separately. No server or MCP service is required.

## One-second response target

Separate **cached discovery** (a list of public restaurants) from **live
availability** (seats for a date/time/party size). A previous single-page
public search took 3.27 seconds in one cloud run. Neither the existing
multi-request Tabelog path nor booking confirmation has a proven one-second
end-to-end service level. Running independent reads concurrently does not
reduce the latency of the first required upstream call.

The opt-in snapshot lane is local and never waits for a provider:

```sh
python3 tools/tabetai_cli.py search --area 銀座 --genre sushi --locale en --limit 3 \
  --save-snapshot "$HOME/workspace/tabetai/ginza-sushi.json"
python3 tools/tabetai_cli.py search --area 銀座 --genre sushi --locale en --limit 3 \
  --snapshot "$HOME/workspace/tabetai/ginza-sushi.json"
```

The first command is a normal network fetch, not part of the local latency
target. The second requires matching discovery filters, accepts snapshots up
to 24 hours old, and returns a timestamp age. It never stores or returns
seat inventory, and refuses date/time/party-size filters. A cold, expired,
incompatible, or invalid snapshot yields an explicit cache miss, not
"no restaurants" and not an automatic live fallback. It may take longer for a
separate live check. The default search and recommendation are unchanged.

Acceptance gates: measure CLI startup and local query time separately from
host/model render time, report warm/cold results separately, and count what
fraction of actual user queries hit the cache. Verify the one-second target
in Muse AI and Gemini before declaring it for each host. Never use stale slots to
satisfy the target; final confirmation must match live availability.

Reference cloud-computer run, Python 3.12: one live snapshot fill took 3.34 s;
30 independent CLI processes each measured cache-hit p95 92 ms (max 94 ms)
and cache-miss p95 97 ms (max 108 ms). This includes Python startup and JSON
output, not chat, tool routing, network transfer to the user, or live inventory.

## Reused connections and complete cards

The public Tabelog transport now reuses a verified HTTPS connection within
one CLI process. It still sends one request at a time, with a shared start gate (see above),
spacing between request starts; it uses the configured proxy route and
never retries access denial or throttling. Only a stale connection that closed
before a response permits one paced retry. Redirects are checked against the
official HTTPS hosts. This is not a global limit across separate CLI processes.

In a cloud run of the actual Python discovery code, two public result pages
(40 parsed entries) used one TLS connection: the requests took 4.52 s and
1.09 s respectively. Those are observations, not a latency SLA. Connection
reuse does not speed the first cold connection or make a full query sub-second.

**Cards stay complete on score-relevant data; gallery is deferred.**
Hero photos embedded in the detail page fill the photo strip; the
food/interior/exterior gallery pages fetch on demand for a selected venue
(`gallery` command, or `--with-gallery` during recommend). Tests check
the deferred default (zero gallery calls, `gallery_status: "deferred"`)
and the opt-in path. If the provider does not return photos, leave the
missing media out and report incomplete data rather than invent it.

There is no dependency on JavaScript fetching or repainting a static card.
The availability preview defaults to 2 days (target + next day);
`vacancy --days 7` shows a wider window for a selected venue, and
`--availability-days 7` restores the old preview. The `gallery` command
fetches fresh photos for one venue without repeating the full
recommendation.
If a card is already in chat, deliver any new findings in a subsequent
message, not by silently replacing the already delivered markup.

## Muse shortlist request budget

Muse now explicitly passes `--backup-limit 0 --availability-days 1` for a
five-result request. The ordinary CLI default is no backups and two days. The ranking pool and course/review inputs stay unchanged, so this
reduces presentation and seat-probe work without changing the ranked five.
With a full candidate pool, it skips five galleries (15 HTTP pages) and up
to 30 day probes compared with the former host flow. This is a request-count
reduction, not a measured live latency improvement. Ranking enrichment still
loads up to 12 candidates and is a remaining source of latency.

The host uses a single recommendation invocation instead of a mandatory
preview-only run followed by another full run. Full cards use direct Tabelog
hero images rather than a wsrv proxy and JavaScript fallback. Offline tests
verify source markup and ranking/request counts; Muse image loading and
end-to-end latency still require host acceptance. These host instructions
supersede the older seven-day and complete-backup presentation guidance above.

## Phased candidates and image materialization

The former candidate path loads five fixed pages per venue: detail, courses,
recent reviews, lunch menu, and regular menu. Optional galleries add three
pages, and a missing menu may trigger a separate official-site fallback.
The six-worker executor is not a six-page request count.

The phased path keeps detail/courses/recent reviews for all candidates.
Menus can wait only when they cannot affect the selected course, meal-service
score, or preference/dietary/AYCE filtering. Otherwise the complete path is
retained before ranking. All displayed restaurants finish deferred menus
before translation collection. For 12 candidates and five displayed results,
the common eligible case changes 60 fixed page reads to 46 (36 + 10), saving
14 menu pages without shrinking the candidate pool. Fixture tests compare
rank, score, selected course, menu fallback and dietary/AYCE cases. This is a
request budget, not an end-to-end speed claim.

Photos already present on detail pages are reused and hash-deduplicated,
choosing the largest actually published variant. Lazy attributes and JSON
slash escapes are accepted; size URLs are never manufactured. With at least
five unique photos, no gallery page is requested. Otherwise a single mixed
photo-list page fills the shortlist; explicit `gallery` still offers the
three categorized collections. Generic photos are not mislabeled as food or
interior. Summary `photo_urls` includes detail-page photos as well as galleries.

`recommend --search-pages 1` explicitly narrows discovery to one page per
search pass (date-filtered and unfiltered passes may both run). The compatible
default remains three. Summary `discovery` records requested filters, actual
upstream area/query parameters, pool size and enriched candidate count;
`timings_s` separates discovery/preview, ranking enrichment, final menus and
photos/availability. These are local workflow durations, excluding Muse
reasoning, tool routing and publication.

After final HTML generation, `embed-images --summary <path>` downloads public
images through a pooled three-request, 0.2-second-paced image client. It
accepts only HTTPS on the Tabelog image host, verifies raster signatures,
limits each image to 1 MiB, each card to five pictures and 900 KiB for the whole file,
and the selected set to 60 sources/10 MiB accepted raw bytes. Output-local
image files are reused for 12 hours. Invalid, oversized, failed or over-budget
images are omitted rather than falling back to display-time remote requests.
Base64 is stored only in HTML; the compact response reports counts and paths.
Re-run after regenerating compare HTML; downloaded files will be reused.

Read-only check on 2026-12-22: a one-page Ginza/sushi query sent
`genre_name=sushi` and `tokyo/A1301/A130101`, parsed 20 rows, and kept five at
the search command's default rating threshold. One resulting restaurant's
detail page yielded eight distinct published 640px photos without gallery
requests. Five downloaded photos totaled 620,165 bytes; all five embedded
successfully (827,007 encoded bytes), with the shared hero reused in compare.
This verifies source access and generated HTML, not Muse CSP, host payload
limits, mobile layout or real host latency. Inline images require separate
Muse acceptance before claiming the broken-image issue is resolved there.

## Five-second check: 2026-12-22

Measured the current working tree using separate CLI processes, monotonic
wall-clock timing, a new isolated HTTP cache, and one output directory reused
for the warm runs. Query: Ginza + sushi, English, five results, no backups,
three discovery pages, no date or seat inventory request. Page transport used
six concurrent requests and the existing 0.2-second gate; the image client
used three concurrent requests and its existing 0.2-second gate. No pacing
limits were raised for the benchmark.

| Run | Recommendation CLI | Image embedding CLI | Total | Under 5 seconds |
| --- | ---: | ---: | ---: | --- |
| Cold cache | 11.2765 s | 5.2823 s | 16.5611 s | No |
| Warm 1 | 0.2373 s | 0.1928 s | 0.4318 s | Yes |
| Warm 2 | 0.2347 s | 0.1911 s | 0.4275 s | Yes |
| Warm 3 | 0.2390 s | 0.1971 s | 0.4377 s | Yes |

The cold run parsed a pool of 55 restaurants, enriched 12, and emitted all
five complete restaurant cards plus compare. All five restaurants had loaded
menus, no enrichment failures and no pending English translations. Each
restaurant card contained five embedded photos; compare reused the same
heroes. All 25 unique photos downloaded successfully (2,446,979 raw bytes),
and the six generated HTML files totaled 3,992,464 bytes. The cold run made
49 page requests and 25 image requests; each warm run made zero network
requests and reused all 49 cached pages and the output-local image files.

Cold first-preview generation took 1.363 s; this is provisional search-list
HTML, not the complete-card target. Cold pipeline timings were 9.001 s for
ranking enrichment, 0.653 s for final menus, and 0.001 s for photo/availability
assembly (detail-page photos sufficed, with no gallery calls). These internal
timings exclude CLI startup and the separate image download/embedding step.

Conclusion: this sample fails the five-second complete-result target on a
cold cache and passes for the identical fully cached query. One cold sample
and three warm samples do not establish p95 or an SLA across areas/cuisines.
The measurement excludes Muse tool routing, model work, uploading roughly
4 MB of HTML, host rendering/CSP, and any date-specific availability. It must
not be reported as a verified five-second Muse experience.

## Cold CLI measurements after adaptive discovery and inline delivery

Historical profile comparison before removing profile selection and preview cards.
Each sample starts a fresh process with independent page and image directories.
Ginza sushi, English, no date, five cards, no backups, five photos each and
five reused comparison thumbnails. No host render, model review generation,
translation work or live seat probes are timed.

| Configuration | Page requests | Cold seconds |
| --- | ---: | --- |
| Earlier standard baseline, separate embed step | 49 | 16.561 |
| Shortlist, review lists, gzip, 0.05 s image interval | 12 | 4.122, 3.531, 3.495 |
| Overview, 0.025 s image interval | 7 | 2.592, 2.620, 2.624 |
| Overview trial with 0.1 s page interval | 7 | 2.743, 2.829, 2.697 |
| Overview after batch update refactor | 7 | 2.766, 4.418, 2.662 |
| Overview after query plan extraction | 7 | 3.243, 2.614, 3.130 |

At the time the 0.2 s page interval stayed, because the faster gate did not
improve this sample. The later default is 0.08 s (see the request-reduction pass).
The final three runs downloaded 25 unique photos each. None reached two
seconds. During the 4.418 s run discovery plus preview alone took 2.736 s.
These samples do not establish a three-second guarantee. A separate earlier
Traditional Chinese shortlist run took 3.781 s with five pending translations.

Shortlist re-ranks list-selected finalists. Overview additionally uses three
rated samples from each restaurant page when available. Rankings can differ
from standard. Read the recorded per-venue sources before comparing
timings. Local batch injection of prepared test summaries took 0.192 s once,
and a separate comparison rebuild took 0.151 s using the same image files.

## Single delivery and dated availability

Run `python3 tools/benchmark_recommendation.py --out <new-directory>`.
Undated Ginza sushi took 3.498, 3.824 and 3.494 seconds with review lists.
A separate cold run with `--date 2027-01-15 --time 19:00 --people 2 --runs 1`
took 3.919 seconds. Two concurrent lists returned 34 unique rows. Of these,
19 met the default cuisine, 3.6 rating and 200 review thresholds. Eleven
showed the requested time and two also passed the thresholds. Five cards
contained 25 inline photos, with two requested times listed and three unknown.
A separate watch list of suggestions retains popular venues without a listed
slot. No reservation, scheduling, host delivery or agent text generation
was performed. This single dated run does not establish a latency guarantee.

## Local supply and tolerance

The recommendation reference is 3.5/100. Before requesting another page,
count same-cuisine rows with at least 3.4/80. Explicit minimums override
automatic relaxation for their respective fields. Local alternatives from
the fetched rows remain marked separately. A synthetic first page with
five matches at 3.4/80 and a next link stopped in one request. With explicit
3.5/100 floors the same catalog exhausted three pages and returned no matches.

One cold Hakone yakiniku run before tolerance took 4.225 s with one missing
photo set. After the change another cold run took 3.691 s with 25 photos
and five reused thumbnails. Both read the same single list page (14 rows,
13 cuisine matches), so the timing difference cannot establish a speedup.
One restaurant matched the tolerance and four were local alternatives.
The test excluded agent translation, host delivery and booking verification.

## Regional discovery cold matrix

Each run used a fresh Python process, fresh output and HTTP cache directories,
Traditional Chinese UI and Tabelog locale, no date, no budget, no dietary
requirements, and the regional option. To replicate a row, change area and
genre and supply a new directory for every run.

```sh
python3 tools/benchmark_recommendation.py --area 河口湖站 --genre yakiniku \
  --locale tw --lang zh-TW --regional-alternatives --runs 1 --out /tmp/tabetai-new-run
```

The first regional trial included optional restaurant website extraction.
Kawaguchiko Station took 5.580 s and Hakone took 9.303 s. General
recommendations now link to external sites and read menus from Tabelog
only. Explicit single-venue and menu-sensitive flows retain external lookup.
The following rows cover the subsequent matrix and a five-case repeat.
The repeat also checks explicit meal compatibility after enrichment.
No meal was specified for this matrix.

| Area | Requested | Original rows | 3.5/100 | 3.4/80 inclusive | Delivered | Seconds | Repeat |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: |
| Ginza | Sushi | 20 | 19 | 19 | 5 original | 3.619 | — |
| Shinjuku | Ramen | 20 | 19 | 19 | 5 original | 4.414 | 4.292 |
| Namba | Yakiniku | 20 | 15 | 15 | 5 original | 4.792 | 4.414 |
| Miyajima | Cafe | 20 | 2 | 5 | 5 original | 3.437 | — |
| Kawaguchiko district | Yakiniku | 14 | 0 | 0 | 2 original + 3 hoto | 4.235 | — |
| Kawaguchiko Station | Yakiniku | 4 | 0 | 0 | 2 original + 3 hoto | 3.957 | 4.187 |
| Mt Fuji Station | Yakiniku | 5 | 0 | 0 | 2 original + 3 udon | 3.725 | — |
| Fujiyoshida district | Yakiniku | 19 | 0 | 0 | 2 original + 3 udon | 4.429 | — |
| Hakone area | Yakiniku | 14 | 0 | 1 | 2 original + 3 soba | 3.874 | 4.305 |
| Arashiyama | Sukiyaki | 0 | 0 | 0 | 5 tofu alternatives | 4.563 | 4.461 |

Original rows are first-page observations before local genre checks. They do
not estimate the total restaurant population. Each run returned five cards,
three review excerpts per card, and a comparison. All 15 runs had zero page
and image cache hits, 25 distinct photo payloads and five reused comparison
thumbnails. Offline Pillow decoding succeeded for every embedded image.
Median CLI time was 4.292 s. No claim of a population percentile or a host
SLA follows from a small matrix. Each run still had 2–45 pending translation
strings. Agent text, publication, Muse rendering, and date checks are excluded.

The tolerance filled the Miyajima set but could not supply five qualified
originals in any of the six sparse cases. Use it as a paging signal. The
3.2/20 secondary cutoff and the two-original preference are pilot choices,
not estimates of customer satisfaction. The
architecture page describes regional food discovery.

## Food index and flexible discovery cold runs

Two consecutive passes used fresh processes and empty cache directories,
Tabelog tw, zh-TW, two people, no date, five cards, zero backups and embedded images.
Each run used tools/benchmark_recommendation.py with --regional-alternatives.
All 30 runs produced five cards with 25 distinct photos per run and five
comparison thumbnails. Pillow decoded each payload separately after timing.
Median wall time was 3.825 s, range 3.066 to 4.405 s. Earlier trials included
three incomplete cases in one 15-query pass, including two partial provider
responses. No guarantee applies to future upstream responses.

| Area | Genre | Pass 1 s | Pass 2 s | Original count (pass 2) | Alternatives (pass 2) |
| --- | --- | ---: | ---: | ---: | --- |
| Tenjin | ramen | 3.929 | 3.840 | 5 | None |
| Himeji Castle | sukiyaki | 4.023 | 4.044 | 2 | yakiniku, yakiniku, yakiniku |
| Kamakura Daibutsu | steak | 4.092 | 4.100 | 5 | None |
| Tokyo Skytree | shabu | 4.343 | 4.405 | 4 | sukiyaki |
| Nagoya Castle | yakitori | 3.437 | 3.406 | 2 | yakiniku, yakiniku, yakiniku |
| Osaka Castle | sushi | 3.443 | 3.451 | 4 | unagi |
| Senso-ji | italian | 3.647 | 3.886 | 5 | None |
| 富士山站 | yakiniku | 3.235 | 3.346 | 2 | udon, udon, udon |
| 河口湖站 | yakiniku | 3.336 | 3.435 | 2 | hoto, hoto, steak |
| Arashiyama | sukiyaki | 3.817 | 3.861 | 0 | tofu, tofu, tofu, tofu, tofu |
| Hakone | yakiniku | 3.066 | 3.723 | 2 | soba, soba, soba |
| Odori Park | sukiyaki | 4.154 | 4.040 | 4 | yakiniku |
| Ueno | shabu | 3.833 | 3.788 | 5 | None |
| Roppongi | udon | 3.947 | 3.606 | 4 | ramen |
| Hibiya | yakitori | 3.598 | 3.921 | 2 | yakiniku, yakiniku, yakiniku |

A staged Muse CLI test used a scripted host on Tenjin ramen. A valid reply
changed one of five picks from 20 candidates in 3.942 s total. No reply
used defaults in 4.633 s total including 0.507 s of waiting. This excludes
model inference, pending translations, host summaries and display. Overview
review samples are used when three rated excerpts exist. Recency is unverified.

## Assisted selection and HTTP pacing

A fresh process and empty page, image and translation directories were
used for each read-only trial. Each cell below is one observation in seconds,
including process launch and exit, five cards with 25 distinct decoded
photos and a five-image comparison. The scripted host returns placeholder
text and fixed choices. There is no model inference or publication in
these times. The default gate is 100 ms for assisted runs and 200 ms for
other commands. An explicit TABETAI_HTTP_INTERVAL overrides the default.
The image gate remains 25 ms. Both clients allow six concurrent reads.

| Query | Split 200 ms | Split 100 ms | Split 75 ms | 100 ms with 1 s choice, no prefetch | Same, four prefetched | One response, seven candidates at 100 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Kawaguchiko Station yakiniku | 3.571 | 2.643 | 2.456 | 3.781 | 2.991 | 3.038 |
| Tenjin ramen | 4.424 | 3.669 | 3.284 | 4.093 | 3.371 | 3.707 |
| Ueno shabu | 4.113 | 3.110 | 2.758 | 4.229 | 3.662 | 3.303 |
| Roppongi udon | 4.172 | 3.277 | 2.840 | 3.697 | 3.551 | 3.219 |

All four speculative reads matched in each delayed prefetch trial.
This favorable scripted case does not predict the hit rate for live decisions.
At 100 ms, expanding to 24 venues in Kawaguchiko took 6.804 s with 43
page requests. Expanding to 53 venues in Tenjin took 11.379 s with 89
page requests. Both fetched 25 images. Seven-venue trials fetched 35
images to overlap downloads with text collection. Neither client reported
401, 403 or 429 during these trials. This sample cannot establish a safe
sustained request rate. A blocked client stops queued reads at dispatch.

Reproduce one case with
`python3 tools/benchmark_muse_assist.py --out /tmp/new-run --area Tenjin --genre ramen --interval 0.1 --delay 1 --prefetch 4`.
Use a fresh output directory each time. For the station split trial use
`--area 河口湖站 --genre yakiniku --ids 0 4 6 1 8`. Use `--mode once`
or `--mode all` without IDs for the single-response experiments.
The benchmark verifies payload hashes. Separate Pillow checks decoded
the images after timing. Automated CLI inference was blocked by Meta
HTTP 402. Manual desktop trials returned five choices and summaries with
26 and 57 translations. Replaying those replies on matching fresh inputs
took 3.020 and 3.333 s, excluding inference and manual transfers.

### Single-response localization check

Run `tools/benchmark_muse_assist.py --mode once` with fresh output directories.
The driver echoes selected strings and does not measure inference. On the first
eight-area run, the seven-candidate batches for Kawaguchiko, Ueno, Nara Park
and Shibuya respectively had 23, 49, 20 and 9 unresolved menu/course labels,
plus 14, 10, 13 and 13 review titles. Do not compare totals against versions
that silently omitted foreign reviews.

A separate Muse desktop trial used the Nara Park attachment. The response
was still pending at 4.24 seconds and complete by 8.69 seconds after send.
Replaying it with identical input took 2.721 seconds including fresh retrieval
and five inline cards. Replay excludes model time. The host completed a
clipped headline with an unsupported closing day. The renderer now retains
the clipped source if the replacement loses the trailing ellipsis.

## Two-command host flow

The host previously started a background command, polled, read a file, wrote
and renamed a reply, then read another file. It now runs two blocking
commands: `recommend --detach` prints the decision, `finish` takes the reply
on stdin and prints the finished cards. An invalid reply is rejected while
the run keeps waiting. A run without a reply ends after 15 minutes.

- `SKILL.md` went from 95,976 bytes to under 8 KB. Booking and special-case
  rules moved verbatim to `references/`. It forbids web search during a
  recommendation. The old text did not. Whether Muse searched is unknown.
- Text for the host fell from 37–55 strings to 2–12 in Kawaguchiko, Kyoto
  Station and Ueno. A `/tw` label with distinctly Chinese forms is kept.
  Plain Han, kana, known machine artifacts and other scripts still go to the host.
- When the page is already in the UI language, menus load while the host
  decides. A diet, a dish or all-you-can-eat reads them first, because only
  dishes prove those. So does a requested meal when nothing but the lunch menu
  could show whether the place serves it. A preference about the room or the
  visit (quiet, private room, celebration) does not.
- The Tabelog seat overview for a date is read in the background. Each shop's
  own seat read waits for it, the decision does not. A refusal still stops the run.
- Tabelog course and menu pages that only the card needs go after reviews in
  the request queue.
- With `--look-for`, the choice waits for twelve review pages. Reviews are
  sampled after that wait, so every page that arrived meanwhile counts.
- With a diet or a preference, the dish names load at the start, beside the
  lists. The first dish check took up to a second of computing before.
- To time a first use, give each run an empty `TABETAI_CACHE_DIR`, and keep `TABETAI_PAUSE_DIR` on the account cache.
  `TABETAI_NO_CACHE=1` also stops requests for the same page from being shared,
  so runs with `--look-for` look slower than they are.
- Unclear labels in those late menus show provider text and
  are counted in `translation.source_labels`. Some stay awkward (塔拉巴蟹, 鴨う哪).
- Detail reads for well-reviewed originals start when the requested cuisine
  list arrives, without waiting for the other lists.
- A stalled socket gets one paced retry (5 s pages, 3 s images). An image
  previously held a run for 8 s. If every venue page fails, the error now
  names the cause instead of "No eligible candidates".

Interleaved cold comparison on 2026-12-22, same machine under heavy unrelated
load (load average about 23), scripted 2 s reply, 100 ms page gate. "Before"
disables only early details and late menus, so it excludes the prompt changes.

| Time to decision, s | Run 1 | Run 2 | Run 3 |
| --- | ---: | ---: | ---: |
| Kyoto Station ramen, before | 4.997 | 4.032 | 3.655 |
| Kyoto Station ramen, after | 2.882 | 3.271 | 3.642 |
| Ueno shabu, before | 3.886 | 5.575 | 5.532 |
| Ueno shabu, after | 2.909 | 3.451 | 2.921 |

Medians: 4.51 s before, 3.10 s after, with equal request counts and no 401,
403 or 429. Program time excluding the scripted wait stayed above 3.5 s in
every run under this load. The two-second target is not met. Provider response
alone was about 0.7 s for a list and 0.35 s for a detail page. No Muse inference
was timed: the CLI still returns HTTP 402. Reproduce with
`python3 tools/benchmark_muse_assist.py --area Ueno --genre shabu --delay 2 --out <new-directory>`.

## Mixed search across platforms: 2026-12-23

What `recommend --also all` does now: it opens the connections of the other platforms while the
program loads, reuses them, reads pages of certain places during the wait for the lists, and
leaves Hot Pepper's separate dish page until it is needed. The 2 s limit for the lists is unchanged.
[Multi-provider search](../architecture/multi-provider-search.md) describes the rules.

### Measured

One paired run on one machine, cold processes, no cache, version order alternating, 3 s between
searches. It was planned for ten areas and stopped after eight pairs, when Ikyu answered 403 to a
page read of the old version in Sakae. No live search followed. The two Fukuoka areas have no paired result.

| Eight pairs | Before | After |
| --- | ---: | ---: |
| Mean, s | 3.667 | 3.141 |
| Median, s | 3.516 | 3.146 |
| Slowest of eight, s | 4.707 | 3.967 |
| Requests | 91 | 103 |
| Platforms per five | 2.88 | 3.25 |
| Cuisines per five | 4.88 | 5.00 |
| Cards from Hot Pepper | 0 of 40 | 6 of 40 |

The ranking changed after this run: review counts and distance now compare between platforms, as in
[Ranking](../architecture/ranking.md#several-platforms). It has only been replayed on recorded pages, where
an Ikyu place led one of ten areas instead of none. 15 pages of new winners were not on record, so
that replay says nothing about speed or requests.

Seven of the eight areas were faster. Without the pair that met the 403, the means are 3.604 and
3.240 s. Eight pairs cannot support a p95. The extra requests are mostly the shop and course pages
of Hot Pepper winners. Four pages were read ahead for nothing.

A replay of recorded pages for all ten areas compared list limits. At 2 s no list was late. At
1.75 s one was, at 1.5 s four and at 1.25 s ten, each time with places lost, so the limit stayed.

The limit is 2.5 s since 2026-12-24. Ikyu is asked for its best reviewed places, and an area that nobody
asked for lately then took 0.9 to 2.4 s, over 2 s in two of seven. In 65 recorded searches ten lists of
three platforms came after 2 s, six of them within 2.5 s. A search still goes on as soon as all lists are in.

### Reproduce

`tools/benchmark_mixed.py` runs two source trees in turn and stops at a refusal. `--mode record`
and `--mode replay` use recorded pages. `tools/mixed_trace.py` records the stages from outside, so
the package holds no tracing code. Keep recordings out of Git.

```sh
python3 tools/benchmark_mixed.py --out <new-directory> --src before=<old-src> --src after=src --mode live
```

## Muse wait trials: 2026-12-25

Four changes were measured on this checkout with the Muse one-pass helper, cold
and without cache. Areas were 渋谷, 新宿 and 銀座, genre yakiniku. Old and new
alternated, three runs each, spaced about 25 s. Times are seconds from process
start. These figures stop at the program. They are not a Muse end-to-end time,
and most of the 40 common questions were run afterwards, with a script choosing the places.

A1, A2 and A4 were reverted. A3 was kept.

### A1. Muse early read during the Ikyu wait: reverted

The trial let the Muse path call `start_certain()` and start those restaurants'
reviews during the Ikyu wait. Ikyu stayed in the mix when its list arrived in time.

| Area | Run | Old decision | New decision | Old delivery | New delivery | Old req | New req | Old Ikyu list | New Ikyu list | Ikyu in old top 5 | Ikyu in new top 5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 渋谷 | 1 | 3.17 | 3.14 | 3.74 | 4.11 | 26 | 24 | 0.39 | 0.55 | yes | yes |
| 渋谷 | 2 | 3.22 | 2.86 | 3.95 | 3.46 | 25 | 23 | 0.57 | 0.43 | yes | yes |
| 渋谷 | 3 | 2.81 | 2.78 | 3.39 | 3.47 | 23 | 23 | 0.46 | 0.37 | yes | yes |
| 新宿 | 1 | 3.18 | 3.84 | 4.38 | 4.83 | 27 | 32 | 0.48 | 3.49 | yes | no |
| 新宿 | 2 | 3.15 | 2.95 | 4.28 | 3.94 | 26 | 27 | 0.46 | 0.50 | yes | yes |
| 新宿 | 3 | 3.31 | 3.36 | 4.09 | 4.42 | 25 | 29 | 0.56 | 0.47 | yes | yes |
| 銀座 | 1 | 3.93 | 4.74 | 6.26 | 5.60 | 34 | 35 | 2.08 | 2.47 | yes | yes |
| 銀座 | 2 | 4.55 | 3.72 | 5.13 | 4.58 | 28 | 31 | 0.46 | 0.42 | yes | yes |
| 銀座 | 3 | 3.56 | 3.17 | 4.24 | 3.73 | 28 | 28 | 0.50 | 0.41 | yes | yes |

Averages: decision 3.43 → 3.40, delivery 4.38 → 4.24, requests 26.9 → 28.0.
Medians: decision 3.22 → 3.17, delivery 4.24 → 4.11.

Most Ikyu lists arrived in about 0.4–0.6 s, so the wait was usually already gone.
On 新宿 run 1 the new Ikyu list arrived at 3.49 s, after the 2.5 s deadline, and
Ikyu left the top 5. Request count rose. No reliable improvement.

### A2. Hot Pepper request order: reverted

The trial started Hot Pepper shop, course and food pages before review pages and
later list pages. The 0.5 s average start gap stayed.

| Area | Run | Old decision | New decision | Old delivery | New delivery | Old req | New req | Old review wait | New review wait | Old Ikyu list | New Ikyu list | Top 5 same |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 渋谷 | 1 | 3.07 | 2.79 | 3.58 | 3.60 | 26 | 23 | 0.55 | 0.54 | 0.38 | 0.38 | yes |
| 渋谷 | 2 | 3.14 | 3.17 | 3.76 | 3.72 | 23 | 24 | 0.54 | 0.54 | 0.49 | 0.40 | yes |
| 渋谷 | 3 | 3.06 | 3.17 | 3.64 | 4.08 | 26 | 25 | 0.53 | 0.54 | 0.39 | 0.45 | no |
| 新宿 | 1 | 2.94 | 3.17 | 4.42 | 4.54 | 26 | 30 | 0.41 | 0.46 | 0.43 | 0.48 | yes |
| 新宿 | 2 | 3.27 | 2.85 | 4.41 | 4.57 | 29 | 26 | 0.49 | 0.27 | 0.39 | 0.58 | no |
| 新宿 | 3 | 3.13 | 2.90 | 3.87 | 3.84 | 26 | 26 | 0.30 | 0.55 | 0.42 | 0.47 | yes |
| 銀座 | 1 | 3.52 | 2.90 | 4.45 | 3.92 | 33 | 28 | 0.52 | 0.36 | 0.38 | 0.52 | yes |
| 銀座 | 2 | 4.46 | 4.39 | 5.34 | 5.80 | 29 | 33 | 0.04 | 0.54 | 0.43 | 2.76 | yes |
| 銀座 | 3 | 4.22 | 3.21 | 5.45 | 4.01 | 28 | 28 | 0.20 | 0.46 | 0.53 | 0.42 | yes |

Averages: decision 3.42 → 3.17, delivery 4.32 → 4.23, requests 27.33 → 27.00,
review wait 0.40 → 0.47.
Medians: decision 3.14 → 3.17, delivery 4.41 → 4.01, requests 26 → 26.

Paired delivery was faster twice, about the same three times, and slower four
times. Request count rose in three pairs. No reliable improvement.

### A3. Skip the Tabelog page-3 wait when page 1 is enough: kept

When the first Tabelog review page already had at least 10 useful recent reviews,
the choice did not wait for page 3. Page 3 was still requested when the date rule
asked for it. Review wait is the `REVIEWS wait end` interval.

| Area | Run | Old decision | New decision | Old delivery | New delivery | Old wait | New wait | Old req | New req | Top 5 same |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 渋谷 | 1 | 3.05 | 3.21 | 3.60 | 5.29 | 0.54 | 0.19 | 27 | 28 | no |
| 渋谷 | 2 | 2.99 | 2.72 | 3.51 | 3.65 | 0.55 | 0.26 | 27 | 25 | yes |
| 渋谷 | 3 | 3.29 | 2.94 | 4.15 | 3.53 | 0.27 | 0.49 | 24 | 23 | no |
| 新宿 | 1 | 3.49 | 3.63 | 4.45 | 4.40 | 0.17 | 0.20 | 27 | 25 | yes |
| 新宿 | 2 | 3.05 | 2.67 | 4.41 | 3.93 | 0.56 | 0.33 | 28 | 25 | yes |
| 新宿 | 3 | 3.20 | 3.16 | 3.90 | 4.52 | 0.55 | 0.24 | 26 | 27 | yes |
| 銀座 | 1 | 3.52 | 3.07 | 4.13 | 3.98 | 0.54 | 0.31 | 31 | 27 | yes |
| 銀座 | 2 | 3.90 | 3.05 | 4.77 | 3.68 | 0.45 | 0.41 | 30 | 29 | yes |
| 銀座 | 3 | 3.59 | 2.78 | 4.18 | 3.89 | 0.54 | 0.23 | 30 | 28 | yes |

Averages: decision 3.34 → 3.03, delivery 4.12 → 4.10, review wait 0.46 → 0.30,
requests 27.78 → 26.33.
Medians: decision 3.29 → 3.05, delivery 4.15 → 3.93, review wait 0.54 → 0.26,
requests 27 → 27.

Review wait dropped on 6 of 9 pairs. Delivery was faster on 5, about the same on
1, and slower on 3. 渋谷 run 1 new waited on a Hot Pepper course page that took
2.01 s after `decision`. Average and median request counts did not rise. Ikyu
stayed in every top 5. Kept.

### A4. List-only cross-platform matching: reverted

The trial proved a list match from equal names plus one local phone when
coordinates were missing. No name search was added. `also_on` is the delivered
top 5. A review merge is a delivered card whose review sources name more than
one platform.

| Area | Run | Old also_on | New also_on | Old merges | New merges | Old req | New req | Top 5 |
| --- | ---: | --- | --- | ---: | ---: | ---: | ---: | --- |
| 渋谷 | 1 | Araiya→TableCheck | Araiya→TableCheck | 0 | 0 | 28 | 23 | same shops; Hot Pepper 炭治郎 branch differed |
| 渋谷 | 2 | Araiya→TableCheck | Araiya→TableCheck | 0 | 0 | 22 | 24 | yes |
| 渋谷 | 3 | Araiya→TableCheck | Araiya→TableCheck | 0 | 0 | 23 | 27 | same shops; Hot Pepper 炭治郎 branch differed |
| 新宿 | 1 | Ushigoro→Ikyu, TableCheck | same | 0 | 0 | 27 | 28 | yes |
| 新宿 | 2 | Ushigoro→Ikyu, TableCheck | same | 0 | 0 | 28 | 30 | yes |
| 新宿 | 3 | Ushigoro→Ikyu, TableCheck | same | 0 | 0 | 27 | 27 | yes |
| 銀座 | 1 | TATSU→Hot Pepper; 巌流島→Ikyu | same | 0 | 1 | 31 | 31 | yes |
| 銀座 | 2 | TATSU→Hot Pepper; 巌流島→Ikyu | same | 0 | 1 | 33 | 28 | yes |
| 銀座 | 3 | TATSU→Hot Pepper; 巌流島→Ikyu | same | 0 | 1 | 25 | 33 | yes |

Across 9 runs each, delivered `also_on` links were 15 old and 15 new. Review
merges were 0 old and 3 new, all 銀座 にくTATSU with Hot Pepper, a pair the old
matcher already linked. Average requests: 27.11 old, 27.89 new. Delivered
matches did not increase. Reverted.

## Muse desktop, Ginza without a cuisine (2026-12-26)

An explicit request for any cuisine in a known area can use the assisted decision
and finish flow. It reads the area list without extra cuisine probes. Omit
`--genre` in `tools/benchmark_muse_assist.py --area 銀座 --also all --out DIR`
to exercise it with a scripted reply. This excludes inference and widgets.

The desktop request specified two people with no date or budget and asked for
source and timing diagnostics. Muse reported these relative times from file
modification and widget creation records. The message clock has second resolution.

| Event | Earlier run (s) | Assisted rerun (s) |
| --- | ---: | ---: |
| Initial failure | 8.6 | none |
| Decision / reply | absent | 9.8 / 13.7 |
| Last card rewrite or delivery | 37.5 | 14.9 |
| Last widget created | 40.4 | 19.7 |

The old 5.725 s covered only the ordinary recommendation after the failed
assisted attempt. The last photo write preceded the second render by 15.7 s.
The rerun used a single decision with no second render. It also had Ikyu available.
The five cards were present in the desktop accessibility tree by 31.4 s.
Widget creation, message delivery and visible images are separate events.
These observations are individual runs, not a latency distribution. The first
widget needed a retry, so the skill now requests tool loading alongside call 1.

A shorter follow-up asking for five fresh recommendations without diagnostics
produced a new delivery at 10.6 s and the last widget at 13.4 s. All five
HTML cards and picker options were observable by 19.0 s. A one-time Ikyu
permission prompt was resolved later. Its effect on background work is unknown.
This repeated query could benefit from caching and a shorter reply.

## Request spacing

Measured on 2026-12-28 from one home connection in one evening. Each step sent 12 requests at a fixed gap. The chosen
gap then ran longer, and every answer of the last run was checked for its real content. No step was refused.

| Site | Fastest step | Longer runs | Median answer, 0.5 s gap → chosen gap | Gap before → now |
| --- | ---: | --- | --- | --- |
| www.hotpepper.jp | 0.1 s | 100 and 60 at 0.2 s | 0.60 → 0.47 s | 0.5 → 0.2 s |
| www.tablecheck.com | 0.1 s | 100 and 60 at 0.2 s | 0.28 → 0.26 s | 0.5 → 0.2 s |
| restaurant.ikyu.com | 0.15 s, three connections | 40 and 60 at 0.25 s, two connections | 0.39 → 0.27 s | 0.5 → 0.25 s |
| www.google.com (Maps) | 0.2 s | 40 at 0.3 s | 0.61 → 0.48 s | 0.5 → 0.3 s |

A curl session answers one request at a time and all sites share it, so an Ikyu answer of about 0.4 s used to limit
Ikyu more than the gap did. Ikyu now takes a second session while the first is busy. Sites that were not measured keep 0.5 s. Tabelog has its own client and was not part of this.

TableCheck lists free seats on another host, production-booking.tablecheck.com, which had no gap at all. It answered
429 after several dozen requests in about half a minute, sent by repeated test runs. It now takes one every 0.3 s, and
a refusal stops the requests after it. That gap was used for only 17 requests, so its safe rate is not known.

Opening a connection to that host takes 0.43 s of a 0.65 s answer. A seat request changes nothing, so it now reuses a
connection. The kinds of seating are the same for every day and party, so a shop's booking page is read once.

| TableCheck, one shop | Before (2 runs) | After (1 run, with the gap) |
| --- | ---: | ---: |
| Day with seats | 1.8 s | 3.0 s (0.9 s in 4 runs before the gap) |
| Full day | 2.3 to 2.6 s | 2.0 s |
| Day not on sale yet | 4.3 s | 3.7 s |
| Three days in one itinerary | 5.1 to 5.8 s | 1.3 s |

A day with seats sends one seat request, which the gap does not delay. The booking page alone took 0.8 to 2.1 s.

These runs show no limit for a few minutes, not for a whole day. If a site starts to answer 403 or 429, raise its gap in
`_MEASURED_INTERVAL_S` first.

### Effect on a mixed recommendation

Seven areas, two people, `--also all`, without the disk cache. The old code always ran first in a pair, so a warm site
may favor the new one a little. The first three pairs ran before the review order below was changed, and one slow
old run (9.7 s) weighs on the mean.

| | Before | After |
| --- | ---: | ---: |
| Mean time (7 pairs) | 7.5 s | 6.6 s |
| Places with Google's star distribution (last 4 pairs) | 8 of 20 | 13 of 20 |

Google's newest reviews now wait behind the ratings. Google takes about 4.1 s for them, for 5
reviews as for 30, and in 18 traced runs none arrived within the 2 s that the cards wait for Google.

### The end of a recommendation

A command that had printed its cards stayed open until those reviews arrived, and a host that waits for the command
waited too. Without `--muse-assist` they are no longer requested: only counts kept from an earlier search are shown.
With it they are read as before, and the cards wait only for those that can still arrive.

| Five areas, one pair each, no disk cache | Before | After |
| --- | ---: | ---: |
| Last output | 7.1 s | 6.9 s |
| Command ends | 12.3 s | 7.4 s |

Two staged runs with a scripted host that took 6 s to answer (`tools/benchmark_muse_assist.py --also all`) showed the
newest reviews on 9 of 10 cards. The program itself took 5.0 and 6.1 s.

### Other platforms while the host chooses: 2026-12-29

About ten Yelp lookups started only after the choice, half a second apart, and the sixth offered place waited 4 s for a
free worker before its newest reviews were asked for. The five leading places are now looked up on the partners while
the host chooses, and eight places can wait for reviews together. Seconds from the answer to the cards, scripted host
that takes 6 s, empty cache, one pair each:

| | Before | After |
| --- | ---: | ---: |
| San Francisco sushi | 5.1 | 1.1 |
| Chicago steakhouse | 5.2 | 0.5 |
| Chicago steakhouse, own photos only | 4.9 | 1.7 |
| Seattle sushi, own photos only | 5.0 | 1.4 |
| Taipei hot pot, own photos only | 2.6 | 0.7 |

A place chosen from below the first five is still looked up after the choice.

### OpenTable photos while the host chooses: 2026-12-29

OpenTable takes one request every 0.5 s, and each restaurant needed three: its page, its reviews and its photos. Only the
first two help to choose, so the photos now load after the candidates are out. Seconds to the candidates, empty cache,
one row per pair:

| | Before | After |
| --- | ---: | ---: |
| San Francisco sushi | 7.5 | 5.1 |
| San Francisco sushi, again | 7.4 | 5.3 |
| Philadelphia steakhouse | 7.0 | 6.2 |

The time from the choice to the cards did not change (5.0 to 5.4 s). Where the same restaurant was shown, it had as many
photos as before.

### Newest reviews while the host chooses: 2026-12-29

The newest reviews take about 4.1 s but waited for their turn behind the quick lookups, so they left 3 to 4 s after the
candidates were out. They now go first for as long as the host is choosing. The next batch keeps the old order.

Seconds from the host's answer to the first cards, with a scripted host that takes 6 s, an empty cache and one pair each:

| | Before | After |
| --- | ---: | ---: |
| Ebisu yakiniku | 3.1 | 1.5 |
| Umeda sushi | 2.4 | 0.1 |
| Seattle sushi | 5.4 | 5.2 |
| Kaohsiung hot pot | 4.1 | 2.7 |
| Taoyuan hot pot | 4.2 | 2.9 |
| Hsinchu hot pot | 4.1 | 4.5 |

Every process on a machine shares the spacing to Google. A second program that also asks Google was seen to stretch the
gap from 0.3 to 0.9 s, which delays the cards by many seconds and can leave out star distributions. Stop other
searches before timing one.

`booking-check` does not stand in that line (`host_turn.in_front`). With eight programs of a survey running, each of its
requests to Google waited 2 to 3 s for an answer that takes 0.4 s. It now goes next, and every later request of the others
moves back by one gap, so the host gets no more requests over the length of the line. Its own requests keep the gap. For
a moment two requests can be closer together. A host that limited requests, or is asked one at a time, keeps one line.

### Korea's partner lookups: 2026-12-29

Catchtable calls start at least 0.5 s apart, so looking up five cards takes about 4 s. The lookups began after the
final ranking and the cards waited for them. They now begin as each leading place's page arrives. The spacing and
the number of calls did not change. Countries with other partners still wait for the choice.

Seoul, five cards, `--also all`, empty cache, no host, two alternating pairs on a machine under heavy load:

| | Before | After |
| --- | ---: | ---: |
| Total | 8.2 s, 7.4 s | 6.1 s, 5.9 s |
| Waiting for photos and availability | 4.2 s, 3.7 s | 2.0 s, 1.8 s |
| Catchtable calls | 8, 8 | 8, 8 |

The same five restaurants came back each time. With a scripted host that took 4 s to answer, the wait after the
choice fell from 1.0 s to 0.02 s in one pair. The rest of that stage waits for Google's newest reviews.
Repeated runs with a new cache directory forget the pause after a 429, and Naver refused one such run. Set
`TABETAI_PAUSE_DIR` to the account cache (`~/.cache/tabetai/http`) for such runs, as the benchmark tools do.

## Persistent directory and date-specific hours, 2026-12-29 UTC

The four-area, eight-genre matrix above used three public reads per area before
and after the update. The median was 370.5 → 378.5 ms. At least one name was
present in 11 → 17 cases and at least five in 1 → 2. The five-name groups were
New York Italian and sushi. The latter contains two brands. Across the four
areas there were 58 → 70 validated links. Distinct editorial cuisine labels
in Ginza, Taipei, Seoul and New York changed from 4/8/6/19 to 6/10/8/20.
This includes an operator bootstrap from two restaurant group sites after the
first scheduled attempts failed. It is not all automatic growth.

Single mixed runs with Google review enrichment off and one photo link per card
took 2.95 → 3.42 s in Taipei (steak) and 5.17 → 5.18 s in Seoul (Italian).
Taipei retained four restaurants and four top-five platforms. Seoul retained
all five in order and three platforms. All cards were delivered. The same
four live plus one partial and two live plus one partial slots respectively
were observed. These are separate network samples, not evidence of a speedup.

For the January 1 visit in the Maps sample of ten Ginza sushi and ten Taipei
cafe results, two listed a day off, three had special hours, fourteen warned
of possible changes and one lacked usable date-specific information.

## Selected-menu local optimization: Phase 1 candidate (2026-12-31)

An offline comparison against `b5dfdcb4` used 15 repetitions per checkout,
resetting caches between repetitions. Run `python3 tools/benchmark_menu_phase1.py
--checkout /path/to/baseline --runs 15` and repeat for the candidate. Provider
responses and raster menus are controlled fixtures; socket connections and DNS
are blocked. The timings are local milliseconds, not live provider or Muse
latency. Response-body bytes exclude request and response headers.

| Scenario | Requests old → new | Body bytes old → new | New visual tiles old → new | Pending translation fields old → new |
| --- | ---: | ---: | ---: | ---: |
| iFoodie cold dish + board lists | 4 → 4 | 1,089 → 1,089 | — | — |
| iFoodie warm lists | 2 → 0 | 80 → 0 | — | — |
| Complete native menu, explicit locale, two exact labels and one unknown | 0 → 0 | 0 → 0 | 0 → 0 | 3 → 1 |
| Complete native menu, warm | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| Raster menu cold | 2 → 2 | 461,977 → 461,977 | 2 → 2 | 1 → 1 |
| Raster menu unchanged | 2 → 2 | 461,977 → 0 | 0 → 0 | 0 → 0 |
| One changed raster page, price only | 2 → 2 | 461,978 → 230,989 | 1 → 1 | 0 → 0 |
| Raster menu display-language change | 2 → 2 | 461,978 → 0 | 0 → 0 | 1 → 1 |

Counts were the same in all 15 repetitions. The unchanged raster local
processing p50/p95 was 24.477/25.154 ms before and 4.507/5.679 ms after.
Conditional 304 responses still require requests. Sources without usable
validators use bounded full reads; PDF assets retain the existing read path.
The iFoodie empty-tail reuse expires after five minutes; a failed or ambiguous
page cannot seed it. Selected-only provider detail tests demonstrate omitted
review calls or operations without changing ordinary detail behavior. No
provider timing, real host image reading, token consumption, cross-user cache
hit rate, or all-market inventory coverage is established by these results.

## Round 2: data-quality gate before request reduction (2026-12-31)

Local candidate based on pushed `1c447f4f`. Freshness, source and channel
identity, prices, explicit unresolved translation and mixed-source coverage
were checked before comparing performance. A staged CLI fixture preserved a
native starting price and add-on price separately from the image-derived
price. Declining an uncertain translation kept the original, marked it
unresolved and did not cache it; the next selected run reused the image and
requested only that unfinished field. An omitted stale asset remained a link,
not current price evidence. Reading a stale native snapshot may require a
refresh by design, even if that costs more requests.

Fifteen runs per checkout using the same offline Phase 1 benchmark kept every
request, response-body-byte, new tile and pending-field count unchanged. For
example, a warm two-image menu still sent two conditional requests with zero
body bytes and no new visual or translation jobs. One changed page still used
230,989 body bytes, one new tile and zero repeated translations. Local warm
image p50/p95 was 4.285/4.911 ms before and 4.543/8.408 ms after; the extra
quality checks are not claimed as a local speedup.

A separate 15-repeat TheFork fixture used the recorded one-photo overview
advertising six photos, plus five synthetic uniquely identified remaining
rows. Only the single verified selected tail was conditional on the new
five-minute cache, not the overview or a multi-page/partial source:

| Selected tail | Requests before → after | Body bytes before → after |
| --- | ---: | ---: |
| Cold | 1 → 1 | 708 → 708 |
| Warm at 299 seconds | 1 → 0 | 708 → 0 |
| Expired at 300 seconds | 1 → 1 | 708 → 708 |

Counts were identical across all repetitions. Source-type, changed scope,
errors, uncertain total, duplicate/missing IDs, no-cache and expiry have
separate fixture tests. Neither comparison used real provider latency, paid
Muse requests, measured tokens or a production cache population. Broader
shared storage, cloud changes, rights evaluation and actual live coverage
remain outside this candidate.

## P2 local market-pack canary: capacity and disconnected reads (2026-12-31)

**Historical offline fixture.** The SQLite architecture replaces this per-market JSON experiment; these numbers are not the current packaged format or network contract. See [one SQLite release](../architecture/food-knowledge-releases.md).

The compatibility and input-validation gate passed before these measurements.
Two independent builds from the same explicit time and sequence produced
identical canonical bytes and hashes. The local staged CLI matched 40 legacy
(no-flag) JSON responses across JP/US/KR/TW and five display locales; the 40
opt-in responses retained the observed content after adding explicit source,
release and label/profile provenance. A separate test matrix covers all 14
legacy markets and five locales. The optional topic guide, unavailable
market, invalid manifest and absent source were exercised with external
DNS/socket connections blocked. Existing v2 topic trend policy remains
unchanged without the opt-in flag. No new culinary claims were approved.

| Artifact | Exact raw bytes | Selected cold bytes (core + market + manifest) |
| --- | ---: | ---: |
| Manifest | 2,019 | — |
| Global core | 65,085 | — |
| JP | 2,802 | 69,906 |
| US | 8,518 | 75,622 |
| KR | 11,548 | 78,652 |
| TW | 8,834 | 75,938 |

All files total 98,806 raw bytes. The local Node fixture's individually
compressed gzip bodies total 29,490 bytes (Python gzip level 6 independently
yielded 29,689); compression is a sizing exercise, not an enabled network
transport. The installed-layout bundle remains the compatibility baseline
plus two runtime modules: 385 → 387 regular files; 6,430,558 → 6,471,334 raw
bytes (+40,776); deterministic normalized tar+gzip 1,851,550 → 1,861,928 bytes
(+10,378). Knowledge directory bytes are unchanged (22 files, 1,610,128 bytes).
No generated canary artifact is installed or committed.

Fifteen isolated local-reader repetitions per market, with fresh private
cache on cold reads, measured exact fixture response bytes and local wall
time. Cold selects one core and one overlay (three reads with manifest).
Warm same-market selects one conditional manifest (304, zero body bytes and
zero artifact reads). After loading JP, switching to US/KR/TW reused the
core and read only the chosen overlay (two reads with manifest; 8,518 / 11,548 /
8,834 body bytes). This is local fixture work, not actual HTTP transfer.

| Market | Cold p50 / p95 (ms) | Warm p50 / p95 (ms) |
| --- | ---: | ---: |
| JP | 17.699 / 20.086 | 13.922 / 14.577 |
| US | 18.034 / 19.117 | 14.357 / 14.794 |
| KR | 18.560 / 19.827 | 14.316 / 17.251 |
| TW | 18.190 / 20.576 | 14.318 / 15.629 |

All four markets occupied 99,366 bytes across nine regular managed cache
files in the fixture (4 MiB cap). One separately traced cold/warm read per
market allocated approximately 0.77–1.07 MB of incremental Python memory;
this is not full process RSS. The no-cache case read the already-recorded
trust ledger without writing, fetched three local bodies, and left prior
cache bytes unchanged. Physical cache GC, a reviewed publication/record
withdrawal service, actual network timing and actual model token usage
remain unmeasured or unimplemented; no new cloud service is required or
active for this canary.


## SQLite food catalogue: local measurement (2027-01-01)

The generated immutable database is 2,310,144 raw bytes (764,633 gzip9),
plus a 412-byte descriptor. It contains 3,322 canonical entities, 3,477
source references, 24,019 lookup edges, 14 markets, 202 origin profiles
and 13 context rows. On the development Mac (SQLite 3.54.1, OS cache warm),
fresh verified open/point lookup/close median 2.075 ms; 100 lookups 3.952 ms;
selected market and pick profiles 2.369 ms; core/routing 8.303 ms. Warm
point lookup median 0.0194 ms, selected market/profile 0.113 ms. Exact SQL
plans use the lookup primary key and reference/entity rowid rather than a
full name scan. These are observed local fixtures, not live latency or a
cloud cost estimate. The indexed SQLite asset is larger compressed than
the former flat JSON; it reduces repeated parsing and enforces identity/
source boundaries rather than promising a smaller distribution archive.
