# Search and booking latency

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
(the 0.08s start gate / 12 in-flight cap are unchanged).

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
client; 401/403/429 is a hard stop.

Remaining floor: ~40 requests at ~1s page latency and 12 in flight.
Warm cache (detail/courses/reviews/photos 12h, search 5min) makes
repeats and the preview-then-full flow much faster than cold standalone.

## Smaller first-pass preview

Use `recommend --date YYYY-MM-DD --time HH:MM --availability-days 1` for the
requested day only, then `vacancy --days 7` for the selected venue when the user
wants alternatives. The old default is still seven days. This changes preview
coverage only: the discovery pool, ranking, course selection, and existing
backup behavior are unchanged. The offline test with five primary results and
no initial day slots records 35 vs 5 single-page slot probes and identical
ranking. Those 30 fewer requests remove about 45 seconds of *request-start
spacing* when all probes would otherwise run. That is not a measured live
wall-clock saving, and it excludes enrichment.

## Next steps, in order

1. **Measure the critical path.** Record durations and counts for initial
   discovery, enrichment, availability, rendering, and the official-page
   handoff. Separate browser time from user login, review and confirmation time.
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
4. **Shorten booking handoff instead of accelerating submission.** Reuse the
   selected result and its official booking URL. Check only the selected time
   and party size; do not re-run the recommendation. Collect known details
   once and reconcile exact live time, price, fees, payment and cancellation
   terms on the official page. Keep confirmation and any authentication in
   the same session. If submission gets an ambiguous result, verify booking
   history before considering any retry. No repeated submit, hidden hold or
   reservation during performance tests.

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
in Muse and Dot before declaring it for either host. Never use stale slots to
satisfy the target; final confirmation remains on the official booking page.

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
