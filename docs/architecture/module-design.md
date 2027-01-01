# Module design and reduction plan

**Status:** Steps 1 to 8 are built. Rules for new code are in
[code standards](../development/code-standards.md). Counts were measured on 2026-12-29.

## What is wrong, measured

The layers are sound: no import cycles, and `tests/test_dependency_boundaries.py` holds the directions.
The cost is inside the modules, and in facts that are written down more than once.

| Finding | Measure | Effect |
| --- | --- | --- |
| Shared code asks for a platform by name | 119 names in 31 files outside `providers/` | A missed edit is silent. On 0bae67b `ratings.home` calls a Wongnai or OpenRice rating a Tabelog one |
| List platforms rewrote one workflow | `search`, `detail`, `enrich`, `gallery` and `menus` of eight adapters: 1,116 lines | A fix was made up to eight times |
| Food words are translated in many tables | More than 20 tables in code, five of them only to turn a cuisine into a platform's word | Coverage differs. Of 20 common Chinese food words, the Wongnai table lacks 11 and the Korean one 15. The core vocabulary knows most of them, but has Thai labels for 8 of 198 foods and Korean for 101 |
| Places are translated in many tables | About 15, in clients, adapters, accounts and `domain/destination.py` | A district known to one platform is unknown to the next |
| Disk caches are written separately | Five: `http`, `browser_http`, Naver, Yelp and Google facts | Expiry, damage and the no-cache switch are handled five times |
| Long functions | 27 pass 120 lines. `discover` has 743 and `enrich` 622 | Steps cannot be tested or changed alone |

Copied text and dead code are small: about 25 repeated blocks, and 11 unused names in 54 lines.
So the reduction comes from the rows above, not from a cleanup.

The 20-word check calls the tables directly. Muse usually sends a cuisine ID instead of the word, so
how often a user meets the gap is not measured.

## Target by area

### Platforms

- **Facts** shared across layers live in `knowledge/platforms.json`. Both `Profile.facts` and
  `domain.platforms.facts` read the same immutable record. Adapter metadata, rating scales and
  directory readers live in `providers/profiles.py`. Commands resolve readers through the registry.
  Shared decisions use capabilities and priorities without importing adapters.
- **Workflow** is written once, in `adapters/list_workflow.py`. An adapter supplies the request and
  the row. It is composition, not a base class: Tabelog or Ikyu keep a workflow of their own.
- **Requests** leave through `providers/transport/` only, and `tests/test_one_way_out.py` stops any other module that
  opens a connection. Platform clients use `transport/reading.py`, everything else `transport/web.py`. Two senders stay
  apart because their connection differs: `http.py` for Tabelog lists and photos, and `browser_http.py` for sites that
  answer only a browser. All of them space their requests in `transport/host_turn.py`. Shared field readers are in `clients/listing.py`.
- **Connections** are kept in `transport/connections.py`, for Tabelog, photos and every platform read
  through `web.urlopen`, account pages included. A request that changes something goes through `web.once`
  and is never sent twice.
- **Disk cache** is `transport/disk_cache.py`: key, age, damage, and `TABETAI_NO_CACHE`. Yelp's file of business IDs never expires, so it shares only the safe write.

### Knowledge

- **One food identity.** A word becomes a food ID in `domain/market_food.py`, and the ID becomes the
  market's word from the SQLite catalogue. A platform keeps only the words that differ from its
  market's, such as a facet name or page code. The optional market `queries` section holds local
  aliases and search words, including broad cuisine terms. Only entity labels and aliases enter
  the lexical menu matcher.
- **One place identity.** The same for cities and districts: names and aliases in one table,
  platform codes beside the platform. `domain/market_places.py` indexes 337 names for 121 places
  in ten markets. Dispatch uses a conservative subset. Ambiguous names, Japanese station geometry,
  account history and public Pool eligibility retain their own rules.
- **Rules are not names.** Allergens, raw food and heat stay in `domain/signals/` and may not be
  merged into search vocabulary: a wrong synonym there is a safety error.
