# Official-site booking plan

Status: stages 1 to 3 are built as `official-check`, for the systems below. Stage 4 is
written as skill rules: Muse fills in and submits the form after one final confirmation. It has not been
tried on a real form, and stage 5 has not been done. Facts under "What was checked" were read on 2026-12-23 with Jojoen
(叙々苑) as the example. No form was submitted.

## Need

Combined search finds one restaurant on several platforms. Sometimes every platform is full,
or none takes bookings, while the restaurant's own site still has a seat. Tabetai should notice
that and book there for the user, without the user searching for the site or typing the form.

Example: the user picks 叙々苑游玄亭 銀座 for 2 on 19 January at 18:00. Tabelog has no seat. Tabetai
finds the booking page on the official site, sees a seat at 18:00, asks for one final
confirmation, and books it.

### Requirements

| # | Requirement |
| --- | --- |
| R1 | When the platforms have no seat for the picked slot, or take no bookings, check the official site without being asked |
| R2 | Book only at the right branch. Unproven means not offered |
| R3 | Say a seat is free only when the booking system reports one for that date, time and party |
| R4 | Fill in and submit for the user after exactly one final confirmation, as on Tabelog |
| R5 | Never book twice, and never claim a booking without evidence |
| R6 | A site that cannot be read still helps: give the official link and phone number |
| R7 | The first five cards arrive no later than today |

### Not included

- Searching for restaurants through an official site. It only adds seats to a known restaurant.
- Card entry, passwords, verification codes and CAPTCHAs. The user does these, or the flow stops.
- A separate adapter for each restaurant. Support is per booking system.

## What was checked

| Question | Finding |
| --- | --- |
| Who runs the booking page | Resty, by EPARK. Seat data comes from EBICA. Old `booking.resebook.jp` links redirect to `booking.resty.jp` |
| Finding a branch | `jojoen.co.jp/reserve/` links every branch: `/webrsv/search/{site}/{shop}` |
| Proving a branch | The booking page has name, address and phone in its HTML. It has no position |
| Seats | `GET ebicaapi-for-booking.ebica.jp/booking/v2_1/stocks?shop_id=&reservation_date=` gives the sets left per party size and time, without login |
| Prefilled link | `?date=2027-01-19&time=18:00&adults=2` filled in date, time and adults. `children=0` did not |
| Login, card, CAPTCHA | None seen on the page before submission |
| Required fields | Children count, name in kana, phone, email twice, agreement to the house rules and the privacy policy. Each shop adds its own questions |
| Party size | 2 to 10 online at this branch. Others must phone |

Live answers for 2 people at 游玄亭 銀座: 25 December had no sets at any time. 19 January had
sets from 11:30 to 19:30 and none at 20:00.

Two traps:

- **`/booking/v2/times` is not availability.** It listed every time on 25 December, when nothing was
  free. The time picker on `/webrsv/search/` shows that list too. Use `stocks`.
- **The confirm button already sends data.** In the page's script, 「予約内容を確認する」 posts to
  `/api/reservations/pre-book`, and the next page posts to `/api/reservations/entry`. Whether the
  first one holds a seat is unknown, so treat it as part of submitting.

### Not checked

- What happens after the confirm button, and what the completion page and email contain.
- Whether change and cancel links work as the script suggests: a reservation id and an
  `auth_key` in the link.
- Other restaurants on Resty. Only Jojoen branches were read.
- Whether Tabelog's official link is present for each Jojoen branch, and where it points.
- Whether the Muse browser can open and complete the page.

## Which systems restaurants use

On 2026-12-24, 160 of the 477 official sites on saved Tabelog pages were read, three pages each at
most. 145 answered.

| System | Sites | What `official-check` does |
| --- | --- | --- |
| TableCheck | 22 | Seats, with the existing reader |
| Hot Pepper | 14 | Seats, with the existing reader |
| EBICA and its twin Resty | 6 | Seats. One data format; pages under `search`, `vacant` and `plan_search`. Only `search` fills in date and time from the link |
| OMAKASE | 6 | Link only |
| Toreta | 4 | Seats, from the month list its page reads. That list holds no table; choosing a time on the page does. Checked on one shop on 2026-12-26 |
| AutoReserve | 3 | Never offered. It is a booking agent and can charge the diner a fee |
| res-reserve | 3 | Never offered. It is Ikyu's system, and all 9 of its restaurants looked up on 2026-12-25 were on Ikyu |
| Ikyu, OpenTable | 1 or 2 each | Seats for Ikyu, link only for OpenTable |
| Gurunavi | 1 or 2 | Never offered. It adds little to Hot Pepper and Tabelog: few reviews, mostly from Tripadvisor |

