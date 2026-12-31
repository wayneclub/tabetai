# Kakao Map integration

Kakao Map (카카오맵) is a Korea restaurant catalog beside Naver Place. Search,
named lookup and `recommend` can use it. A Kakao Map place URL reads public
ratings, reviews, menus and photos. It does not compare seats or book.

Naver Place stays the default in Korea. Kakao Map joins discovery and named
lookup, the same way Yelp joins Google Maps in the United States. A place
already on the Naver list stays one Naver row.

## Signed-out HTTP

Kakao Map search JSON (`/api/v1/mapsearch/map`) asks for a gate token, so
Tabetai does not call it. The official Local REST API needs a key and returns
no ratings. Daum search HTML lists the same Kakao Map places, with the star
rating and review count the map shows. Place detail, reviews, menus and photos
then come from the unsigned place API.

| Request | Answer |
| --- | --- |
| `GET https://search.daum.net/search?w=tot&q=` | 200 HTML. Place rows with Kakao Map ids, ratings and review counts |
| `GET https://place-api.map.kakao.com/places/panel3/{id}` | 200 JSON. Name, address, phone, coordinates, rating, weekly hours, official menus, delivery menus, menu photos |
| `GET https://place-api.map.kakao.com/places/tab/reviews/kakaomap/{id}?page=` | 200 JSON. Review text, star rating, photos. Next page uses `page` |
| `GET https://place-api.map.kakao.com/places/tab/photos/{id}?page=` | 200 JSON. Photo tab, 30 per page. Next page uses `page` while `has_next` is true |
| Photo CDN `t1.kakaocdn.net` | 200 |
| `GET https://map.kakao.com/api/v1/mapsearch/map` | Gate token required. Not used |
| `GET https://dapi.kakao.com/v2/local/search/keyword.json` | 401 without a REST key. Not used |

The first Daum page is the list Tabetai reads. Later pages are drawn by the
page script, so a search stays on that first collection. Rating and review
order are applied locally after the list is read.

One list has six places. A search that names no food also asks for 한식, 고기집 and 일식,
which gives up to 24. Other wordings of one food return the same places, so a food in all of
Seoul, Busan or Jeju is also asked for in three districts of it (`_DISTRICTS`). A food in one district stays at six.

Place URLs are `https://place.map.kakao.com/{id}`. A Map URL that names
`itemId` opens the same place. Photo URLs are kept only when they come from
Kakao or Daum image hosts, or from a Naver blog photo Kakao itself shows.

## Ratings, language, menus and photos

Checked over plain HTTP on 2026-12-28:

| Need | Field | Result |
| --- | --- | --- |
| Rating shown on the site | Daum `f_red` / panel `kakaomap_review.score_set.average_score` | 0–5. A missing score means unrated |
| Review count shown on the site | Daum count / `score_set.review_count` | Matches the Kakao Map review count. Blog counts are separate |
| Reviews | `reviews.contents` | Korean |
| Search language | Daum `q` | Korean place and cuisine words work best. `Seongsu ramen` also returned Seongsu ramen shops |
| Photos | panel `photos.photos.url`, photo tab `photos.url`, review `photos.url` | `t1.kakaocdn.net` |
| Menu | panel `menu.menus.items`, `yogiyo_menus.items`, `yogiyo_pickup_menus.items` | Every official item, plus delivery and pickup items that are not already listed. Descriptions come from `description`, `desc` or `ai_mate_desc` |

Tabetai maps typed place and cuisine words onto Korean before the request,
the same way Naver Place search does: `Seongsu` and `聖水洞` search `성수동`;
`ramen` and `拉麵` search `라멘`.

A sample of Daum place rows on 2026-12-28 had Kakao Map ratings from 2.7 to
4.9. Most rows sat between 3.8 and 4.6. The profile scale is `(3.8, 4.7)`.

On 2026-12-28, 멘야코노하 성수 published 7 official menu items. 멘야포모 서울숲점
published 1 official item and 30 delivery items; Tabetai kept 30 unique
dishes with prices, descriptions and photos.

## Commands

`search`, `detail`, `card`, `gallery` and `recommend` are enabled. There is no
booking check. `--provider kakao` names this catalog. Without `--provider`,
Korea still starts from Naver Place and asks Kakao Map beside it. Detail and
`menus` keep every menu item, price, description and menu photo.

Each Daum or Kakao host starts at most one call every 0.5 s on
the whole machine. The pace lock and the 429 pause live in the account cache
(`TABETAI_CACHE_DIR`, otherwise `~/.cache/tabetai/http`), so a second command
or a process that overrides `HOME` waits for the same turn. This process
reuses the HTTPS connection instead of opening a new one for every call.