- **One job, one module.** In `application/food/`, `request.py` joins a meal intent with the corpus and
  rules food out, `retrieval.py` finds foods and evidence, `planning.py` makes provider searches,
  `offers.py` judges one menu item and `evaluation.py` ranks the offers. `cards.py` hands them to the renderer.
- **Drafts stay out of the installed copy.** An install copies `src/tabetai` as it is, so unreviewed topics
  and labels live in `editorial/food-authoring/`, registered by one manifest. An installed
  `food resolve --allow-draft` reads only the generated shipped names.
  `retrieve`, `plan` and `evaluate` need a corpus and otherwise answer `corpus_missing`.

### Recommendation

`plan → discover → enrich → prepare → publish` is the public flow. Each call to `discover` or
`enrich` creates a fresh object. Read its `execute` method for stage order. Keep candidate
selection in `candidates.py` and post-selection evidence in `enrichment.py`. Route concurrent
reads through `reading.py` so these stages share scheduling and timeout behavior.

### Booking, accounts and personal records

- A booking platform supplies its answer in one shape, and `booking_compare.py` compares shapes.
  `compare_booking` and Hot Pepper's `booking_check` are split by step.
- Sign-in state, visits and points stay in `providers/accounts/`. No refactor changes how a cookie or
  token is stored or sent, and none is combined with another change.
- Every personal file is written through `storage/`, under one lock from read to save.

### Entry points, cards and languages

- `commands/arguments.py` owns `COMMANDS`. Each name pairs a parser builder with a handler in `cli.py`.
  Imports stay inside the functions, because every Muse call starts a new process.
- `_render_card` and `_write_compare` delegate each card section to a helper. The snapshot tests
  must give the same HTML.
- Interface text stays in `localization/`. Food names come from the food identity, not a second list.

### Services, site, tools, tests and skill text

- `infra/` reads the generated thin Worker projection; Python reads the exact SQLite catalogue from the same authoring authority.
- `site/` stays apart, and nothing in the runtime depends on it.
- `tools/` holds what a maintainer runs. A one-off trial is deleted when its result is written down.
- Tests check behavior through a module's public functions. 177 uses of private names tie tests to
  the inside of a module: replace them when the module is changed, not in one sweep. Shared fake
  catalogs move to one test helper.
- Skill text already has one owner per rule. A refactor does not edit it unless a command changes.

## Limits that Muse sets

| Limit | What the design does |
| --- | --- |
| Every call is a new process | No import of a platform that is not used. Warm import of `tabetai.cli` was 0.14 to 0.16 s and may not grow |
| The usual recommendation is two calls, and a detached run may stop between them | Keep the two-call flow, the files it leaves and the manual handoff |
| Files are copied, with Python 3.12+ and `curl_cffi` only | No framework, code generator or new dependency |
| Widgets cannot fetch, and a failed `<img>` leaves an empty box | Cards stay complete HTML with embedded images |
| Muse reads the JSON | Field names and meanings are a contract. Smaller code never changes them |

## Order

Each step is its own commit. The uncommitted work of the main folder was taken over on 2026-12-29.

| Step | Work | Waits for |
| --- | --- | --- |
| 1 | Shared list workflow for iFoodie, OpenRice, Wongnai, Kakao, Yelp and Tripadvisor | **Built** |
| 2 | One disk cache for `http`, `browser_http` and Google counts, and one safe file write, also for Yelp | **Built** |
| 3 | Split `retrieval.py` and `evaluation.py`. Leave drafts out of the bundle | **Built** |
| 4 | Steps 1 and 2 for Naver, Catchtable, inline and Google Maps | **Built** |
| 5 | Platform facts into profiles, then a test that refuses a new platform name in shared code | **Built** |
| 6 | One food identity: labels first, then one platform table at a time. Then places | **Built** |
| 7 | Split `discover`, then `enrich`, one step at a time | **Built** |
| 8 | Booking comparison, card sections, command table | **Built** |

Step 6 can change what a search finds, so it is a quality change and not a refactor. It is measured
on real searches before and after.