Tabelog itself was linked by 18. It was checked before this step. Most of the other sites had no booking link.

## Access

| Source | Rule found | Consequence |
| --- | --- | --- |
| `booking.resty.jp` | `/webrsv/search/` and `/webrsv/vacant/`, with a delay of 1 s | Pages may be read, one at a time |
| `ebicaapi-for-booking.ebica.jp` | No public API terms were found | Permission is unclear |
| [EPARK member terms](https://terms.epark.jp/member/) | Article 5 forbids commercial use, letting third parties use the service, and using its information beyond private use. Resty is not named, and it is unclear whether visitors without an account are covered | Unclear for an agent that acts for the user |

No official connector or public API was found for Resty, EPARK or EBICA. EBICA has partner APIs.

The owner accepted this risk on 2026-12-24, within these limits:

- Read seats only for a restaurant the user picked. Never for a list, in `prewarm`, or as a
  source in combined search.
- Send a plain client name. No browser imitation.
- Stop on 401, 403 or 429, use the existing pause, and fall back to the link.

## Flow

```mermaid
flowchart TD
    P[User picks a restaurant and slot] --> A{Seat on Tabelog?}
    A -- yes --> T[Book on Tabelog as today]
    A -- no --> B{Seat on an also_on page?}
    B -- yes --> O[Offer that platform as today]
    B -- no --> C[Find the booking page from the official site]
    C --> D{Known system and proven branch?}
    D -- no --> L[Give official link and phone]
    D -- yes --> E{Sets left for this slot?}
    E -- no --> N[Offer nearest times, then waiting]
    E -- yes --> F[Collect missing details]
    F --> G[One final confirmation]
    G -- approved --> S[Fill in, recheck, submit once]
    S --> R{Completion page or number?}
    R -- yes --> K[Success card, record, reminders]
    R -- no --> U[Report as unknown, check email, never resubmit]
```

Outside Japan `booking-check --also all` and `waitlist --also all` read the site beside the platforms, for the one
restaurant the user picked (`beside_platforms`). The flow above is the one for Japan.

The official site comes after `also_on`, where the user keeps points and account history. If
another platform only has a different time, show both and let the user choose.

### 1. Find the booking page

Input: `official_url` from the Tabelog detail page, which is already parsed.

1. Read that page and look for links to a known booking system, in script text too.
2. None found: follow at most two links on the same site that look like reservations
   (予約, reserve, reservation).
3. Several branches: rank the links by the phone, address or name beside them. A chain of more than
   three without such a clue is not tried one by one.
4. Read at most three booking pages, and prove the branch on each.
5. A platform without the seat does not end the check: the next system on the site is asked.

A system that is only linked counts when its phone is the only one on the site and the site lists no
other branch.

At most six page reads. Reuse the existing limits for external pages: size, redirects, and no
private addresses.

### 2. Prove the branch

`same_place` needs a position to prove a match, and a Resty page has none. Add one rule:

| Evidence | Result |
| --- | --- |
| Same phone and similar names, no conflicting branch | Same place |
| Same full address with floor, and similar names | Same place |
| Same phone and same full address with floor, outside hotels | Same place, whatever script the name is in |
| Same address and similar names, and a second page of that site fits as well | Not proven |
| Same address and similar names, but two different ordinary phone numbers | Not proven: 横浜ハマボール has two Jojoen shops on one floor. Only a 050 number may differ |
| Same phone only, or similar name only | Not proven: link and phone only |

Names differ between pages: the site says 「游玄亭 銀座」 and the booking page 「叙々苑游玄亭　銀座」.
Branches without 店 are not recognised as a branch today, so a name alone must never decide.

### 3. Check the slot

| Answer | State |
| --- | --- |
| `sets` above 0 at the time | `exact_available` |
| 0 at the time, above 0 at others | `nearby_available`, with those times |
| 0 at every time | `unavailable` |
| Party size outside the page's limits | `unsupported_party`: phone the restaurant |
| No times for the day, or a day outside the page's limits | `not_bookable_that_day`. Do not say "full" |
| Error, or an unknown format | `failed`: link and phone |

Without a time, free seats are `day_available`. Without a proven page the state is
`no_official_site`, `no_booking_page` or `branch_not_proven`. A site that stopped us is `refused` or
`paused`, and the next check asks Resty nothing until that ends.

An answer is valid for 90 s and is read again right before submission.

### 4. Confirm and submit (skill rules, not tried live)

- The final confirmation comes **before** 「予約内容を確認する」, because that button sends the
  user's details.
- It shows the usual facts, plus: the booking is on the official site through Resty (EPARK), the
  house rules to be accepted, seat charges, and the answers to the shop's own questions.
- Muse opens the prefilled link in the background browser, sets the children count, fills in the
  rest and submits once.
- If the seat is gone or a term differs from the confirmation, stop and ask again.
- Stop and hand the page to the user when it asks for a login, a card, a code or a CAPTCHA, or
  has a required field that is not understood.
- Success needs a completion page or a booking number. After a timeout, say the result is
  unknown and ask the user to look for the email from `info@resty.jp`. Never submit again.

### 5. After the booking

- Success card, record and reminders work as today, with the official site as the source.
- V points and Tabelog account history do not apply. Say so in the confirmation.
- Change and cancel use the link in the confirmation email. An `auth_key` is a secret: never
  store, log or show it.

## Code shape

| Part | Change |
| --- | --- |
| `providers/transport/plain.py` | Reads one public page: plain client name, size and redirect limits, no private addresses |
| `providers/adapters/resty.py` | Reads a booking page and its sets, builds the prefilled link, keeps its own pause |
| `providers/adapters/official_site.py` | The list of known systems, and from an official URL to its likely booking pages |
| `domain/venue.py` | `proven_by_contact`: phone or address proof when there is no position |
| `application/integration/official_check.py` | Turns those reads into one state |
| `cli.py` | `official-check --url <tabelog url> --date --time --people`: finds, proves and checks in one call |
| `FLOW.md` State 6 | The official site after `also_on`, in "No online booking" and "Slot not available" |
| `references/booking.md` | "The restaurant's own site": what each state means and what to say |

The readers of TableCheck, Ikyu and Hot Pepper are the ones other commands use, with their limits.
Resty has no provider profile. A profile would list it as a source in every search, where it must
never be used. No existing output changes.

A new system is one row in `SYSTEMS`. It gets a reader only when its seats can be read without
holding one, and when nothing forbids it.

## Stages

| Stage | Work | Done when |
| --- | --- | --- |
| 0. Decide | Answer the questions below | Answers are written here |
| 1. Seats | `resty.py` on sanitized fixtures | A Resty link gives the right state for every row in the slot table; `times` is never used as seats |
| 2. Branch | `official_site.py` and the matching rule | On all Jojoen branches in the fixture: no wrong branch, and unproven ones give a link only |
| 3. Fallback | `official-check` and the flow text | With the platforms full, a pick leads to official seats without the user asking. The cards take no longer |
| 4. Submit | Skill rules for the form | On a local copy of the form: one submission, stops on every listed case, no submission before approval |
| 5. First real booking | A user who wants the table books it, watching | Completion page, email, card and record agree. Change and cancel are documented |

Stages 1 to 3 are useful alone: they find the seat and open the prefilled page. Stage 4 adds
submission. Tests never submit, change or cancel a real reservation.

## Risks

| Risk | Handling |
| --- | --- |
| Terms do not allow automated reading or booking | Decision 1. The link-only path keeps working |
| EBICA changes its data without notice | Strict format check, state `failed`, link and phone |
| Wrong branch | Proof by phone or address, and the branch address in the confirmation |
| Seat taken while details are collected | Check again before submission |
| Double booking | One submission, no retry, and a look at existing bookings first |
| Personal details go to a new company | Name EPARK in the privacy note before collecting |

## Decisions

Answered by the owner on 2026-12-24.

1. **Reading seats while permission is unclear.** Accepted at the owner's risk, for a picked
   restaurant only. It can end in a block, or go against terms that were not found.
2. **Who presses submit.** The user, on the prefilled page. Stage 4 would need a new decision.
3. **When to check.** Only after a pick, when no platform has the seat.
4. **First system.** Resty. Extended the same day to the systems restaurants were found to use.

## Results

- On Jojoen's list page of 2026-12-24, a phone number found the right page for all 69 branches. With
  only a 050 number, the address found 43 and the other 26 were left unproven. None was wrong.
- Of the 145 sites, 36 led to a booking page that can be read, and 6 to a link only.
- 25 of them were checked live for 2 people on 2027-01-14 at 19:00, in 1 to 4 s each once the site was
  read. 17 gave an answer about seats, 4 a link, and 4 were not proven. The proven names were compared
  by hand and none was another restaurant.
- The prefilled link of a `search` page showed the right date, time and adults.
- Not tested: a real booking, and a run in Muse.
