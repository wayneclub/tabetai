# Search and booking latency

Measured 2026-12-22 (cold cache, Shinjuku yakiniku, dinner, 2 people):
preview 2.80s and full `recommend` 29.4s over 121 cached pages before the
speed pass below; preview 1.35s and full 10.5s after it (106 requests,
including 5 extra target-day JSON probes overlapped with enrichment).
Ginza sushi measured preview 1.38s / full 14.7s at the intermediate step.
Stage timings now ship in the summary as `stage_elapsed_s`.

What changed, in impact order:

1. **Preview fetches page 1 only** of the vacancy + unfiltered searches
   (2 requests, not 6). Preview ranking was already provisional; the full
   run widens to 3 pages only when page 1 cannot fill top-5 + backups at
   the default thresholds.
2. **7-day availability uses the official vacancy JSON API**
   (`find_vacancy`, a few hundred bytes, 0.03s gate) instead of a full
   vacancy-filtered search page per day. Slots are filtered to the
   queried meal half-day; empty stays `unknown`, never "sold out". It is
   also more accurate: it found a 21:30 slot the search page missed.
3. **Enrichment is exactly the emitted 10 candidates** (was 12) and
   fetches only the queried meal's menu page (4 pages per candidate,
   was 5), falling back to the other menu page only when empty.
4. **Food-gallery pages and target-day slots overlap enrichment** for
   all 10 candidates; interior/exterior pages are primary-only and
   backup cards fetch food only (20 gallery pages, was 30).
5. **gzip** on every request (search page 268KB -> 32KB on the wire),
   start gate 0.2s -> 0.08s, in-flight cap 6 -> 12, all through the one
   shared client; a 401/403/429 remains a hard stop for the process.

Remaining floor: Tabelog HTML pages take ~0.5-1.5s each server-side, so
~100 requests at 12 in flight cannot go far below ~8-10s cold. Warm
cache (detail/menu/reviews/photos 12h) is near-instant for repeats.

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

**The first card shown to the user stays complete.** Gallery collection moves
after ranking but before rendering. With the default limit and a full pool,
10 candidates get score-relevant details, and only those ten rendered
cards (five primary and up to five backups) need galleries.
Tests check that each emitted HTML card includes the gallery when available
and that the ranking pass did not fetch any galleries. If the provider does not
return photos, leave the missing media out and report incomplete data rather
than invent it.

There is no dependency on JavaScript fetching or repainting a static card.
The seven-day primary preview remains the default. Use the existing
`--availability-days 1` only for an explicitly requested shorter preview.
The `gallery` command can fetch fresh photos for one venue without repeating
the full recommendation, and `vacancy --days 7` can show dates selectively.
If a card is already in chat, deliver any new findings in a subsequent
message, not by silently replacing the already delivered markup.