## Gate for every step

1. **Same results.** Run old and new code on the same inputs and saved answers, and compare output,
   requests, headers and errors. A difference is a bug or a separate, stated change.
2. **Same or fewer requests**, in the same order of priority, with the same pauses.
3. **Same or better speed**: time to the decision, to the finished cards, and the warm import.
   `tools/benchmark_mixed.py` compares two source trees.
4. **Same data quality.** The same places, and no field that was filled becomes empty.
5. The full test suite, and the built bundle run outside the checkout.

A step that fails a gate is reverted. Speed or quality improvements get their own commit and
measurement, so a gain cannot hide a loss.

## Results

**Step 1.** 36,705 generated searches and place reads gave the same rows, requests and errors in old
and new code. One real search per platform gave the same list and the same number of filled fields.
Single timings, old then new: Yelp 0.83 and 0.78 s, iFoodie 1.12 and 0.60, Kakao 1.71 and 1.42,
Wongnai 2.00 and 1.35, OpenRice 2.47 and 2.31, Tripadvisor 6.76 and 6.83. The old code always ran
first, so these show no slowdown and do not prove a gain.

**Step 2.** Old and new code wrote the same 460 files and read each other's, with the same results
for damaged files and with the cache off. Writing them took a median 138 and 141 ms, reading 22 and
24 ms. Four processes writing one file 1,500 times each never read a torn one. Google counts moved
to a folder beside the pages, so counts kept by an older version are read from Google once more.

**Step 3.** Generated meals gave 3,632 retrievals, plans, evaluations and call lists with no difference
between old and new code, in the same time. The longest function went from 292 lines to 119. The
installed knowledge folder went from 2.5 MB to 1.1 MB. An installed `food resolve --allow-draft` takes
0.5 s instead of 1.9 s. It no longer knows places, seasons and moods, which only `retrieve` used.

**Connections.** Two pools and two TLS contexts became one. A connection opened early was often thrown
away: a TLS 1.3 server sends session tickets after the handshake, which looked like a closed connection.
Against a local TLS server with 60 ms of delay, the first page took 168 instead of 198 ms, six pages
together 200 instead of 246 ms, and 6 handshakes instead of 11. No live site was measured.

**Step 4.** Naver pages through `collect`. Catchtable, inline and Google Maps page by their own rules,
so they share only the order, the field readers and the request. Only Naver had a disk cache of its own.
It now uses `DiskCache`, and the pause files use the same safe write. Catchtable and inline still keep
no answers on disk.

**Step 5.** Against `b1cd9cd`, 2,592 synthetic cases (17 platforms plus an unknown, paired across
JP, TW, KR and US with two rating-source settings) matched for ratings, badges, points and merged
fields. In 24 alternating runs per version of the two-batch `WholeRunTest` fixture with hash seed
zero, all ten names and ranks matched. Median times in ms, before and after, were 65.77 and 65.37
for warm CLI import, 114.31 and 114.23 to decision, 300.30 and 304.01 to command completion.
The last measure includes file polling at 10 and 20 ms intervals. No speedup or strict timing
parity is established. In a separate run ranks 6 and 7 swapped. Delaying detail 6 by 75 ms
reproduced the swap on both versions. These checks do not cover live HTTP headers or Muse latency.

**Step 6.** Search vocabulary revision 5 includes 64 market query rules across TW, KR, HK and TH.
A replay of 633 existing cuisine, place, region, Tripadvisor and Pool lookups against `a3c1bc6`
matched 621. All 12 differences corrected New Taipei or one of its eleven supported districts.
Live iFoodie search for ramen in New Taipei went from zero correct addresses out of five to five
(0.86 to 1.25 seconds). Country inference still excludes names shared with Japanese places.

Live CLI recommendation on 2026-12-29, cache disabled, one provider per run, five HTML cards
with one photo requested, old and selected implementation in seconds:

