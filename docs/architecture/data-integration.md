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
6. **Never average.** Only a Tabelog rating is ranked. Ratings are not converted.
7. **Silence is not proof.** No course seen is not "no courses". No allergen named is
   not "safe".
8. **The first five are not delayed.** Data that is not ready is left out.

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
| `booking-check --url URL --area AREA --also all --date YYYY-MM-DD --people 2 --time 19:00` | Resolve the target, prove other pages and run read-only checks. | Compare `venue.offers`. Only fresh exact slots count toward `available_providers` when a time was requested. |

The initial matching wait is bounded to 0.3 seconds. These are wait settings, not
measured latency. Four sellers can each run a check. Lookup, identity and adapter
requests mean this is not a four-HTTP-request ceiling. Recheck the selected seller
before proceeding. A paused or refused source supplies no new availability evidence.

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
Keep extra course reads opt-in. A new comparison card remains a separate design decision.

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
