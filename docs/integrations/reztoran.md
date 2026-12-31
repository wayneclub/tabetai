# Reztoran integration

Read-only, pure-HTTP integration for [Reztoran](https://www.reztoran.com/)
(`src/tabetai/providers/clients/reztoran.py`,
`src/tabetai/providers/adapters/reztoran.py`). Select it with
`--provider reztoran` or any supported `www.reztoran.com/restoranlar/<slug>`
or `widget.reztoran.com/rezervasyonal/...` URL.

It supports `search`, `detail`, `card`, `gallery`, `recommend`, `vacancy`, and
`booking-check` (`booking_module="reztoran"`). It never submits, modifies, or
cancels reservations.

## Transport, connection reuse, and caching

All requests leave through `tabetai.providers.transport.web.page`,
respecting `host_turn` pacing (`Rule(0.3, alone=True)` for both
`www.reztoran.com` and `widget.reztoran.com`) and per-provider cooldowns.
No login session or stored cookies are used.

- Directory: `GET https://www.reztoran.com/restoranlar` (cached `LIST_S`, `one_reader`)
- Detail page: `GET https://www.reztoran.com/restoranlar/<slug>` (cached `PAGE_S`, `one_reader`)
- Booking widget: `GET https://widget.reztoran.com/rezervasyonal/<token>?lang=<code>` (cached `PAGE_S`, `one_reader`)
- Ordering menu: `GET https://widget.reztoran.com/siparisal/<token>?lang=<code>` (cached `PAGE_S`, `one_reader`; when a multi-branch brand returns a localized branch-selector page, `menu()` retries once with `restoran=<slug>&branch=1`)
- Live availability: `GET https://widget.reztoran.com/v2/api/<enc>/availability?tarih=YYYY-MM-DD&kisi=N` (**never cached**)
- Image hosts: `www.reztoran.com` (`/media/.../*.webp` shop gallery) and
  `imagedelivery.net` (menu item images).

## Multi-language

`widget.reztoran.com` (`rezervasyonal` and `siparisal`) supports five native
locales via `?lang=`: `tr`, `en`, `de`, `nl`, and `es`. Other Tabetai locales
(`tw`, `cn`, `ja`, `ko`, `fr`, `it`) fall back to `en`. The directory site
`www.reztoran.com` serves Turkish HTML.

## Search, filtering, sorting, and data

Server-side query parameters on `/restoranlar`:
- `q` (keyword), `ulke` (`tuerkiye`, `hollanda`, `ispanya`), `sehir`
  (`istanbul`, `ankara`, `bursa`, `mersin`, `mugla`, `nevsehir`, `izmir`,
  `kocaeli`, `amsterdam`, `barcelona`), `semt` (district), `mutfak` (cuisine),
  `fiyat` (`1`..`4`), `kart` (`reztoran-card`), `hizmet` (`rezervasyon`,
  `siparis`, `etkinlik`), and `sirala` (`fiyat-artan`, `fiyat-azalan`,
  `yorum-cok`, `yorum-az`).

Client-side refinement supports `rating`, `reviews`, `reviews_asc`,
`price_asc`, `price_desc`, `min_rating`, numeric price-tier bounds, and `limit`.

Detail pages extract:
- Google rating and review count shown by Reztoran (`rating_origin="google_maps"`),
- awards (`Michelin Bib Gourmand`, `Gault&Millau`),
- full-resolution gallery URLs from `var urller = [...]` (reused by `gallery()`
  with zero extra HTTP calls),
- description, FAQs, address, opening hours, website, coordinates, Google Maps
  CID URL, booking widget URL, and ordering menu URL (when available).

Availability JSON returns `areas[]` with `salon_id`, `name`, `available_count`,
`waitlist_active`, `oturum_suresi`, `slots[]` (`time`, `end_time`, `status`),
and `ayarlarMeta` (`min_kisi`, `max_kisi`, `max_gun`). Meal filtering narrows
slots to breakfast, brunch, lunch, or dinner windows. `ReztoranCatalog` sets
`search_shows_times = False` so `vacancy` skips directory search and calls
`availability_slots()` directly.

A day without free times gives its reason: the party limits and the days on sale in `ayarlarMeta`, or full when every
listed time is taken. A restaurant without a booking widget takes no online booking.

`parse_detail()` reads only bare `<span>` elements inside `.detay-rozetler`
so badge spans (such as `Etkinlik`) do not displace district or cuisine fields.
`parse_menu_page()` splits on `<h[23] class="category(-title)?">` headings so
multi-category menus preserve each item's category.

## Badge and markets

- `src/tabetai/presentation/muse/platforms/reztoran.webp` is a 96×96 square
  lossless WebP monogram (`RZ` on `#1B2A4A`).
- Declared markets: `TR`, `NL`, `ES`.
- Default market route: `TR` (`discover`: `reztoran`, `google_maps`,
  `tripadvisor`; `name`: `reztoran`, `google_maps`; `seats`: `reztoran`).
  `NL` (Amsterdam) and `ES` (Barcelona) are declared for explicit lookup.

## Verification

- Sanitized fixtures captured from `Ali Ocakbaşı Karaköy` and
  `Ali Ocakbaşı Suadiye` live in `tests/fixtures/reztoran/`.
- Offline unit tests in `tests/test_reztoran.py` (15 tests) cover URL/slug
  parsing (including username rejection), locale mapping, directory parsing,
  filtering/sorting, detail/gallery/awards parsing, badge-span exclusion,
  zero-extra-call gallery reuse, multi-category menu parsing, branch-selector
  retry, widget metadata parsing, availability normalization, meal filtering,
  direct `vacancy` lookup, and default `web.page` wiring.
- Probe entry registered in `tools/check_platform_apis.py`.
- Live read-only checks (2026-12-30): 129 venues across 10 cities (`TR`, `NL`,
  `ES`), 18/19 menu-enabled venues loaded (1 closed for ordering, ~1,271 items,
  zero bad prices, zero uncategorized items), and live `recommend` / `vacancy`
  / `booking-check` / `detail` / `gallery` / `picker` verified.
