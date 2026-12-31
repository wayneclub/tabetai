# TheFork integration

Read-only integration for [TheFork](https://www.thefork.com/) backed by its
public GraphQL gateway (`src/tabetai/providers/clients/thefork.py`,
`src/tabetai/providers/adapters/thefork.py`). Select it with `--provider thefork`
or any supported TheFork / LaFourchette restaurant URL.

It supports `search`, `detail`, `card`, `gallery`, `recommend`, `vacancy`, and
`booking-check` (`booking_module="thefork"`). It never submits, modifies, or
cancels reservations.

## Transport, connection reuse, and caching

All requests leave through `tabetai.providers.transport.browser_http`'s shared
keep-alive `curl_cffi` session (`fetch_text`), respecting `host_turn` pacing
(`Rule(0.5, alone=True)` for `www.thefork.com`) and per-provider cooldowns.
No login session or stored cookies are used.

- `POST https://www.thefork.com/api/graphql` with
  `Apollographql-Client-Name: core-front-browser`,
  `Accept: application/graphql-response+json,application/json;q=0.9`,
  `Content-Type: application/json`, `Accept-Language`, and `Timezone`.
- Image CDN: `cdn.thefork.com` (official shop `photos` are placed first in
  `hero_photo_urls` and reused by `gallery()` with zero extra HTTP calls).
- Read-only operations reuse `DiskCache("answers")` and single-flight
  `web.one_reader(...)`:
  - `RestaurantDetail`, `RestaurantMenuOverview`: 900 s (`reading.PAGE_S`)
  - `RestaurantAndDinersPhotos`, `SeoCrossSellRestaurants`: 3600 s
    (`reading.LIST_S`)
- Availability operations (`AvailabilityDatesSlots`, `AvailabilityTimeSlots`,
  `AvailabilityPartySizes`) are never cached.
- Detail + menu + photos are sent in one batched GraphQL POST; availability
  dates + times + party sizes are sent in one batched POST.

## Multi-language

`Accept-Language` is mapped from Tabetai locales (`en` -> `en-US`,
`fr` -> `fr-FR`, `es` -> `es-ES`, `it` -> `it-IT`, `de` -> `de-DE`,
`pt` -> `pt-PT`, `nl` -> `nl-NL`, `sv` -> `sv-SE`, `pl` -> `pl-PL`,
`tw` -> `zh-TW`, `cn` -> `zh-CN`, `ja` -> `ja-JP`, `ko` -> `ko-KR`).

Probed live on restaurant `4712` (Le Train Bleu): `en-US`, `fr-FR`, `es-ES`,
`it-IT`, and `de-DE` localize cuisine/country labels (and descriptions where
translated); `zh-TW` and `ja-JP` fall back to English.

## GraphQL operations

| Need | Operation | Notes |
| --- | --- | --- |
| Discovery | `SeoCrossSellRestaurants` | Returns 20 restaurants around `(countryId, latitude, longitude)` with `legacyId`, `name`, `slug`, `servesCuisine`, `aggregateRatings.thefork`, `avgPrice`, `mainPhotoUrl`, `formattedShortAddress`, `distinctions`, and `deals`. Client applies keyword, cuisine (`_FILED_AS` holds TheFork's own labels, such as `Pizzeria` for pizza), `min_price`/`max_price`, `min_rating`, `deals_only`, `sort` (`rating`, `reviews`, `price_asc`, `price_desc`), and `limit`. |
| Detail | `RestaurantDetail` | Hours of the week (`openingHours`, one line a day from Monday, `-` for a day off, null for some places), address, phone, coordinates (`geo`), `description`, `chefName`, `foodRequirements`, `style`, `isBookable`, `hasStock`, TheFork & Tripadvisor ratings, `avgPrice`, `awardsV2`, `topChart`, and `distinctions`. |
| Menu | `RestaurantMenuOverview` | Structured `aLaCarte.sections[].items[]` with `name`, `description` / `menu_description`, `isMainDish`, `priceAmount` (`value`, `isoCurrency`, `decimalPosition`), `menuPhotos`, `foodPhotos`, `presetMenus`, and `pdfMenus` page count. |
| Photos | `RestaurantAndDinersPhotos` | Official shop `photos` and paginated `customerPhotos` on `cdn.thefork.com`. |
| Reviews | `ReviewsList` | The ten newest with a comment: `dinerRating.globalRating` out of ten, `mealDate`, `comment.content` and its language. Names of guests are not asked for. |
| Availability | `AvailabilityDatesSlots`, `AvailabilityTimeSlots`, `AvailabilityPartySizes` | Dates and start times for one party size, each with its `bestOffer`, and the party sizes that the place takes. |

## Badge and markets

- `src/tabetai/presentation/muse/platforms/thefork.webp` is a 96×96 square
  lossless WebP monogram (`TF` on `#00665C`).
- Declared markets: `FR`, `ES`, `IT`, `GB`, `DE`, `NL`, `BE`, `CH`, `PT`, `AT`,
  `SE`, `PL` with a 10-point rating scale `(7.5, 9.8)`.
- TheFork joins discovery in all twelve markets. It lists the places nearest to
  a city centre, so only the cities in `CITY_POINTS` are asked (`listed_city`).
  Another city gets no rows, never those of the country's default city.
- List rows carry the address and coordinates, which match a place with its row on another platform.
- One answer has 20 places and there is no page number. `excludedRestaurantUuids` names the places already read, so
  the next answer has the next 20. `listing_page` reads on that way, and mixed discovery reads what fits in its time.
- A cuisine, a word and a price are matched on the rows. A search on TheFork alone (`search_page`) reads five pages at once
  when it has such a filter, and up to 15 in all. `listing` reads up to three.
- Reviews need no sign-in. They have an operation of their own, and `RestaurantDetail` has no field for them. It takes
  only the UUID: a list row has it (`uuid`), so the reviews join the detail request, and a bare link needs a second one.
  The website translates them into English only, so readers of other languages get the guest's own words.
- Ratings are out of ten (`rating_max` in `platforms.json`). Cards show `9.4/10`, and shared rules read them with
  `five_point` and `meets` in `domain/platforms.py`. The average price fills `price_min` and `price_max`.
- `enrich_shortlist` comes from `ReviewList`: ranking uses the list row, and only the chosen places are read in full.
- It is a `seats` source in its twelve countries. `AvailabilityTimeSlots` takes the day and the party size, and a time
  counts only with `hasNormalStock`. A party size that the place does not take says nothing about the day.
- A discount depends on the day, the time and the party size: one place gave nothing for one guest, 30% for two and 20%
  for eleven. `calendar` returns what the seat read already told: `day_states`, `day_offers` (the best of each day) and
  `time_offers`. It counts only for a booking on TheFork: the card says so, and a comparison of platforms keeps it in TheFork's row, and it sends no request of its own.
- `counterpart` finds a known restaurant by its position and name, since TheFork cannot search by name.

A place without party sizes and days takes no online booking. A day without times is full only when later days have a
table. A weekday that has none over four weeks is a day without booking, and a day more than about three months ahead
is not on sale yet.

## Verification

- Sanitized fixtures captured from `Le Train Bleu` (`r4712`) live in
  `tests/fixtures/thefork/`.
- Offline unit tests in `tests/test_thefork.py` cover URL/ID parsing (including
  shared `listing.place_id` username rejection), locale mapping, city
  resolution, filtering/sorting/limits, menu & photo extraction, zero-extra-call
  gallery reuse, disk caching vs live-only availability, default
  `browser_http.get_session().fetch_text` wiring, challenge/429 handling,
  times for the party size, days that are full or not on the list, and regional
  URL TLD market inference.
- Probe entry registered in `tools/check_platform_apis.py`.
