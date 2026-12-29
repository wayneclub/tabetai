# iFoodie integration

iFoodie (愛食記) is a named Taiwan catalog. `--provider ifoodie` and an iFoodie
restaurant URL read public ratings, reviews, search filters, menus and photos. It also
joins Taiwan mixed discovery where the area resolves. It does not compare seats or book.

## Signed-out HTTP

The public site answers plain HTTP with no login. The Next.js pages embed
`__NEXT_DATA__`, and the same visit can query the JSON API the web bundles use:

| Request | Answer |
| --- | --- |
| `GET https://ifoodie.tw/api/restaurant/explore/` | 200 JSON. City, district, keyword, `order_by`, `price_level` and `opening` |
| `GET https://ifoodie.tw/api/restaurant/{id}/?web_page=true` | 200 JSON. Name, address, phone, hours, iFoodie rating, dish names, optional `menu_url` |
| `GET https://ifoodie.tw/api/restaurant/{id}/dish/` | 200 JSON. Recommended dishes with price, photo and recommend count |
| `GET https://ifoodie.tw/api/restaurant/{id}/menu/?tok=ifoodie` | 200 JSON. Menu photos. The public web client sends `tok=ifoodie`. The same path without that query answers 401 |
| `GET https://ifoodie.tw/api/checkin/?restaurant_id={id}` | 200 JSON. Review text, optional star rating, photos |
| `GET https://ifoodie.tw/api/restaurant/{id}/photos/` | 200 JSON. Gallery `src` URLs |
| `GET https://ifoodie.tw/api/restaurant/search/?q=` | 200 JSON. Name lookup |
| Photo CDNs `lh3`–`lh6.googleusercontent.com`, `lh3`–`lh6.ggpht.com`, `pic.pimg.tw` | 200 |

Query keys are snake_case. The browser client sends camelCase and the site
rewrites them; a raw `restaurantId` check-in read returns an empty list.

City names must be the Chinese forms iFoodie stores, such as `台北市`.
`Taipei` and `臺北市` are mapped before the request. `order_by` accepts
`rating`, `popular` and `recent`. `price_level` is `1`–`4`.
`order_by=rating` follows the imported score and puts unrated shops first, so
Tabetai asks for `popular` and then sorts by `ifoodie_rating`. Search keeps
reading pages until the rating floor leaves enough rows.

## Ratings, language and photos

Checked over plain HTTP on 2026-12-28:

| Need | Field | Result |
| --- | --- | --- |
| Rating shown on the site | `ifoodie_rating` | 0–5. `0` means unrated. `rating` is a separate imported score and is not used |
| Review count shown on the site | `visit_cnt` | Matches the “則評論” count. `review_cnt` is a larger imported count and is not used |
| Reviews | `/checkin/` `message` | Traditional Chinese. A blog check-in can have `rating` 0 |
| Search language | `q` | Chinese cuisine words work best. English words such as `ramen` and `sushi` also return hits |
| Page language | HTML and API | Traditional Chinese only. `Accept-Language` and `/en/` do not translate the catalog |
| Photos | `cover_url`, `ai_photos`, gallery `src` | Google user-content and Picasa hosts `lh1`–`lh6`, plus `pic.pimg.tw`. A blog cover is kept only when no CDN photo is present |
| Menu | `/dish/` `name` and `price`, `/menu/` photo `url` | Dish rows keep every priced item. When the dish list is empty, detail falls back to the published `dish_names`. Menu photos are kept separately. Some shops only publish photos |

Tabetai keeps the published Traditional Chinese names and reviews. Locale
only changes the search aliases: `ramen`, `라면` and `拉麵` all search `拉麵`
after the typed words. Place names such as `Taipei`, `台北` and `西門町`
resolve to iFoodie's city and district labels.

A popular Taipei sample on 2026-12-28 had iFoodie ratings from 3.8 to 5.0,
median 4.3. The profile scale is `(3.8, 4.8)`.

## Commands

`search`, `detail`, `card` and `gallery` are enabled. Detail and card keep
the priced dish list, menu photos and `menu_url`. `recommend` stays off
the profile so a named iFoodie lookup does not become a ranking source
outside Japan. There is no booking check.

`ifoodie.tw` is asked one call at a time on the whole machine, 0.5 s apart.
The pace lock and the 429 pause live in the account cache
(`TABETAI_CACHE_DIR`, otherwise `~/.cache/tabetai/http`). This process
reuses the HTTPS connection instead of opening a new one for every call.
