# Yelp integration

Yelp is a worldwide catalog. `--provider yelp` and a Yelp business URL
read public ratings, reviews, menus and photos. In the United States it also joins
default discovery and `recommend` beside Google Maps and OpenTable. It does
not compare seats or book.

## Signed-out HTTP

Yelp's HTML pages (`/biz/...`, `/search`, `/search/snippet`) are gated by
DataDome and answer plain HTTP with 403. The same signed-out visit can still
query the site GraphQL gateway:

| Request | Answer |
| --- | --- |
| `POST https://www.yelp.com/gql/batch` with the Apollo and browser fetch headers the site sends | 200 JSON. No login and no DataDome cookie |
| The same POST with a raw GraphQL document instead of a persisted `documentId` | 403 |
| Listing HTML, `/search/snippet`, business HTML | 403 DataDome |
| `GET /menu/{alias}` | 200 HTML with a schema.org `Menu` when Yelp publishes the full menu. 403 when that page does not exist |
| Photo CDN `s3-media0.fl.yelpcdn.com` … `s3-media4.fl.yelpcdn.com` | 200 |

Persisted query `documentId` hashes live in `providers/clients/yelp.py` `DOCUMENTS`.
They come from the public web bundles and can rotate on a frontend deploy.

## What each query returns

Checked over plain HTTP on 2026-12-28:

| Need | Query | Result |
| --- | --- | --- |
| Keyword and name search | `GetCommunityAnswerBusinessSearch` | `genericBusinessSearch` lists name, `encBizId`, photo and street for a `find` + `near` pair. `first` returns up to 25 rows |
| Name suggestions | `GetSuggestions` | Typeahead aliases. Cuisine words such as `sushi` return categories, so listing search does not use this as the first path |
| Alias to id | `GetBizPageInternalLinksSdui` | Resolves a URL alias to the 22-character `encBizId`. A 22-character lowercase alias is not treated as an id |
| Listing facts | `GetStructuredBusinessListData` and `GetMapData` | Alias, rating, review count, price, categories, photo, coordinates |
| Restaurant facts | `GetLocalBusinessJsonLinkedData`, hours, services | Name, rating, address, phone, hours |
| Reviews | `GetBusinessReviewFeed` | Text, rating, author, date |
| Photos | `GetScrollablePhotosData` | CDN URLs |
| Menu links and popular dishes | `GetBusinessOnTheMenuPopularXData` | Yelp menu URL, the restaurant's own menu URL, popular dish names, prices and photos |
| Full menu | `GET /menu/{alias}` | Every section and item from the page's schema.org `Menu`, including nested sections, descriptions and prices |

`--locale tw` sends `zh-TW` on `www.yelp.com.tw`. Other Tabetai locales map
to the matching Yelp host and `Accept-Language`. Search rows keep the listing
name so `--name` can match.

A cuisine word is searched as typed: `sushi`, `ramen`, `steakhouse`, `brunch`.
Place names such as `Chicago`, `New York` and `East Village, New York` go in
`near`. `--name` uses the same listing query.

`--sort rating` and `--sort reviews` reorder the fetched rows. `--min-rating`
drops rows below the floor after the listing is hydrated.

## Commands

`search`, `detail`, `card`, `gallery` and `recommend` are enabled. Combined
recommendation reads `listing`, which is the same GraphQL search with a
wider page. Detail and `menus` keep every item from the Yelp menu page.
When that page is missing, they keep the popular dishes Yelp lists for the
restaurant. There is no booking check. The reservation page
reads its times from `GET /reservations/{alias}/search_availability` (`date`, `time`, `covers`, `biz_id`), not from
GraphQL. It answers a visitor's browser, but a plain request without its cookies got 403 on 2026-12-31. So the times stay
unknown, never full.

For restaurants that publish Yelp Guest Manager inventory through Reserve with
Google, `providers/clients/google_reserve.py` reads
`maps/reserve/v/dine/c/<code>` and
`maps/reserve/dine?c=<code>&ld=<YYYYMMDDTHHMM00>&ssst=<UTC>&ps=<party>` over
plain HTTP via `transport.web.page`. `YelpCatalog.check_availability()` reuses
`venue["google_reserve_url"]` (or verifies a Google Maps match with
`same_place`), requires `partner == "Yelp"`, rejects unsupported party sizes
instead of returning fallback slots, and returns both `google_reserve_url`
(Google sign-in required to submit) and `yelp_reservation_url` (prefilled Yelp
guest-booking URL for the user's browser). `google_maps._row()` preserves
`google_reserve_url` alongside `opentable_url` and `resy_url`.

Each Yelp host starts at most one call every 0.5 s on
the whole machine. The pace lock and the 429 pause live in the account cache
(`TABETAI_CACHE_DIR`, otherwise `~/.cache/tabetai/http`). GraphQL POSTs are
marked read-only, so this process reuses the HTTPS connection.
