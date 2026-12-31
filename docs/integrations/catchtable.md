# Catchtable integration

Catchtable is the Korea reservation catalog. Search, named lookup and
`recommend` can use it. A Catchtable shop URL reads public ratings, reviews,
menus, photos and open seats. Tabetai never submits, changes or cancels a
booking.

Naver Place stays the default in Korea. Catchtable is a partner: after a
Naver or Kakao Map place is chosen, Catchtable looks up its own page and can
add the booking link, price band, photos, rating and seats. The match counts
only when name and position, phone or street agree.

## Signed-out HTTP

The global API host `https://api.catchtable.net` answers plain HTTP with no
login. Availability POSTs use the same public payload encoding the Catchtable
site uses. `/api/v5/review/all` returned 404 on this host; `/api/v6/review/all`
asks for a login cookie. Recommended reviews answer `/api/v5/review/recommend`.

| Request | Answer |
| --- | --- |
| `GET /api/v6/search/keyword?q=&page=&localeCode=` | 200 JSON. Shops with rating, review count, photo, coordinates |
| `GET /api/v5/shop/detail?shopRefOrAlias=&localeCode=` | 200 JSON. Name, address, phone, hours, prices, photos, rating histogram |
| `GET /api/v5/shop/detail/menu?shopRefOrAlias=&localeCode=` | 200 JSON. Category headers, every item, origin names, descriptions, prices and menu photos |
| `GET /api/v5/shop/photo?shopRef=&scrollKey=&size=` | 200 JSON. Shop photos. Next page uses `scrollKey` while `hasNext` is true |
| `GET /api/v5/review/recommend?shopRef=&page=&size=&localeCode=` | 200 JSON. Recommended review text, score, photos. Signed-out pages return three reviews |
| `GET /api/v6/review/all` | 403 without a login cookie. Not used |
| `POST /api/v5/shop/timeslot-enc` | 200 JSON. Open start times for a date and party size |
| `POST /api/v5/shop/dayslot-enc` | 200 JSON. Days that still sell seats |
| Photo CDN `ugc-images.catchtable.co.kr` | 200 |

`localeCode` translates shop names, addresses, cuisine and menus. `zh-TW`,
`en-US`, `ja-JP` and `ko-KR` all answered. Keyword search is strongest with
one place or cuisine phrase: `라멘` and `성수동` returned shops, while
`성수동 라멘` returned none. Cuisine-only pages also missed Seongsu ramen
shops that the `성수` area list still named. Tabetai then reads that area
list and keeps shops whose cuisine matches.

Shop URLs are `https://www.catchtable.net/shop/{alias}`. Photo URLs are kept
only when they come from Catchtable image hosts.

## Ratings, language, menus and photos

Checked over plain HTTP on 2026-12-28:

| Need | Field | Result |
| --- | --- | --- |
| Rating shown on the site | `review.totalScoreAvg` / `shopReviewMetaData.avgScore` | 0–5 |
| Review count shown on the site | `review.totalCount` / `shopReviewMetaData.reviewCount` | Matches the shop review count |
| Reviews | `reviewList.reviewContent` | Locale can translate the excerpt. Signed-out recommend returns three reviews |
| Search language | `q` and `localeCode` | English cuisine words and Korean place names both work when asked alone |
| Photos | `previewImage`, `heroImages`, photo list `originalUrl`, review `originalUrl` | `ugc-images.catchtable.co.kr` |
| Menu | `subMenuOfCategoryList`, `noCategoryMenuList`, `mainMenuList`, `menuImageList` | Every item. Names and descriptions fall back to `menuNameOrigin` and `menuDescOrigin` when the locale fields are empty |

A keyword sample on 2026-12-28 had Catchtable ratings from 3.2 to 5.0. Busy
shops sat between 4.6 and 4.8. The profile scale is `(4.2, 4.9)`.

On 2026-12-28, MENKUDO SEONGSU published 12 category items; Tabetai kept all
12 with prices, descriptions and photos. bills Gangnam published 23
uncategorized items and 6 menu photos.

## Commands

`search`, `detail`, `card`, `gallery`, `recommend`, `vacancy` and `booking-check` are enabled. There is no
submit. Times are read for the asked party size. `timeSlotState` tells why a day has none: `PERIOD_EXCEEDED`
and `NOT_OPENED_YET` are `not_open_yet`, `ONLINE_DISABLED` is `no_online_booking`, and
`PERSON_COUNT_OUT_OF_RANGE` is a party that is too small or too large. None of them means full. `--provider catchtable` names this catalog.
Without `--provider`, Korea still starts from Naver Place. With a date, a
card can show the times Catchtable sells. Detail and `menus` keep every menu
item, price, description and menu photo.

`api.catchtable.net` starts at most one call every 0.5 s on
the whole machine. The pace lock and the 429 pause live in the account cache
(`TABETAI_CACHE_DIR`, otherwise `~/.cache/tabetai/http`). Read-only
availability POSTs reuse the HTTPS connection.

### Mixed recommendation detail checks

Match Korean aliases using name_ko. Reject distant candidate pins before
loading the profile and reject a mismatched shop reference. Fetch a menu only
for a proven identity. A proven menu can fill an empty card even without menu
photos. Preserve the primary menu and label a supplemental text menu with
menu_provider. A matching directory entry is never proof of available seats.

## Remote waitlist

The public detail client returned REGISTERED with REMOTE_WAITING_GLOBAL for
[Haidilao Myeongdong](https://www.catchtable.net/shop/haidilao_myungdong).
A closed comparison shop returned an empty service list. A standalone page
request returned 403. Only explicit remote service on a registered shop
exposes `remote_waitlist_url`. On a partner card require a verified branch.
The [visitor guide](https://english.visitkorea.or.kr/svc/contents/contentsView.do?menuSn=219&vcontsId=1590988)
describes live queue counts in the app. The detail response does not establish
a current count or admission. No join, cancellation or account action was tried.

A second check compared branches of London Bagel Museum. Incheon listed
both WAITING_GLOBAL and REMOTE_WAITING_GLOBAL. Busan listed WAITING_GLOBAL
alone and received no remote link. Two Haidilao branches also listed
remote waiting. Two Myeongdong restaurants listed DINING_GLOBAL alone.
Keyword results did not expose the same flags. Check the exact branch detail.
