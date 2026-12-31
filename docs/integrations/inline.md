# inline integration

inline is the reservation partner in Taiwan, Singapore and Hong Kong. Its own
search joins discovery in Taiwan only. Google Maps stays the default catalog in
Taiwan and Singapore, and OpenRice in Hong Kong. After a place is chosen, inline looks up the same Google place id
and can add the booking link, price band, photos, menu photos and seats.
`--provider inline` and an `inline.app` booking URL read the same public
facts. Tabetai never submits, changes or cancels a booking.

## Signed-out HTTP

Dining search and place preview answer plain HTTP with no login. Detail reads
the booking JSON endpoints directly instead of the HTML page.

| Request | Answer |
| --- | --- |
| `GET https://diner-network-api.inline.app/diner-network/search` | 200 JSON. City, keyword, rating, photos, menu schedules |
| `GET https://diner-network-api.inline.app/diner-network/restaurant-card-preview/{placeId}` | 200 JSON. Name, address, phone, reviews, photos, menu schedules |
| `GET https://inline.app/booking/api/branch/{companyId}/{branchId}` | 200 JSON. Name, address, phone, coordinates, photos |
| `GET https://inline.app/api/menus?companyId=&branchId=&time=` | 200 JSON. The menu photos shown for that instant. The same path without `time` answers 500 |
| `POST https://diner-network-api.inline.app/diner-network/discover/bookable-timeslots` | 200 JSON. Open start times |
| Photo CDN `inline.imgix.net` | 200 |

inline publishes menus as photos, not as dish rows. Dining preview groups
those photos into `default`, `time_limit` and `repeat_weekly` schedules.
Tabetai keeps every unique `inline.imgix.net` menu photo, in that schedule
order, and also reads `/api/menus` so a booking URL still gets the current
pages. Photo URLs from other hosts are dropped.

## Commands

`search`, `detail`, `card`, `gallery`, `vacancy` and `booking-check` are enabled. Times are read for the asked
party size, and a failed read is an error, never "no seats". Each day has a `status`: `open`, `closed` or
`booking-off` (no online booking that day). An `open` day without times is full, or `no_table_for_this_party` when
two people still find one. The answer leaves out days after the last one on sale, so a read from today to the asked
day finds that last day (`open_until`). `vacancy` asks inline by itself in Taiwan and
Hong Kong. The search reads an area outside Taiwan as words, so "Hong Kong" also finds
a shop of that name in Singapore. Places outside the asked country are left out, and a name without a result is searched
again without the area. Detail and card keep
`menu_photos` and the schedule books in `menus`. A Taiwan card can take those
menu photos from the inline page of the chosen place. There is no booking
submit.

Each inline host starts at most one call every 0.5 s on
the whole machine. The pace lock and the 429 pause live in the account cache
(`TABETAI_CACHE_DIR`, otherwise `~/.cache/tabetai/http`). Read-only
timeslot POSTs reuse the HTTPS connection.
