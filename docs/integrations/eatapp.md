# Eat App integration

Read-only, pure-HTTP integration for [Eat App](https://eatapp.co/dubai)
(`src/tabetai/providers/clients/eatapp.py`,
`src/tabetai/providers/adapters/eatapp.py`). Select it with `--provider eatapp`
or any supported `eatapp.co/<slug>` or `eatapp.co/reserve/<slug>` URL.

It supports `search`, `detail`, `card`, `gallery`, `recommend`, `vacancy`, and
`booking-check` (`booking_module="eatapp"`). It never submits, modifies, or
cancels reservations.

## Transport, connection reuse, and caching

All requests leave through `tabetai.providers.transport.web.page`,
respecting `host_turn` pacing (`Rule(0.3, alone=True)` for `eatapp.co`) and
per-provider cooldowns. No login session or stored cookies are used.

- Search: `GET https://eatapp.co[/ar]/<region>/search?only_restaurants=true&q[search_cont]=<kw>&restaurant_page=<n>`
  with `Accept: */*` (cached `LIST_S`, `one_reader`)
- Cuisine / neighborhood pages: `GET https://eatapp.co[/ar]/<region>/<slug>-restaurants`
  with `Accept: */*` (cached `LIST_S`, `one_reader`)
- Detail page: `GET https://eatapp.co[/ar]/<slug>` (cached `PAGE_S`, `one_reader`)
- Live availability: `GET https://eatapp.co/reserve/<slug>?covers=<n>&date=<YYYY-MM-DD>&locale=<loc>`
  (**never cached**)
- Image hosts: `eatapp.co`, `www.eatapp.co`, and `ucarecdn.com`.

## Multi-language

- Directory pages support `en` (default) and `ar` (`/ar/<region>/...`), and
  localize links/labels across the 12 supported locales via `Accept-Language`.
- `/reserve/<slug>` supports 12 native locales via `?locale=`:
  `en`, `ar`, `fr`, `es`, `de`, `ja`, `ko`, `zh`, `it`, `nl`, `tr`, and `vi`.

## Search, filtering, sorting, and data

Server-side routing handles keyword search, pagination (`restaurant_page`),
cuisine slugs (including compound slugs such as `contemporary-italian`,
matched longest-key-first), and Dubai neighborhood slugs (e.g. `difc`,
`downtown-dubai`, `dubai-marina`, `palm-jumeirah`, `jbr`, `jlt`).

Client-side refinement tracks which dimension the server already filtered
(`fetched_by`), so combined requests (e.g. `area="DIFC"` + `genre="Italian"`)
still filter the remaining dimension locally. It supports `keyword`, `cuisine`,
`area`, `min_price`, `max_price` (ordinal `1..4`), `min_rating`, `deals_only`,
`sort` (`rating`, `reviews`, `price_asc`, `price_desc`, `deals_first`, `name`),
and `limit`. Default JP rating floors (`default_rating=True`) are ignored for
unrated directory rows.

Detail pages extract `schema.org` JSON-LD (`Restaurant`, `FoodEstablishment`,
`AggregateRating`), coordinates (`data-latitude` / `data-longitude`), opening
hours (`hours` formatted as a multiline string for `week_hours`, plus raw
`hours_by_day`), phone, deduplicated address segments, `price_text` (`$`–`$$$$`),
deduplicated high-resolution gallery photos (`height=500` / `870x500`, excluding
small thumbnails and reused by `gallery()` with zero extra HTTP calls), menu
links from `<h2>Menu</h2>`, and dining experiences from `<h2>Experiences</h2>`.
When `enrich()` merges detail data onto a listing row, a dining-style label
(`Fine Dining`, `Casual Dining`, etc.) does not overwrite a more specific
listing cuisine.

Live availability parses `input[name="start_time"]` ISO timestamps with exact
offset, seating `preferences` (`select[name="preference_id"]`), calendar bounds
(`min_date` / `max_date`), meal filtering (`breakfast`, `brunch`, `lunch`,
`dinner`), and distinguishes `outside_range` from `full`. `search_shows_times`
is `False`, so `vacancy --market AE` queries live slots directly.

A start time whose input has `disabled` is shown on the page but cannot be chosen. It is not free. A page with only
such times is a full day. A day after the calendar's last one is `not_open_yet`, with `open_until`. The site's search
does not find a name across an apostrophe, so `Roberto's` is searched as `Roberto`.

## Badge and markets

- `src/tabetai/presentation/muse/platforms/eatapp.webp` is a 96×96 square
  lossless WebP derived from Eat App's favicon.
- Declared market: `AE` (`discover`: `eatapp`, `google_maps`, `tripadvisor`;
  `name`: `eatapp`, `google_maps`; `seats`: `eatapp`).

## Verification

- Sanitized fixtures captured from `eatapp.co/dubai` (`italian-restaurants`,
  `Asha's Restaurant` detail, and `/reserve/ashas-pyramids-at-wafi-umm-hurair`)
  live in `tests/fixtures/eatapp/`.
- Offline unit tests in `tests/test_eatapp.py` cover URL/slug parsing
  (including username rejection), locale mapping, directory & pagination
  parsing, filtering/sorting, detail/gallery/menu/experiences parsing,
  zero-extra-call gallery reuse, live availability & meal filtering,
  `outside_range` handling, default `web.page` wiring, registry/market
  routing, and challenge handling.
- Probe entry registered in `tools/check_platform_apis.py`.
