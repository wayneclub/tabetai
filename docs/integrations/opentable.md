# OpenTable integration: host-mediated booking channel

Status: the Tabetai side is built and tested with invented records. No real
booking, change or cancellation has been made through the connector, so the
first one is an acceptance test with the owner. The connector check that
`docs/architecture/multi-provider-search.md` asked for was done on a real Muse account on 2026-12-25 (read-only, no
booking submitted). This page records what was verified and the exact seam
between Tabetai and the connector, so an implementer does not have to
rediscover it. Where this page and the connector's own documentation
disagree at runtime, the connector documentation wins: it is the live
contract, this page is Tabetai's side of it.

## International discovery

The [All Metros directory](https://www.opentable.com/all-metros?lang=en-us)
listed 156 country and territory entries. The footer listed 16 regional sites
in addition to the global site. The [market table](../../src/tabetai/domain/market_directory.py)
uses two-letter codes including XK for Kosovo. Currency defaults use CLDR.
A directory entry permits lookup and does not guarantee inventory.

Use `search --provider opentable --area Berlin --market DE --limit 5` or mixed
`recommend --also all`. Japan uses the Japanese site. Other markets pass their
country code and location to the global site. Only JP and US use the existing
price filter bands. Every market
with OpenTable except JP, KR and CN asks it in `vacancy` and in the seat comparison. One answer reaches three hours to each side of
the asked time and names up to five times, always with the asked one when it is free (5 restaurants, 79 times on 2026-12-31).
`noTimesReasons` says why there is none: `NoTimesExist`, `NotFarEnoughInAdvance`, `TooFarInAdvance` or `BelowMinPartySize`.
After an empty hour the rest of the day is read, and only a wholly empty day is unavailable. Any other reason stays unknown.
`BlockedDay` is a day without online booking. When the whole answer is `[null]`, OpenTable only lists the place: seven such
places gave it for every day and party on 2026-12-31, and a bookable place never did. That is `no_online_booking`.
Ask for one restaurant at a time: with five in one request a restaurant with tables came back as `NoTimesExist`.
Regional links preserve their hosts. No additional transaction support is implied.

The staged Muse bundle ran signed-out CLI searches with a limit of five.
Each location below is one sample, with no account or booking actions.

| Markets | Areas in the same order | Listings per area |
| --- | --- | --- |
| JP, TW, HK, SG, TH | Ginza, Taipei, Hong Kong, Singapore, Bangkok | 5 |
| AU, AE | Sydney, Dubai | 5 |
| GB, IE, FR, DE, ES, IT, NL | London, Dublin, Paris, Berlin, Madrid, Rome, Amsterdam | 5 |
| US, CA, MX | New York, Toronto, Mexico City | 5 |
| KR | Seoul | 0 |

Seoul returned zero after the distance check rejected a distant namesake.
Korea therefore keeps OpenTable opt-in. The other 138 directory entries have
route tests only in this check. Hong Kong and Bangkok also returned five mixed
recommendations each with Maps, OpenTable and Tripadvisor responding. These
checks do not establish booking coverage or timing on a Muse device.

## Current Japan policy

OpenTable joins discovery under the local distance and review gates. The
profile excludes direct comparison. The host can ask its connector after a pick.

## United States

Checked over plain HTTP on 2026-12-28:

| Request | Answer |
| --- | --- |
| Name or keyword near a position (`Autocomplete` on both sites) | Works for US restaurants: name, area, position, number. No rating |
| Keyword search (`MultiSearchResults` on both sites) | Works: rating, review count, price band, cuisine, neighborhood, address, photos, awards, counter, private dining, position. Price, counter and paging filters can be sent with the query |
| Guest reviews (`ReviewSearchResults`) and photos (`photoGallery`) on `opentable.com` | Works |
| Restaurant page by number on `opentable.com` and `opentable.jp` | Works: rating, review count, price band, phone, and the published menus. `__INITIAL_STATE__.restaurantProfile.menus.menuData` holds every menu book, section, item, description, price and variation. `menuInfo.url` is kept when the restaurant only publishes an outside menu |
| Seats (`RestaurantsAvailability`) | 403 on the US and Japanese sites. `www.opentable.com.tw` answers for restaurants of both |

So OpenTable joins a lookup by name in the US and recommendations there, ranked by its own rating. In Japan it is a second
list beside Tabelog, and `--provider opentable` searches it alone, up to 5 km from a district. Search listings
carry a rating, price band, cuisine, address, photos and seating flags, and `--sort`, `--counter`, `--private-room` and budget
filters use those fields. The restaurant page keeps every published menu item, including lunch, dinner, drinks and priced
variations such as glass or bottle. Cards show the seats that answer. To check again or book, a US place goes through the same `opentable-match` and `opentable-offer` seam after the pick.
The match was checked with a real Google place and an invented connector record. The connector itself has not
been tried for a US restaurant yet.

## What was verified (2026-12-25, read-only)

| Check | Result |
| --- | --- |
| Connector present | Yes. Status `connected`; no OpenTable account or login needed |
| Japan service | Yes, opentable.jp is live. A Tokyo restaurant returned real slots through the connector (2 diners, 17:00–22:00 every 15 minutes on a weekday three days out) |
| Lookup by name | Works. Japanese name plus city returned the right restaurant with address, phone, position, score, review count, price quartile, profile URL |
| Availability | Works for bookable listings. Returns exact slot times plus per-slot terms |
| Book / change / cancel | Offered by the connector (1–20 diners). **Not tested**: no real reservation was submitted, so treat the first live booking as an acceptance test with the owner |
| Discovery by city + cuisine | **Unreliable for Japan.** Cuisine filters returned zero rows for English and Japanese cuisine words alike, and a plain city list starts with delisted legacy listings |
| Delisted listings | The index still contains restaurants that are no longer on the booking network. A lookup hit is not proof of bookability; only an availability answer is |

Two consequences follow. First, never use the connector to enumerate
restaurants by area or cuisine in Japan; it would add latency and dead
listings to `recommend`. Second, a name lookup must be followed by the
identity match and an availability check before anything is shown as an
offer.

## Roles

| Concern | Owner |
| --- | --- |
| Calling OpenTable (lookup, availability, book, change, cancel) | Host agent, through the built-in connector |
| Consent and approval prompts for connector calls | Host |
| Deciding whether a connector record is the picked restaurant | Tabetai, `domain/venue.py` rules, unchanged |
| Seat states, offer shape, card and comparison rendering | Tabetai |
| The single final confirmation before booking | Tabetai FLOW State 7, then the host books |
| Confirmation id, rid, local booking list, reminders | Tabetai local private files only |
| OpenTable terms line before booking | Host, exactly as the connector documentation requires |

Tabetai code must not shell out to the connector binary or import host
runtime code. The seam is JSON the host passes in, the same pattern as the
existing host-selection protocols. This keeps the core portable to hosts
without the connector: there, OpenTable is simply `not_connected`.

## When OpenTable is checked

Default: **rescue channel at the pick**, to protect latency and token cost.

Check OpenTable in FLOW State 6 when any of these holds:

- the primary channel cannot confirm the requested slot (`unavailable`,
  `date_only`, `times_not_shown`, phone-only, request-only);
- the user asks for other ways to book, or names OpenTable;
- the user picked the restaurant by name and no Tabetai provider sells it.

Do not check it during `recommend`, and do not check it when the primary
channel already confirms the exact slot, unless the user asks to compare
channels. When both channels confirm, prefer the one the user already has a
relationship with (for Tabelog, V points); say why in one short line and let
the user switch. OpenTable has no points in Tabetai's model; never invent
any.

Party size above 20: OpenTable cannot book it. Keep the existing
9-or-more phone guidance and never split the party.

## Host procedure (States 6–8 and 10)

1. **Lookup.** Host calls the connector's restaurant lookup with the picked
   restaurant's original Japanese name and its city. City must match the
   address form the index uses (for example `Tokyo`, not the ward); on no
   match, retry once with a name variant (spacing, branch suffix dropped)
   before giving up. Keep at most the first few candidates.
2. **Match.** Host passes the candidates to Tabetai (schema below).
   Tabetai returns `proven`, `possible`, or `none` per candidate using the
   existing venue rules. Only `proven` continues. `possible` is silently
   dropped unless the user named the restaurant themselves, in which case
   ask one short question. A wrong merge sends the user to the wrong door;
   a missed one only loses a channel.
3. **Availability.** For the proven candidate, host calls availability with
   restaurant-local date-time and party size. Default window: the requested
   time, forward 150 minutes; widen only when the user accepts nearby times.
   Host passes the answer to Tabetai, which normalizes it to a seat state.
4. **Present.** The offer appears beside the other channels with the same
   seat-state vocabulary. An OpenTable rating, if shown, carries its own
   name and never feeds ranking or merges with Tabelog's score.
5. **Book.** After the single final confirmation (State 7), host books
   through the connector with the diner details collected once. Dietary
   needs and seating requests go in the special request only as the user
   stated them. The host prints the connector's required terms line before
   the booking call, verbatim, in the same turn.
6. **Record.** On an explicitly confirmed result, Tabetai writes the local
   booking record (`provider: "opentable"`, rid, confirmation id, date,
   time, party) to the existing private booking list, and the usual
   day-before reminder applies. A confirmation number alone is not proof;
   only the connector's confirmed outcome is.
7. **Change / cancel (State 10).** Host uses the connector's modify and
   cancel with the stored rid and confirmation id, after the same
   confirmation discipline as other providers. Update or remove the local
   record and reminder only on an `ok` result.

Waitlist (State 9): the connector has no notify-me primitive. Reuse the
existing pre-authorized watch pattern only if the owner approves it for
OpenTable: periodic availability re-checks at the same cadence as Tabelog
watches, book immediately on a proven exact slot, notify, never guarantee.
Until then, a full OpenTable slot is just `unavailable`.

## JSON seam

Host passes records in; Tabetai never sees connector internals. Field names
below are Tabetai's. Missing fields stay missing; never fill them from
another provider's record before matching.

Candidate record (one per lookup hit):

```json
{
  "provider": "opentable",
  "provider_id": "opentable:<rid>",
  "name": "<as returned>",
  "name_ja": "<only if the record itself carries it>",
  "address": "...",
  "phone": "...",
  "lat": 0.0,
  "lng": 0.0,
  "profile_url": "https://www.opentable.jp/...",
  "rating": {"score": 0.0, "reviews": 0},
  "price_quartile": 0,
  "categories": ["..."],
  "checked_at": "<ISO 8601 with offset>"
}
```

Availability record (for the proven candidate):

```json
{
  "provider_id": "opentable:<rid>",
  "requested": {"date": "YYYY-MM-DD", "time": "HH:MM", "party": 2},
  "times": ["YYYY-MM-DDTHH:MM"],
  "no_availability_reasons": ["..."],
  "checked_at": "<ISO 8601 with offset>"
}
```

Normalization to existing seat states:

| Connector answer | Seat state |
| --- | --- |
| Requested time in `times` | `exact_available` |
| Other times that day only | `nearby_available`, listed |
| Empty `times` with a no-availability reason | `unavailable` for that window |
| Lookup found nothing, or no proven match | `not_connected` is wrong; use `no_match` internally and show nothing |
| Connector missing, consent declined, or status unavailable | `not_connected`, never "no seats" |
| Call failed, malformed answer | `failed` |
| Rate limited (429) | `failed`, and stop all OpenTable calls for this task |

Slot booking URLs and lock data are host-side, short-lived, and may carry
hashes: Tabetai must not store, log, or render them. The profile URL is the
only link Tabetai keeps. Cancellation policy and dining-area attributes, if
the host passes them, belong to the offer and are shown before confirmation;
if absent, they are unknown, not free.

## Failure and safety rules

- **Unknown outcome.** If a booking, change, or cancel returns an unknown
  outcome, never repeat the call. Read the reservation back through the
  connector when a confirmation id exists; otherwise tell the user it may
  or may not have gone through and where to check. The local record is
  written only from a confirmed outcome.
- **No double booking.** If another channel already holds the same
  restaurant, date, time, and party, resolve that first. A channel switch
  cancels or moves the old booking before creating the new one, with the
  user's confirmation.
- **Consent.** On hosts where the first connector call asks the user's
  consent, that prompt is the flow. Tabetai does not retry around it, and a
  decline is `not_connected`, not an error to argue with.
- **Rate limits.** One lookup, one availability call, one write at a time.
  A failed read may be repeated once; a failed
  write never is.
- **Privacy.** Lookup and availability carry no personal data. Diner name,
  email, phone, and dietary needs are sent only inside a booking the user
  confirmed, and only to OpenTable. Confirmation ids and rids of real
  bookings stay in the local private booking list; never in Git, fixtures,
  cards, or shared artifacts. Test fixtures are invented restaurants.
- **Experiences and seating attributes** (counter, bar, outdoor) are
  connector features Tabetai does not model yet. If the user asks for one,
  the host may use them and must pass the same attribute through booking;
  the offer records what was actually booked.

## What is built

| Part | Where |
| --- | --- |
| Match and seat state | `application/integration/opentable.py` |
| Commands | `opentable-match`, `opentable-offer`, both read stdin |
| Rules for Muse | `integrations/muse/references/opentable.md`, opened from FLOW State 6 |
| Record | `provider` and `provider_id` in `bookings`; the confirmation id is `booking_number` |
| Tests | `tests/test_opentable_connector.py` |

An empty answer without a reason is `not_checked`, because delisted places are
still in the index. Two proven records are `possible`. The default is
rescue-only, and there is no waitlist watch. A listing that gives only an
English name and address is usually `possible`, so that channel is lost.

## Implementation checklist

Kept as the design record. Items 1 to 7 are done.

For the implementing AI, in order. Pull `main` first; reconcile, never
overwrite (see `AGENTS.md`).

1. `application/integration/opentable.py`: pure normalization of the two
   JSON records above plus the match call into `domain/venue.py`. No
   network, no host imports.
2. CLI seam: two stdin-JSON commands (working names `opentable-match` and
   `opentable-offer`) mirroring the existing host-selection protocols, so
   the host can pass connector answers in and read the verdict out.
3. FLOW: State 6 gains the rescue check, State 8 the connector submit
   branch, State 10 change/cancel. Same-batch edits to SKILL and
   `references/booking.md` per FLOW change control; the skill text tells
   the host to follow the connector's own documentation for call details
   instead of copying them.
4. Presentation: offer row labelled OpenTable with seat state and times;
   rating shown under its own name only.
5. Local record: `provider: "opentable"` in the existing booking list,
   reminder and change/cancel wiring.
6. Docs: update the OpenTable section of
   `docs/architecture/multi-provider-search.md` from
   "check first" to this design, and link this page from
   the documentation index.
7. Tests with invented fixtures: proven match, possible match dropped,
   branch conflict, hotel shared-phone trap, delisted listing (lookup hit,
   empty availability), exact and nearby slots, `not_connected`, consent
   declined, rate limit stops further calls, unknown outcome never
   retried, party above 20 refused before any call.

Rollout in stages, each usable alone: (1) read-only rescue check showing
the offer and handing off to the profile page; (2) booking through the
connector; (3) change/cancel; (4) waitlist watch, only with owner
approval. Stage 2's first live booking is an acceptance test with the
owner, on a real pick, never a synthetic test reservation.

## Open decisions for the owner

1. Rescue-only check (proposed) or check OpenTable at every pick even when
   Tabelog confirms, to compare channels?
2. Show the OpenTable rating on the offer row, or keep cards Tabelog-only?
3. Waitlist watch over OpenTable availability, given each re-check is a
   connector call?
