# Wongnai integration

Wongnai is the default Thailand catalog. Search, named lookup and `recommend`
read public ratings, reviews, menus and photos. A Wongnai restaurant URL opens
the same catalog. It does not compare seats or book.

Google Maps joins named lookup and combined discovery. Tripadvisor and OpenTable also join discovery. To query Maps alone use
`--provider google_maps`. Wongnai's rating is judged by its own scale, never
by Tabelog's or Google's.

## Signed-out HTTP

Signed-out list, restaurant, review and photo pages embed `window._wn`. The
JSON `/_api` paths asked for a bot check when measured, so Tabetai reads the
same server-rendered payload the website already ships. The `/menu` page also
answered a bot check, so dishes come from the restaurant page favourites and
menu photos.

| Request | Answer |
| --- | --- |
| `GET https://www.wongnai.com/restaurants?regions=&q=` | 200 HTML. `searchResult` businesses with rating, review count, price, address and photo |
| `GET https://www.wongnai.com/restaurants/{id}` | 200 HTML. Restaurant facts, hours, favourites, menu photos and a first review page |
| `GET https://www.wongnai.com/restaurants/{id}/reviews` | 200 HTML. Review text, star rating, photos |
| `GET https://www.wongnai.com/restaurants/{id}/photos` | 200 HTML. Gallery photos |
| Photo CDN `img.wongnai.com` | 200 |
| `GET https://www.wongnai.com/_api/...` | Bot check. Not used |
| `GET https://www.wongnai.com/restaurants/{id}/menu` | Bot check. Not used |

Restaurant URLs are `https://www.wongnai.com/restaurants/{publicId}`. A slug
path on the same host still opens the restaurant.

City names resolve to Wongnai region ids: Bangkok `1`, Chiang Mai `373`,
Phuket `843`, and the other cities in the client map. Neighbourhoods such as
Sukhumvit search inside Bangkok, and the neighbourhood stays in `q` so the
list is not the whole city.

## Ratings, language and photos

Checked over plain HTTP on 2026-12-28:

| Need | Field | Result |
| --- | --- | --- |
| Rating shown on the site | `rating` / `statistic.rating` | 0–5 |
| Review count shown on the site | `statistic.numberOfReviews` | Matches the review count on the page |
| Reviews | `reviewsPage` `description` | Thai or the page locale |
| Search language | `q` | Thai cuisine words work best. English words such as `ramen` and `sushi` also return hits |
| Page language | `locale` | `th` or `en`. Other locales search in Thai |
| Photos | `defaultPhoto`, gallery `contentUrl`, review photos | `img.wongnai.com` |
| Menu | favourites `name` and `price`, menu photos | Dish rows keep priced items. Menu photos are kept separately |

Tabetai keeps the published names and reviews. Locale only changes the search
aliases: `ramen`, `拉麵` and `ราเมน` all search after the typed words.

A Bangkok popular sample on 2026-12-28 had Wongnai ratings from 3.56 to 5.0,
median 4.25. The profile scale is `(3.8, 4.8)`.

## Commands

`search`, `detail`, `card`, `gallery` and `recommend` are enabled. There is
no booking check.

`www.wongnai.com` starts at most one call every 0.5 s on
the whole machine.
The pace lock and the 429 pause live in the account cache
(`TABETAI_CACHE_DIR`, otherwise `~/.cache/tabetai/http`). This process
reuses the HTTPS connection instead of opening a new one for every call.
