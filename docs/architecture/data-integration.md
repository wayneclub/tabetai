# Cross-platform restaurant data

Combined recommendations and booking comparisons share a projection for Tabelog,
TableCheck, Ikyu and Hot Pepper. This contract supersedes the original venue sketch
in [multi-provider search](multi-provider-search.md). The examples below are historical
observations. The rollout sample and live latency checks remain open.

## Problem

A single restaurant can offer different courses and seats on each site. A link
alone cannot explain those differences. Prove the branch before filling missing
facts, and keep the seller attached to every offer.

## What was measured

Tabelog: 71 restaurant pages saved on one computer, mostly Tokyo. No new requests.
The others: up to nine restaurants each in Ueno, Kurashiki and Kichijoji, read live.
These samples are small and not random. They show direction, not rates for Japan.

| Fact | Tabelog (71) | Hot Pepper (9) | TableCheck (8) | Ikyu (single-venue) |
| --- | --- | --- | --- | --- |
| Address | 71 | 9 | Yes, shop page | Yes (JSON-LD) |
| Phone | 70 | 9 | Yes, shop page | Yes (JSON-LD) |
| Position | 71 | 9 | List row and shop page | Yes (JSON-LD `geo`) |
| Hours | 67 | Not read | Not read | Not read |
| Budget | 71 | 0 | On some list rows | Price range (JSON-LD) |
| Photos | 71 | 9 | Yes, list row and shop page | Yes (JSON-LD + `og:image`, up to 8) |
| Rating and reviews | 70 | None used | None used | Yes, its own scale (not ranked) |
| **Courses** | **21** | **9** | **Yes, shop page, with dishes and terms** | **Yes (`ReservableItemsSearchPlans`, with cancel policy)** |
| Takes online booking | 44 | Yes, with login | Yes, as a guest | Yes, with login |
| Seat times for a day | Yes | Open days only | Yes | Yes (`GetTimes`) |
| Time to read one restaurant | Not measured here | 3.2-5.4 s, three requests | 1.0-3.5 s, one request | Public detail + GraphQL plans/times |

What follows from this:

1. **The gap is courses and booking**, not photos, phone or address. Filling those
   for a Tabelog restaurant would add almost nothing.
2. **A restaurant found only on TableCheck has everything but ratings and hours.** The first
   count read its booking page (3 of 8 with courses, no address or phone). The shop page
   gives both, and six Roppongi shops read from it all had courses and a phone.
3. **Reading a full second page costs seconds.** It cannot happen for all ten
   candidates before Muse chooses.

Not measured: how often a chosen Tabelog restaurant has a proven match elsewhere. The
value of this plan depends on it, so stage 0 measures it first.

## Fixed before integration

Integration would have spread these faults. All three providers now use the same words
for a course (`name`, `meal`, `price_jpy`, `summary`, `photo_url`, `url`) and a dish
(`name`, `price_jpy`, `desc`, under `menu`):

| Fault | Now |
| --- | --- |
| Prices, texts and photos of other platforms' courses had names the cards do not read | Shown. An unknown price, or 0 for holding a seat, is absent |
| Their dishes were under a name the cards and the diet check do not read | Hot Pepper dishes reach both. TableCheck has no separate menu |
| Each Hot Pepper course was read twice, and its title carried the link of the course before | Read once, with its own link |
| With prices known, a drinks plan could become the recommended course | Drinks with separately ordered food do not count as a course |
| A lunch-only course from another platform could be picked for dinner | The name decides the meal, by one rule for all three |

On the TableCheck booking page a "course" could be a seat reservation only. The shop page
does not list those.

## Rules

1. **Match first.** Only `same_place` returning `True` joins two pages. A possible match
   shares nothing.
2. **Every joined fact keeps its source**: value, provider, page and time read.
3. **Two kinds of data.** *Facts* describe the restaurant and have one answer. *Offers*
   are what one platform sells and are kept side by side.
4. **Fill, never overwrite.** Another platform supplies a fact only when the main one has
   none. A read that failed is "not read", never "none".
5. **Never mix inside an offer.** Course, price, seats, card rule, cancellation and
   booking link come from the same platform.
