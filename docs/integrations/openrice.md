# OpenRice integration

OpenRice is the default Hong Kong catalog. Search, named lookup and `recommend`
read public ratings, reviews, menus and photos. An OpenRice restaurant URL
opens the same catalog. It checks free tables and joins the seat comparison. It does not book.

Google Maps joins named lookup and combined discovery. Tripadvisor and OpenTable also join discovery. To query Maps alone use
`--provider google_maps`. OpenRice's rating is judged by its own scale, never
by Tabelog's or Google's.

## Signed-out HTTP

The JSON search and review APIs the website already calls answer plain HTTP
with no login.

| Request | Answer |
| --- | --- |
| `GET https://www.openrice.com/api/v2/search` | 200 JSON. `what`, `whatwhere`, `uiCity=hongkong`, `uiLang`, `startAt`, `rows`, `sortBy` |
| `GET https://www.openrice.com/api/v2/review?poiId=` | 200 JSON. Review text, score, photos, recommended dishes, and the restaurant `poi` |
| Photo CDNs `static1`–`static8.orstatic.com` | 200 |
| Restaurant HTML `/en/hongkong/r-...-r{id}` | Not used |

Restaurant URLs are `https://www.openrice.com/{lang}/hongkong/r-{slug}-r{poiId}`.
The poi id is the `-r` number at the end of the path.

Search `where` uses the Hong Kong district or city name. A district wins over
the city, so `Central, Hong Kong` searches Central. `Taipei` is not a
Hong Kong place. Cuisine aliases map `點心`, `dim sum` and `壽司` before the
request.

## Ratings, language and photos

Checked over plain HTTP on 2026-12-28:

| Need | Field | Result |
| --- | --- | --- |
| Rating shown on the site | list `scoreOverall` | 0–5 |
| Price band | `priceUI`, else `priceRangeId` 1–6 | Below $50 through Above $800 |
| Review score | review `scoreOverall` | 47 means 4.7. Values above 5 are divided by 10 |
| Review count shown on the site | `reviewCount` | Matches the count on the listing |
| Reviews | review `body` | Markup such as `[IMG:1]` is stripped |
| Search language | `uiLang` | `zh`, `zh-cn`, `en` or `ja` |
| Photos | `doorPhoto`, `photos`, review photos | `static1`–`static8.orstatic.com` |
| Menu | `popularDishes` and review `reviewRecommendDishes` | Dish rows keep priced items |

Detail reads the restaurant from the first review page `poi`, then from a
name search that matches the same poi id. The URL slug supplies that name
when the restaurant has no reviews. Search rows fill hours and the
price band when the review payload leaves them empty. Dedicated photo and
menu JSON paths answered 404 when measured, so the gallery uses listing
photos, restaurant photos and review photos.

A Hong Kong sushi sample on 2026-12-28 had OpenRice ratings from 3.95 to 4.78,
median 4.55. The profile scale is `(4.1, 4.8)`.

## Free times

The list search takes `bookingDate=YYYY-MM-DD` and `seat=<people>`. Each place that takes bookings then has a
`tmBookingWidget` with the `timeSlots` of that day. Checked on 2026-12-31 with 30 restaurants:

- A slot counts when `isDisabled` is false and `bookableSeats` is at least the party.
- The answer lists times even for 20 people where `maxSeatPerBook` is 12, and for a day after `maxBookingDate`. Read
  `poiBookingInfo` first.
- A place without a widget takes no online booking. A place that is missing from the dated search is unknown, not full.
- The restaurant page itself answers a program with a check for visitors, so only the search is read.

## Commands

`search`, `detail`, `card`, `gallery`, `recommend`, `vacancy` and `booking-check` are enabled.

`www.openrice.com` starts at most one call every 0.5 s on
the whole machine.
The pace lock and the 429 pause live in the account cache
(`TABETAI_CACHE_DIR`, otherwise `~/.cache/tabetai/http`). This process
reuses the HTTPS connection instead of opening a new one for every call.
