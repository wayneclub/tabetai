# Data integration plan

**Status: proposed, for review. Only the course and dish words of stage 1 are built.** It decides how facts about one
restaurant from Tabelog, TableCheck, Hot Pepper and Ikyu are put together. How the
recommendation card shows them is a separate, later plan.

The plan covers all four platforms that join a combined search today (Tabelog,
TableCheck, Hot Pepper and Ikyu). Another source (OpenTable, a restaurant's own
site) can be added later by returning the same format.

Finding restaurants on several platforms and proving that two pages are the same place
is built already; see [multi-provider-search.md](multi-provider-search.md). If this plan is
accepted, it replaces the `facts` and `offers` parts of the venue format there.

## Problem

Tabetai is a command-line tool, used through the Muse assistant, that recommends
restaurants in Japan. One command searches three platforms and delivers five cards.
Today each card uses one platform's data. A proven match on another platform adds only
a link. If Tabelog has no course for a restaurant and TableCheck sells three, the
user has to open the link to find out.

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

```mermaid
flowchart LR
    L[Lists from three platforms] --> C[Muse chooses, once]
    C --> P[Prove matches for the chosen]
    P --> F[First five: use only what is already read]
    P --> B[Places 6-10: read full pages in the background]
    F --> D[Deliver five cards]
    D --> S[User picks one: read every offer for it]
```

| Moment | What is joined | Added wait | Extra requests |
| --- | --- | --- | --- |
| First five | List rows, and the page already read to prove a match | None. The existing 0.3 s limit stays | None |
| 6-10, in the background | The same, plus courses | None for the user | Up to 3 per match |
| After a pick, or "other ways to book" | All offers and seats for that one place | 1-6 s, with a message | Up to 4 |

- The matching step already downloads a Hot Pepper page with address, phone and
  photos, and keeps only phone and position. Keeping the rest costs nothing.
- Course names need translation. Muse translates once, together with its choice, so a
  course that arrives later has no translation. This is why the first five do not get
  courses from other platforms at first. Places 6-10 have their own text step.
- Joined data never changes the order of the cards, because it arrives after the choice.
  A new allergy warning is the exception: it goes to Muse before the booking step.
- A provider that answers 401, 403 or 429 is not asked again in that run.

## What is kept

- Joined data is built from saved pages and is not stored as a new copy. Page storage
  times stay as they are.
- Seats are at most 90 s old, and are read again before booking.
- If a match is proven wrong, dropping the source removes everything it supplied, because
  each value names its source.
- Dietary needs never go to a provider in a search. Everything stays on the user's host.

## Code shape

| Part | Job |
| --- | --- |
| `domain/venue_data.py` (new) | `combine(main, others)` returns facts, offers and conflicts. Pure: no network, clock or display |
| Each provider | Returns the shared format. Its own field names stop there |
| `application/combined.py` | Decides which pages to read and when; passes them to `combine` |
| `presentation/` | Unchanged at first: a small adapter gives it today's fields. The card plan replaces this |

The table of sources above lives in one place in `domain/venue_data.py`, as data.
Rejected: merging in each provider (every pair would need its own rules), and one flat
record with the "best" value of each field (it loses the source and mixes offers).

## Stages

| Stage | Work | Done when |
| --- | --- | --- |
| 0. Measure | For 50 chosen Tabelog restaurants in five cities, count proven matches and how many gain courses or seats. Spread over days, at the normal pace | **Stop if fewer than 10% gain courses or a bookable seat** |
| 1. Shared format | Courses and dishes are done. Left: facts with their source and time, seat states | Every provider returns the shared format; Tabelog output is unchanged |
| 2. `combine` | Facts, offers and conflicts, on saved pages | The tests below pass |
| 3. First five and 6-10 | Keep what matching already read; courses for 6-10 | No extra request and no measurable delay before the first five |
| 4. After a pick | All offers and seats for one restaurant | "Full on Tabelog, 19:00 on TableCheck" is answered in one step |
| 5. Card | A separate plan | Owner approves it |

Stage 1 is worth doing whatever stage 0 shows, so the two can run together.

## Tests

- The same input in any order gives the same result.
- A possible match shares nothing. A wrong match, when removed, leaves no trace.
- A failed read never becomes "none", "full" or "no booking".
- A price never appears under another platform's booking link.
- Adding a source never removes an allergy warning.
- A missing price is absent, not 0, and cannot win "cheapest".
- With other platforms slow, paused or failing, the five cards are the same as today.
- Lunch and dinner budgets, and prices with and without tax, are never compared as equal.

## Risks

| Risk | Answer |
| --- | --- |
| Wrong match shows another branch's courses | Proof required; the source is named; removable |
| Course ended, or its price changed | `checked_at` on every offer; read again before booking |
| More requests cause a block | None added before the first five; hard stop on 401, 403, 429 |
| Hot Pepper's or TableCheck's terms on reuse and credit | Owner checks before stage 3. TableCheck is read without a partner agreement today |
| Little overlap between platforms | Stage 0 stops the work early |

## Questions for the reviewer

1. Is 10% the right point to stop at in stage 0, and are 50 restaurants enough?
2. Is "fact" against "offer" the right line? Is anything in the source table on the
   wrong side?
3. Should the first five wait for courses from another platform when Tabelog has none, or
   is it right to add them only after a pick?
4. Is it safe to leave hours unfilled, or should a disagreement in hours be shown?
5. Should an untranslated Japanese course name be shown in the first five, marked as
   original text, instead of left out?
6. Can any rule here let a wrong match, an old price or a missing allergen reach the user
   without a sign?
7. What is missing that the later card plan will need from this format?