6. **Never average.** Ratings are not converted or joined. Ranking uses only a place's
   standing on its own platform. See [Ranking](ranking.md#several-platforms).
7. **Silence is not proof.** No course seen is not "no courses". No allergen named is
   not "safe".
8. **The wait is bounded.** Lists have until 2.5 s after the start. Later ones are left out.

## Discovery and identity

Each provider can contribute independent restaurants. A listing still needs
evidence that it fits the search. Skip previously shown restaurants, also
under another platform's URL, and collapse confirmed duplicates only. Keep similar names and unresolved addresses as
separate candidates without sharing offers. Every listed place then competes for
the cards as described in [Ranking](ranking.md#several-platforms). No platform has
turns or reserved places. `elsewhere` names up to three that were not chosen. A
picked restaurant comparison only enriches that restaurant.

## Identifying a picked restaurant

Keep the display name for the user. For lookup, pass the original Japanese
label (`name_ja` or `venue_alias` where available), then retain other explicit
spellings for comparison. A detail page can put the two names together.
Normalize width and punctuation without discarding branch evidence.
Keep documented cross-script brand readings and equivalent branch spellings
in `domain/venue_aliases.py`. An identical full name within five metres is the
same shop even when the last street number differs, unless both phones are known
and disagree. The Tabelog address is then shown (`MAINTAINED` in
`domain/venue_data.py`), and `conflicts` keeps every seller's version.

- Equal names within 50 m, or the same named branch within 300 m, can match.
  Similar names within 300 m need the same normalized Japanese phone number.
- A hotel after `／` or a kind around a name in `「」` is not part of the name:
  `花暦／ホテル` equals `和食「花暦」`. Only the whole remaining name counts, never a part of it.
- The TableCheck list has no phone. A picked restaurant comparison reads the shop page
  of a similar name nearby to get it. The first batch does not.
- With missing coordinates, require equal names, a shared phone and a matching
  Japanese street and three-part block. Unknown address formats supply no proof.
- A floor range such as 1-2F includes each of its floors.
- Reject conflicting named branches, wards, floors, other comparable block numbers or
  a distance above 300 m. Shared hotel switchboards alone prove nothing.
  Forwarding numbers can differ. Never join by translated name alone.
- A Google Maps reservation link is a candidate for a seller lookup.
  A link alone gives no seat, partnership or plan evidence.

A catalog may implement `VenueCandidates.venue_candidates(target, query)`
to narrow a picked-place search. Return ordinary candidates with stable URLs
and identity fields. The default uses `search(query)`. All candidates pass
through the same proof and conflict checks. Keep list discovery separate.
TableCheck centers a public lookup on the chosen coordinates. Ikyu tries
at most two names through suggestions without an area prefix. Hot Pepper
uses its district search. A district-only listing reads one page.

## Google Maps ratings

`providers/clients/google_places.py` reads the public answers behind the Maps page over plain HTTP, without a
browser, key or sign-in. `application/integration/google_facts.py` starts a lookup once a leading
place's page is read, and `domain/google_place.py` accepts only a proven match. An unsure or late one leaves its line out.

- The record's `google` field holds `place_id`, `url`, `rating`, `reviews`, and when available `about`,
  `histogram`, `topics`, and `items` (plus `highlights` for legacy callers).
- It is shown under its own name and scale. It never enters the ranking, the platform rating or the review sample.
- The legacy `/maps/rpc/listugcposts` endpoint answers signed-out clients with HTTP 403. For unauthenticated
  candidate signals, `providers/clients/google_places.py` reads `/maps/_/MapsWizUi/data/batchexecute?rpcids=qv9Egd`
  (single-call, no cookies, no `sig`, no pagination loop) and `/maps/preview/place` with an expanded `pb`
  (rating `histogram` and `topics`). Reviewers' names, avatars, profile links and account IDs are never kept.
- Signed-out `qv9Egd` caps at 5 reviews with no page token. Candidate ranking stays on that one call.
  For one chosen place, `reviews_newest` reads Google Search's `GetLocalBoqProxy` feed, which pages
  newest reviews without sign-in or cookies (measured 2026-12-27: 30 reviews in one request, then a
  continuation token). The token stays in memory for the next page and is never stored or returned.
  Target 30 newest, cap 2 pages. `google-reviews --newest --feature <id>` returns counts only:
  recency buckets, usable-within-6-months, dish mentions and aspect averages. The newest sample
  never yields a mean rating; distribution is histogram-only.
- If that feed is empty, `reviews_union` still unions the four local-language sorts with `relevant`
  in extra languages chosen by the place's country (`union_langs`), target 40 unique, cap 12 calls.
  `google-reviews --union --feature <id> --country JP` is that fallback. The union sample is extreme
  sorts and language subsets, so it never yields a mean rating either.
- The signed-in browser envelope (`google-reviews --envelope-stdin`) remains available when a host
  can hand one JSON page over. Muse's built-in browser cannot keep a Google session, so recommendation
  uses the signed-out HTTP pages. Raw text and hashes are never stored; cookies and tokens are dropped.
- Place match, histogram, review lines and newest-review counts start for every candidate the host can pick,
  not only the leading places. The cards wait at most 4 s for the ratings. The newest feed takes about 4 s
  for any page size (measured 2026-12-28), so it uses the host's own thinking time. Counts that arrive while
  the host writes about a place still reach the card. Later ones leave the line out. Without `--muse-assist` nothing waits that long, so
  only counts kept from an earlier search are used.
- The card says how many of the newest reviews give 4 stars or more. When those are late or fewer than 10, it says the
  share among all reviews from the `histogram`, which takes about 0.5 s, or only the number when Google has under 10.
- Google's topics also hold words such as stairs or luggage, and wrong translations. They are read in Japanese, and
  `localization/food_topics.py` keeps the food and drink it lists, plus dish and ingredient labels from
  the SQLite topic index and dish names from the glossary, and names them in the user's language. If every topic
  is dropped, the card names dishes the Google review lines or the platform reviews already praised.
  A 401, 403 or 429 pauses all Google lookups.
- These addresses are not a published API. Google may limit them, change them or object to
  automated reads. A changed answer gives no place, never a guess.

## Optional Google Maps fallback

For an interactive comparison, enable the existing Chrome permission.

```sh
TABETAI_ALLOW_CHROME=1 python3 tools/tabetai_cli.py booking-check \
  --url "$RESTAURANT_URL" --area 銀座 --also all --date "$DAY" --people 2 --time 19:00
```

Set `TABETAI_MAPS_FALLBACK=0` to retain Chrome for other providers while
skipping Maps. The CLI injects the lookup only for `booking-check --also all`.
Recommendation, pagination, single-seller checks and background waitlist checks
never start this browser lookup. A successful primary check and a clean `not_found` from
every secondary seller are required. Any direct match, provider error or
refusal skips the extra lookup.

1. `providers/clients/google_booking_menu.py` opens a temporary signed-out Chrome session
   with the original name and district (address if no district). The query
   contains no party, date, booking record, cookie or account information.
   Verify the place using the shared name, phone, address and position rules
   before reading the direct reservation URL or opening the service selector.
   No booking form is submitted. Browser startup and cleanup add latency.
2. Resolve HTTPS hosts via the registry. Use the catalog's `restaurant_id`
   and optional `linked_url` to normalize deep links. Remove query strings
   and fragments. Skip ambiguous seller IDs. A conflicting primary ID vetoes
   the menu. Adding a seller requires no new branch in search or comparison.
3. `application/integration/venue_lookup.linked_match` checks the seller
   page identity and ID before the normal seller check. Every offer still
   belongs to its own platform. Unsupported sellers are excluded.
4. `link_fallback` appears only on attempts. It reports `status`, candidate
   and matched provider names, and `elapsed_s` including retries. A menu may
   have a primary link only, unsupported links, ambiguous IDs, or candidates
   that fail verification. Missing menus, unresolved places, browser failures
   and access limits leave the original results intact. None establish that
   a restaurant lacks a booking partnership. A challenge starts a cooldown.

Test with `python3 -m unittest discover -s tests -p test_google_maps.py`.
For measurements, freeze the original IDs, count only new proven matches,
and report sparse fallback latency separately from first-batch discovery.

## Data format

```text
Venue
  main        provider:id the restaurant was chosen from
  sources     {provider: {id, url, checked_at, state}}
  facts       {name: {value, provider, url, checked_at}}
  offers      [Offer]
  conflicts   [{fact, values: [{value, provider}]}]

Offer
  provider, booking_url, checked_at
  courses     [{name, price_jpy, tax, summary, photo_url, url, requires_card, all_you_can_eat}]
  menu        [{name, price_jpy, desc}]
  seats       {date, people, state, times, checked_at}
  rules       {cancellation, deposit, guest_booking, login_required}
```

- `state` of a source is `ok`, `not_read`, `failed`, `refused` or `paused`.
- `seats.state` uses the states in
  [multi-provider-search.md](multi-provider-search.md#seat-states). An open day on Hot
  Pepper is `day_available`, never a time.
- Each provider converts its own words to this format. No later code knows that Hot
  Pepper calls a dish text `text`.
- An unknown value is absent. It is never 0, an empty string or `false`.
- `tax` is `included`, `excluded` or absent. Prices are compared only when both are known.

## Which source supplies what

| Data | Kind | Order | When they disagree |
| --- | --- | --- | --- |
| Name | Fact | Main platform's original name | Keep the main one; others are used only for matching |
| Address, phone, access | Fact | Tabelog, Ikyu, Hot Pepper, TableCheck | Keep the first. A different phone is normal: booking sites publish forwarding numbers |
| Position | Fact | Tabelog, Ikyu, Hot Pepper, TableCheck | Over 300 m apart is not a match at all |
| Hours, closing days | Fact | Tabelog only for now | Not filled: a wrong closing day sends someone to a shut door |
| Budget | Fact | Tabelog, TableCheck, Ikyu | Keep the first. Lunch and dinner are separate facts |
| Cuisine | Fact | Main platform | Others are evidence for Muse, not a replacement |
| Photos | Fact, as one set | First platform with five | Never mixed; the source is kept for credit |
| Rating, reviews | Not joined | Tabelog (Ikyu shown under its own name if read) | Never averaged or converted |
| Courses, menu, price | Offer | All, side by side | Both kept. The same dish is not joined across platforms |
| Seats | Offer | All, side by side | Both kept: full on one and free on another is useful |
| Card, deposit, cancellation | Offer | The platform that takes the booking | Never copied to another platform's offer |
| Allergy, vegetarian, raw food | Evidence | All, quoted with source | The strictest wins. More evidence can add a warning, never remove one |

A conflict in the last row, or in the name or branch, is reported to Muse. Other conflicts
are stored and not shown.

## When the data is read

| Command | Reads | Result |
| --- | --- | --- |
| `recommend --also all` | Reuse listings and identity reads for selected restaurants. No extra course calls for the first batch. | Each restaurant in the summary carries a `venue` and proven `also_on` links. |
| Add `--also-courses` to a combined `--next-batch` run | After first delivery, request courses for proven secondary matches that support them. Allow up to six seconds for matching and enrichment in the later batch. | Course names enter the later translation step. A missing response leaves that seller's courses unknown. |
| `booking-check --url URL --area AREA --also all --date YYYY-MM-DD --people 2 --time 19:00` | Resolve the target, prove other pages and run read-only checks. | Compare `venue.offers`. Only fresh exact slots count toward `available_providers` when a time was requested. `choices` adds login, points and the free-cancellation time of each platform that can take the visit, `not_open_yet` the ones whose calendar ends earlier, and `--card` draws them. With `--summary`, known `also_on` pages are proven again without a search. |
| `points --provider NAME --envelope-stdin` | Parse the page that the signed-in browser returned. No request is sent, except for Tabelog with a session cookie. | A balance counts only directly after a label listed in `providers/accounts/point_programs.py`. Otherwise it stays `null` with `parse_warning`. |

The initial matching wait is bounded to 0.3 seconds. These are wait settings, not
measured latency. In `booking-check --also all` every seller starts at once. Once a seat is found,
the others have until 6 seconds after the start, and 15 without one. The picked seller is always
waited for. One out of time is `late`, which says nothing about its seats. Lookup, identity and adapter
requests mean this is not a four-HTTP-request ceiling. Recheck the selected seller
before proceeding. A paused or refused source supplies no new availability evidence.

Tabelog is asked for seats alone first. Without one, it is asked again for seats with a course,
marked `course_required`. A watch agreed to seats only, so its `action` then asks the user.
If the picked page cannot be read, `place` from the recommendation (`--summary`) or an earlier
waiting-list check still proves the others. A place found by name alone is `identity.confirmed: false`.

## Reading offers

`domain/course_rules.py` applies known party, weekday, date, time and meal
limits per seller. Adapters own parsing, including TableCheck menu metadata
in `providers/adapters/tablecheck_terms.py`. Compare named meals separately
from seat-only options. TableCheck labels are read in Chinese, Japanese and
English. A plan with holidays listed also applies on Japanese national holidays.
A window such as 18:00-01:00 runs past midnight. Unknown restrictions stay
unknown, as `unparsed_dates` or `unparsed_days`. A named course
and a slot at the same seller do not prove that specific course is bookable.
A calendar failure leaves independent course evidence intact when available.

When the primary page explicitly rules out online booking, skip its default
calendar read and report `unsupported`. A Tabelog calendar HTTP 400 is
`failed` with reason `calendar_http_400`. Neither means sold out.
Refusals still stop reads. A Hot Pepper day mark cannot confirm a time; only `ajaxCourseFullDateStock` confirms a time for a chosen course or seat-only plan.

## What is kept

- Joined data is built from saved pages and is not stored as a new copy. Page storage
  times stay as they are.
- Seats are at most 90 s old, and are read again before booking.
- If a match is proven wrong, dropping the source removes everything it supplied, because
  each value names its source.
- Dietary needs never go to a provider in a search. Everything stays on the user's host.

## Code shape

- `application/integration/combined.py` collects listings and proven matches.
  `venue_lookup.py` resolves a picked restaurant. `booking_compare.py` isolates seller checks.
- `application/integration/records.py` translates existing reads into source records
  and fills missing contact fields for display. The summary retains the complete projection.
- `domain/venue.py` owns identity. `domain/venue_data.py` combines records without I/O.
  The primary fact wins when eligible. The order above breaks ties for missing values.
  Secondary ratings stay in `ratings`. Review all `diet_evidence` by provider.
  A warning remains relevant even if another page omits it.
- Rebuild without a rejected source to retract its facts. Published summaries are
  snapshots. Do not reuse an old summary as current seat availability.

## Rollout and tests

Run `python3 tools/measure_venue_gain.py --sample Tokyo tokyo.json --sample Osaka osaka.json`
with additional city/file pairs from sanitized summaries or comparisons. Collect at least
50 distinct Tabelog picks across five cities over multiple days at the normal pace.
Stop expansion if fewer than 10% gain courses or a bookable seat. A passing sample
still requires review of reuse terms, attribution and measured first-batch latency.
For an exact-seat gain, require a checked primary showing unavailable or
only nearby times. Report secondary exact slots against an unverified
primary separately as `other_exact_main_unknown`. Count matches only from
usable sources. Compare the original IDs even when the top five change and
check course gaps across both the initial card and the selected-place read.
Keep extra course reads opt-in. A new comparison card remains a separate design decision.

`tests/test_venue_integration.py` checks aliases, catalog fallback, partial reads and offer terms.
`tests/test_venue_data.py` covers identity, ordering, provenance, stale slots,
seller isolation and sample decisions. `tests/test_combined.py` exercises first
delivery and the later course reads with offline catalogs.

## Risks

| Risk | Answer |
| --- | --- |
| Wrong match shows another branch's courses | Proof required; the source is named; removable |
| Course ended, or its price changed | `checked_at` on every offer; read again before booking |
| More requests cause a block | None added before the first five; hard stop on 401, 403, 429 |
| Hot Pepper's or TableCheck's terms on reuse and credit | Owner checks before stage 3. TableCheck is read without a partner agreement today |
| Little overlap between platforms | Stage 0 stops the work early |

### Dated hours and the shared directory

The signed-out Google Maps reader takes explicit local dates from the first schedule
in field 203. A matched branch with a special schedule can supply split service
windows or a day off. A holiday warning alone yields unknown. Unsupported formats
fall back to the normal conservative hours reader. The lookup consumes existing
results and never waits for review aggregation. A late answer may update the card
after selection. A seat check and permanent closure are independent decisions.
No Google schedule is written to the shared directory.

See the [Pool lifecycle](../../infra/pool/README.md) for background verification,
first-party branch discovery and retention.
