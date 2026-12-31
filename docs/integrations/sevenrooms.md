# SevenRooms integration

Read-only, pure-HTTP integration for [SevenRooms](https://www.sevenrooms.com/)
public booking widgets (`src/tabetai/providers/clients/sevenrooms.py`,
`src/tabetai/providers/adapters/sevenrooms.py`).

## Scope and honest limitations

SevenRooms is a B2B hospitality reservation widget platform, **not** a
consumer marketplace. It exposes **no** city-wide restaurant search directory,
**no** ratings, and **no** user reviews. Because of that:

- Supported commands: `detail`, `card`, `gallery`, `vacancy`, and
  `booking-check` (via `booking_module="sevenrooms"`).
- Intentionally **not** declared: `search`, `recommend`, `joins=True`.
- It never submits, edits, or cancels reservations.

## Public HTTP endpoints used

All requests go through `tabetai.providers.transport.reading` (machine-wide
host turn pacing and 429 cooldowns):

- `GET /api-yoa/dining/widget_info?venue_url_key=<slug>` — venue name, address,
  coordinates, Google Maps `place_id`, phone, website, timezone, currency,
  supported `venue_languages`, header/logo photos, and default tax/service/gratuity.
- `GET /api-yoa/dining/venue_info?venue_url_key=<slug>` — venue policy text,
  `upgrades` inventory (mapped to `dishes`/`menu`), and header image dict.
- `GET /api-yoa/availability/dates?venue=<slug>&party_size=<n>&start_date=<date>` —
  valid bookable dates.
- `GET /api-yoa/availability/ng/widget/range?...` — live shifts, timeslots,
  pricing (`cost`, `charge_type`, `min_spend`, `service_charge`, `gratuity`,
  `tax_rate`), `require_credit_card`, cancellation policy, slot photos, and
  multi-language `selected_lang_code`.

## Badge

`src/tabetai/presentation/muse/platforms/sevenrooms.webp` is a 96×96 square
lossless WebP monogram (`7R` on `#111111`).

## Live verification

Probed read-only on 2026-12-30 across multiple US and UK venues:

- `bourbonsteaknashville`: `widget_info`, `venue_info`, `availability/dates` (100 dates), `availability/ng/widget/range` (34 dinner slots).
- `frenchette`, `lerock` (13 upgrades, `['en', 'es', 'fr', 'it']`), `berenjakmayfair` (18 upgrades), `dovetale` (12 upgrades, 4 distinct photos), `rules` (`['de', 'en', 'es', 'fr', 'nl', 'nb', 'pt', 'tr', 'ja', 'zh_CN', 'zh_HK']`, trailing tab in venue name normalized).

Audit fixes applied:
- Pick only one best size variant from `header_img_photo_dict` / `background_img_photo_dict` (`raw` -> `mega` -> `large` -> `medium` -> `small`) and exclude `large_logo_url` from hero galleries.
- Normalize whitespace in venue names (`"Rules\t"` -> `"Rules"`).
- Use SevenRooms' underscore locale codes (`zh_HK`, `zh_CN`, plus `nl`, `nb`, `tr`).
- Parse `upgrades` categories, sort order, `deleted` skips, `is_price_hidden`, and `currency`; ignore non-URL `encoded_gs_file:` blob keys for `photo_url`.
- Validate `num_days` is `1` or `3` on `/availability/ng/widget/range` (live API returns HTTP 400 `"invalid num_days"` for other values such as `2`, `4`, `5`, `7`, `14`).
- Keep `shift_category: "DAY"` (all-day dining) shifts when filtering by `meal`.
- Expose `request_only` and `request_slot_count` in `booking_check` so request-only dates (`rules`, `berenjakmayfair`) are distinguished from closed/empty dates.
- Enable `"verified_map_link": true` in `platforms.json` for `google_place_id` extracted from `gmaps_link_by_place_id`.
- Register probe in `tools/check_platform_apis.py`.
