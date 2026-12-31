# Zomato integration

Read-only, pure-HTTP integration for [Zomato](https://www.zomato.com/dubai/restaurants)
(`src/tabetai/providers/clients/zomato.py`,
`src/tabetai/providers/adapters/zomato.py`). Select it with
`--provider zomato` or any supported `www.zomato.com/<city>/<slug>` URL.

It supports `search`, `detail`, `card`, `gallery`, `recommend`, `vacancy`, and
`booking-check` (`booking_module="zomato"`). It never submits, modifies, or
cancels reservations.

## Transport, connection reuse, and caching

All requests leave through `tabetai.providers.transport.web.urlopen`,
respecting `host_turn` pacing (`Rule(0.4, alone=True)` for `www.zomato.com`)
and per-provider cooldowns. No login session or stored cookies are persisted.

- Initial search / detail / menu / photos / reviews:
  `GET https://www.zomato.com/webroutes/getPage?page_url=<path>`
  (cached in `DiskCache("answers")` with `web.one_reader`: `LIST_S` for search
  and photos, `PAGE_S` for detail, menu, and reviews).
- CSRF bootstrap for POST search and slot checks:
  `GET https://www.zomato.com/webroutes/auth/csrf` (cached in memory for 10 min).
- Sorted / filtered / paginated search:
  `POST https://www.zomato.com/webroutes/search/home` with `x-zomato-csrft`.
- Suggestions: `GET https://www.zomato.com/webroutes/search/autoSuggest`.
- Live availability:
  `GET https://www.zomato.com/webroutes/book/getTimeSlots?resId=<id>&date=YYYY-MM-DD&partySize=N`
  (**never cached**).
- Image CDN: `b.zmtcdn.com` (thumbnail fit/crop query parameters are stripped
  to obtain original high-resolution bytes; `hero_photo_urls` are cached on
  the catalog instance so `gallery()` after `detail()` makes zero extra calls).

The booking page lists the 14 days on sale, each with its party limits. A later day is `not_open_yet`, and a party
outside the limits is told so. When two people find a time and the asked party does not, that is
`no_table_for_this_party`. An empty answer alone stays unknown.

## Multi-language

Tabetai maps locales to `Accept-Language` headers and applies Zomato's
verified `hrefLangInfo` URL prefixes (`hi`, `bn`, `te`, `ta`, `kn`, `mr`, `gu`,
`pa`, `ml`, `or`, `hi-en`, `es`). Locales not served with a dedicated Zomato
prefix (`zh-TW`, `zh-CN`, `ja`, `ko`, `ar`, `fr`) fall back cleanly to the
English UAE routes without triggering 404 responses.

## Cities, sorting, and filters

Supported UAE city slugs: `dubai`, `abudhabi`, `sharjah`, `ajman`,
`ras-al-khaimah` (with multilingual aliases in English, Traditional/Simplified
Chinese, Japanese, Korean, and Arabic).

Server-side sort values via `POST /webroutes/search/home`:
`popularity_desc`, `rating_desc`, `cost_asc`, `cost_desc`, `distance_asc`.

Server-side filters: cuisine slug URLs (`/<city>/restaurants/<cuisine>`),
`rating_range`, `cft` (cost for two, derived from `budget_max`), and
`open_now` (from `going_now`). Keyword searches without `genre` try the
cuisine slug route first to avoid an extra full-city fetch, and fall back to
`GET /webroutes/search/autoSuggest` when no listing rows match. Active
`filterInfo` entries (such as `cuisine_id`) are carried forward into
`POST /webroutes/search/home` and preserved across paginated reads whenever a
response omits `filterInfo`. Pagination state keys include `keyword`, `sort`,
`min_rating`, `max_price`, and `open_now`.

Detail payloads expose shared contract fields (`telephone`, `opening_hours`,
`accepted_payments`, `geo`, `hero_photo_urls`, `offers`, `highlights`, and
`reviews_recent` entries with `excerpt`/`rating`/`date`). Listing rows set
only `photo_url` so deferred detail reads merge the full `hero_photo_urls`
gallery. `menus(row, locale, info=None)` matches the recommendation reader's
three-argument contract and returns `menu`, `menu_sections`, and
`menu_board_urls`.

## Badge and markets

- `src/tabetai/presentation/muse/platforms/zomato.webp` is a 96×96 square
  lossless WebP monogram (`Z` on `#E23744`).
- Declared market: `AE`.
- Default market route: `AE` (`discover`: `zomato`, `eatapp`, `google_maps`,
  `tripadvisor`; `name`: `zomato`, `eatapp`, `google_maps`; `seats`: `zomato`,
  `eatapp`).

## Verification

- Sanitized fixtures captured from `Jones The Grocer` (Al Barsha, Dubai) live
  in `tests/fixtures/zomato/`.
- Offline unit tests in `tests/test_zomato.py` (15 tests) cover URL/slug
  parsing (including embedded-credential rejection), locale mapping, city
  resolution, search parsing (including top-level `location` for Abu Dhabi /
  Sharjah), `autoSuggest` parsing, filtering/sorting, applied cuisine filter
  preservation across sort and page 2 pagination, detail/menu/photos/reviews
  parsing (`telephone`, `opening_hours`, `accepted_payments`, `excerpt`),
  three-argument `menus(row, locale, info)`, zero-extra-call gallery reuse,
  booking page and slot normalization with meal filtering, challenge/429
  handling (with `web.limited` patched), and default `web.urlopen` wiring.
- Probe entry registered in `tools/check_platform_apis.py`.
