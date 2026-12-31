# Naver Place integration

Naver Place (네이버 플레이스) is the default restaurant catalog in Korea, the
same role Google Maps has in other countries outside Japan. Search, named
lookup and `recommend` use it. A Naver Place or Naver Map restaurant URL reads
public ratings, reviews and photos. It checks free
times on Naver Booking and joins the seat comparison. It does not book.

Naver Search, Place and Map share the same numeric place id. Search HTML for
`성수 담린` contained `2020387835`, the same id as
`https://m.place.naver.com/restaurant/2020387835/home`. Tabetai uses Place
GraphQL rather than Map search JSON.
A Map URL of the form `https://map.naver.com/p/entry/place/{id}` still opens
that restaurant.

## Signed-out HTTP

The public GraphQL gateway answers plain HTTP with no login. A GET without
`Content-Type: application/json` is refused as CSRF or 429. HTML listing pages
also embed `window.__APOLLO_STATE__`, but pagination and review cursors live
on GraphQL.

| Request | Answer |
| --- | --- |
| `POST https://api.place.naver.com/graphql` `getRestaurants` | 200 JSON. Query, `start`, `display`, `sortingOrder`, `filterOpening` |
| The same POST `getDetail` | 200 JSON. Name, address, phone, coordinates, rating, menus, photos |
| The same POST `getVisitorReviews` | 200 JSON. Review text, star rating, photos. Next page uses `after` with the last `cursor` |
| The same POST `getVisitorReviewPhotosInVisitorReviewTab` | 200 JSON. Gallery `originalUrl` values |
| Photo CDNs `ldb-phinf.pstatic.net`, `pup-review-phinf.pstatic.net`, `naverbooking-phinf.pstatic.net` | 200 |
| `GET https://map.naver.com/p/api/search/allSearch` | Not used |

`start` is 1-based. `sortingOrder=reviewCount` ranks by visitor review count.
`sortingOrder=precision` is the site default. Rating order is applied locally
after the list is read, because a rating sort was not accepted.

Search, Place and Map are one catalog. Booking remains a separate page. See the handoff below. Photo URLs are kept only when they come from those
Naver image hosts.

## Ratings, language and photos

Checked over plain HTTP on 2026-12-28:

| Need | Field | Result |
| --- | --- | --- |
| Rating shown on the site | `visitorReviewScore` / `visitorReviewStats.review.avgRating` | 0–5. A missing score means unrated |
| Review count shown on the site | `visitorReviewCount` / `totalCount` | Matches the visitor-review count. Blog counts are separate |
| Reviews | `visitorReviews.items.body` | Korean. `translatedText` stayed empty even with `Accept-Language: en` |
| Search language | `query` | Korean place and cuisine words work best. English words such as `Seoul sushi` also return hits. `聖水洞 美食` returned none |
| Page language | `Accept-Language` | `en`, `zh-TW`, `zh-CN` and `ja` translate names, categories, addresses and menus. The Chinese responses used Simplified characters even for `zh-TW`. Thai stayed Korean |
| Photos | `imageUrl`, detail `images.origin`, review `originalUrl` | `ldb-phinf`, `pup-review-phinf` and booking photo hosts |

Tabetai maps typed place and cuisine words onto Korean before the request:
`Seongsu`, `聖水洞` and `성수동` search `성수동`; `ramen` and `拉麵` search
`라멘`, while `라면` stays `라면`. Extra words stay in the query, so
`성수동 연무장길` is not cut down to `성수동`, and `서울숲` is not read as
`서울`. Locale then sets `Accept-Language`, so an English lookup can return
`MENKUDO Seongsu` for `멘쿠도 성수점`. Review excerpts stay in the published
language.

A Seongsu sample of 50 restaurants on 2026-12-28 had visitor ratings from
4.49 to 4.99, median 4.89. The profile scale is `(4.5, 5.0)`.

## Commands

`search`, `detail`, `card`, `gallery` and `recommend` are enabled. `vacancy` and
`booking-check` read Naver Booking. Kakao Map joins beside it. Catchtable completes a card after
a pick. `--provider google_maps` still works in Korea when the user asks for
Google.

