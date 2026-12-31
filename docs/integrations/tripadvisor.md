# Tripadvisor integration

Tripadvisor is a named worldwide catalog. `--provider tripadvisor` and a
Tripadvisor restaurant URL read public ratings, reviews, search filters,
localized text, menus and photos. It also joins mixed discovery in the cities of `_GEOS`
(`providers/adapters/tripadvisor.py`), whose ids were checked against listed addresses.
This path reads listing data without per-candidate overview requests. It does not compare seats or book.

## Signed-out HTTP

HTML listing and restaurant pages answer DataDome with 403 for plain HTTP
clients. The same signed-out visit can still query the site GraphQL gateway:

| Request | Answer |
| --- | --- |
| `POST https://www.tripadvisor.com/data/graphql/ids` with a self-issued `TAUnique` cookie and matching `X-Requested-By` header | 200 JSON. No login and no DataDome cookie |
| The same POST with neither header nor cookie | 400, empty body |
| Listing or restaurant HTML, `TypeAheadJson` | 403 DataDome |
| Photo CDNs `dynamic-media-cdn.tripadvisor.com` and `media-cdn.tripadvisor.com` | 200 |
| `GET /data/1.0/restaurant/{id}/overview` | 200 JSON with latitude, longitude, phone and address. No login |
| `GET /data/1.0/restaurant/{id}/menus` | 200 JSON with structured menu books, nested sections, item prices and the restaurant menu URL. No login |

`TAUnique` is an anonymous visitor id. The adapter mints one 180-character
token per process and never stores a login session.

Persisted query hashes live in `providers/clients/tripadvisor.py` `QUERIES`. They come
from the public web bundles and can rotate on a frontend deploy.

## What each query returns

Checked over plain HTTP on 2026-12-28:

| Need | Query | Result |
| --- | --- | --- |
| Area list and filters | `831419a1e0753467` | Name, rating, review count, address, phone, hours, cuisines, thumbnail, review snippets. Facets include cuisine, dish, meal, price and minimum rating |
| Keyword search | `e04b9250204468c8` | Eateries with localized name, rating, count, photo and hierarchy. `scope.locationId` keeps the hit inside the resolved area. The adapter then copies phone and street address from the area list, and reads coordinates from the overview JSON |
| Place name | `d7461cd5611b3929` | English names resolve to a geo id. Local names use the alias table, GEO search, restaurant-hit geo ids, a neighbourhood point, then a Japanese `area_point` plus proximity geo `057165231b5edd30` |
| Restaurant facts | `2c62a0cf3d417d75` | Name, description, phone, address, cuisines, hours. Coordinates come from the overview JSON because this query omits them |
| Overview | `GET /data/1.0/restaurant/{id}/overview` | Latitude, longitude, phone, address, rating. `tripadvisor.com.tw`, `tripadvisor.jp`, `tripadvisor.co.kr` and `th.tripadvisor.com` also return a localized name |
| Menu | `GET /data/1.0/restaurant/{id}/menus` | Menu books with nested sections, item names, descriptions and prices, plus `externalMenuUrl`. Some restaurants only publish that URL |
| Rating | `e532f86a02a3c98c` and `a14f18d64a7334d8` | Overall rating, count, histogram, localized name, primary photo |
| Reviews | `e7c3399d9751f449` | Title, text, rating, date, translation info, photo ids. `locale` selects the language; Tripadvisor machine-translates when needed |
| Photos | `da600a978c121a46` | CDN URL templates with `{width}` and `{height}` |

`--locale tw` sends `zh-TW`. Other Tabetai locales map to `zh-CN`, `en-US`,
`ko-KR` and `th-TH`. Reviews follow that locale. Search rows keep the English
GraphQL name so `--name` can match. Detail and card read overview on
`tripadvisor.com.tw`, `tripadvisor.co.kr` or `th.tripadvisor.com` for those
locales, which can return a localized name.

A cuisine word is searched in the language typed and again as the English
facet label, so `--locale en --keyword 壽司` still finds sushi. Place names
such as `西門町`, `강남` and `กรุงเทพ` resolve through the same alias and
search path. `강남` has no Gangnam geo on Tripadvisor, so the lookup stays
inside Seoul.

Detail reads content, facts, ratings and the first review page in one GraphQL
POST, then the overview and menu JSON. Hours become a weekly line. The card
keeps every menu book, nested section and item. Area lists accept `--meal lunch` and
`--meal dinner` through the meal facet. Keyword search matches the same meal
ids after overview tags, including localized labels such as `午餐`.
Area lists send `--card-accepted` as the dining-options facet `11780`.
Keyword search still reads that feature from overview tags. Keyword rows
also copy weekly hours from GraphQL detail batches of five.
`--sort rating` and `--sort reviews` read three list pages, reorder every
fetched row, then keep the asked limit.
`search --name` matches the English listing when the overview name is
translated. Place lookup tries the English alias before the typed local
name, because Tripadvisor's refer query answers English geo names first.
`--locale tw` overview names follow `tripadvisor.com.tw`. Taiwan restaurants
can return Traditional Chinese; some Japanese restaurants still come back in
Simplified Chinese. `--locale kr` and `--locale th` overview names follow
`tripadvisor.co.kr` and `th.tripadvisor.com`.

## Commands

`search`, `detail`, `card` and `gallery` are enabled. `recommend` stays off
the profile so a named Tripadvisor lookup does not become a ranking source
outside Japan. There is no booking check.

Each Tripadvisor host starts at most one call every 0.5 s on
the whole machine. The pace lock and the 429 pause live in the account cache
(`TABETAI_CACHE_DIR`, otherwise `~/.cache/tabetai/http`). GraphQL POSTs are
marked read-only, so this process reuses the HTTPS connection.