| Query | Before | After | Observed results |
| --- | ---: | ---: | --- |
| Bangkok Pad Thai, Wongnai | 7.716 | 7.917 | Same five in order. Keep the original provider spelling |
| Seoul sushi, Kakao | 7.655 | 7.486 | Same five in order |
| Hong Kong dim sum, OpenRice | 29.875 | 15.384 | One shared result. Two Western and one Japanese listing left the top five. One failed enrichment became zero |

The Thai-only trial took 18.928 seconds and the two-term trial took 21.379 seconds. The Thai-only
top five had a median of eight reviews against 28 for the original spelling. The shared Thai
translation remains available while Wongnai uses its proven spelling for this genre.
The selected runs returned 15 distinct names, all with ratings, review counts and photo links.
None returned recommended dish entries. Cuisine labels cannot prove a dish is on the menu.
These single trials include changing network and catalog conditions. They do not establish typical
latency, the cause of the OpenRice speed difference or a user preference for the new recommendations.

For a repeatable offline comparison, alternate clean Python processes using `a3c1bc6` and the
new source. Set hash seed zero, disable Google and caches, and run the `test_pick_options`
two-batch fixture with a fresh directory. Discard one warm-up per version. Across 24 runs each,
median warm CLI import was 66.89 vs 66.61 ms, decision 114.37 vs 113.08 ms and two batches
303.76 vs 263.33 ms. All ten ranks agreed. The fixture includes file polling and a scripted
host. It excludes actual model inference. Delaying detail 6 until the decision is a separate
regression test. IDs stay with their evidence when the display order changes. Ten distinct
restaurants may still produce twelve detail reads across two batches.

## Steps 7 and 8 verification

Baseline `f534b48`. The CLI now loads recommendation and account handlers on demand.
All 32 command help texts and root help matched. Five languages, 17 profiles, with and
without a photo and a priced course yielded 1,700 individual and 340 comparison HTML
files with identical hashes. No reservation was made.

| Market and query | Live search seconds, before → after | Five cards seconds, before → after |
| --- | --- | --- |
| Bangkok, Wongnai pad thai | 2.248 → 3.880 | 7.693 → 9.198 |
| Taipei, iFoodie ramen | 1.277 → 1.013 | Not measured |
| Seoul, Kakao sushi | 2.308 → 1.745 | 7.826 → 7.864 |
| Hong Kong, OpenRice dim sum | 3.354 → 3.169 | 14.228 → 13.938 |

These are single CLI runs without cache. All 15 recommendations matched by URL and rank,
rating and review count. One Thai display name varied. The runs used photo links and
exclude image transfer and Muse inference. They measure consistency, not user preference.

Running Bangkok again in reverse order gave 1.410 → 1.921 s and 7.659 → 8.214 s.
Replaying the same public responses in alternating processes (16 per version after warm-up)
gave median search 87.94 → 87.41 ms and recommendation 300.19 → 301.56 ms, including
parsing and card generation. The request URL sets and counts matched (one and nine).
The cause of the larger live gap remains unknown.

Using the step 6 scripted fixture for 60 alternating pairs after warm-up, median CLI import
fell from 67.88 to 54.92 ms. Decision and two batches after import took 113.13 → 115.99
and 261.94 → 265.11 ms. Including import in each sample gave 180.65 → 170.68 and
330.13 → 320.29 ms. All ten positions matched in every run. The fixture excludes
interpreter startup. No live Japanese search or host latency is claimed here.

## After step 8: preparation, publication and the recommend command

Baseline `b6489a1`. `prepare` went from 292 to 62 lines, `publish` from 286 to about 20 and
`_run_recommend` from 308 to 124. Background reads of the chosen places are one object (`_Reads`), the
text that the host writes is another (`_HostText`), and the restaurant record is built by five functions.
A judgement that several fields share, such as online booking, is made once for each card. The three files
are 112 lines longer in total: this change buys names and boundaries, not fewer lines.

2,500 invented recommendations with partners, Google facts, host text and failed reads gave the same
summary, cards, files and calls in both versions. Two batches took a median of 251.5 ms, against 251.6 ms.
No live search was run.