GraphQL is asked one call at a time on the whole machine, 0.1 s apart. The
pace lock, the 429 pause and the GraphQL cache live in the account cache
(`TABETAI_CACHE_DIR`, otherwise `~/.cache/tabetai/http`), so a second command
or a process that overrides `HOME` waits for the same turn and sees the same
pause. When Naver keeps limiting, the pause grows from 60 s to 5, 15, 30 and
60 minutes. On 2026-12-29 it was still limiting after a 5-minute pause, four
times in a row. A test with an empty cache sets `TABETAI_PAUSE_DIR` to keep
heeding the pause. A successful list is reused for 1 hour, reviews and photos for 12 hours,
and a place page for 15 minutes because it says whether the place is open now.
`TABETAI_NO_CACHE=1` skips that reuse and still keeps the gap. Detail reads
the place page and visitor reviews in one POST, and a gallery read adds the
photo operation to that same POST. Places read at the same moment share one
POST, so a shortlist of five costs one request instead of five. A search that needs several pages asks
for those `getRestaurants` pages in one POST. GraphQL POSTs are marked
read-only, so this process reuses the HTTPS connection to
`api.place.naver.com` instead of opening a new one for every call.

The [official local search](https://developers.naver.com/docs/serviceapi/search/local/local.md)
needs app credentials and returns name, address and coordinates. It does not
return visitor ratings, visitor reviews, menus or photos, so it cannot replace
Place GraphQL as the Korea catalog. Naver stays that catalog: Kakao Map joins
beside it, and only fills in when Naver is paused. A 429 pauses Naver only.

## Signed-out discovery and booking handoff

The [Map chart](https://help.naver.com/service/5637/contents/24329?lang=ko&osType=MOBILE)
and [personalized themes](https://m.smartplace.naver.com/notices/1126)
are separate surfaces. Map returned an application shell. Search HTML for
Seongsu and Gangnam Station included badges. Place lists returned them with
the business ID in the existing query. A Place HTML read also returned 429.

- `search --area 聖水洞 --sort trending` puts weekly popularity and reservation
  growth badges first within the fetched candidates. Preserve native order
  within each group. Local reservation highlights stay separate. Coupons and
  review counts never establish weekly growth. No complete chart is available.
  In a staged `search --market KR --area 강남역 --locale kr --limit 20`, two
  local badges explicitly said Seocho-dong reservations #3 and #5. A translated
  badge can omit the number. Preserve the source district and metric. The
  position in a search result is unrelated to that reservation rank.
- Searches for 성수동 데이트 맛집 and 성수동 혼밥 맛집 each returned 20 places
  with different leading results. The keyword aliases use these searches.
  They do not reproduce the personalized feed.
- Four Seongsu booking pages returned HTTP 200 and matched the listed names.
  The numeric booking business ID differs from the Place ID. Only hand off
  the booking page. No deposit or confirmation was validated. [Naver booking instructions](https://help.naver.com/service/11713/contents/3751)
  begin with sign-in.

## Free times

The place page gives `naverBooking { bookingBusinessId }`. `clients/naver_booking.py` then asks `booking.naver.com` for the
items of that business and the hours of one day. Only table items count, so cakes and pickup are left out. An hour is free
when the places left in it fit the party and its own `minBookingCount` and `maxBookingCount` allow it. The item often has
0 there while the hours have the real limits (all 22 such items with hours in Seoul on 2026-12-31). 0 in an hour means no limit but the
places left, as in the script of the booking page. An item of the type `ARRANGEMENT` counts tables. When
`additionalPropertyJson.arrangementCountSetting` states the smallest and largest party, that party takes one table. Without
the setting a free table stays unknown, and with none left it is full. None of 46 restaurants in Seoul had such a table. Cakes and snacks may be filed as such items too.
When no hour is on sale, `daily { date }` gives the state of each day for the next 180 days in one request. A day after the
last one with `isSaleDay` is `not_open_yet`, and `open_until` names that last day. A day before it is `no_booking_day`: the
restaurant did not open it for online booking, which is never "full".
Some items have no `bizItemSubType`: the name then tells a table
from a cake or a pickup order. Checked on 2026-12-30 with one restaurant that Catchtable also sells: both listed 19:00.
