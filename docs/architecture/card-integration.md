# Connecting a platform to restaurant cards

Use [DESIGN.md](../../integrations/muse/DESIGN.md) for section order, sizes and
which cards show a field. Use the provider guides under `docs/integrations/` for source
specifics. The shared renderer under `src/tabetai/presentation/muse/` owns HTML.
An adapter supplies evidence even when its website orders the sections differently.

For a new platform, start with [adding a platform](../development/new-platform.md): the
order of work, the mistakes earlier platforms made and the live audit. This guide is the reference for each field.

## At a glance

Start here. Each rule below has one owner that every platform shares, so a new
adapter only fills fields. When a card looks different for one platform, fix the
field in its adapter or the shared owner, never the HTML for that platform.

### Who prepares each text

| Text on the card | Prepared by | Rule |
| --- | --- | --- |
| Shop name | Assistant (`venue_name`) | Translated name as the title, original sign below. Skip it when the reader can already read the sign. |
| Area, cuisine | Assistant (`venue_area`, `venue_cuisine`) | The area is the city or district without its country. `localization/kinds.py` names the known cuisines first, English ones included, and drops labels that name none, such as "Restaurant"; and an assistant that leaves one untranslated cannot undo that. Only unknown ones are sent. Add a new platform's own cuisine names there. |
| Courses, dishes, options, descriptions | Assistant (`course`, `menu_item`, `description`) | Keep amounts, portions, allergens and warnings. The original dish name stays below. |
| Review summary with strengths and weaknesses | Assistant (`SUMMARY_STYLE`) | Only what the supplied reviews say. No weakness is invented. |
| Review titles | Assistant (`review_title`) | A clipped title stays clipped. |
| Address | Platform or matched Maps place | The local line is the main line, and copy and map use it. The assistant may add a second line for reading (`venue_address`), kept only when every number matches. |
| Must-order dishes | `card_dishes()` in `storage/dish_mentions.py`, on the original reviews of every platform | A dish needs a review that names it. A name that is also an everyday word belongs in `_LOOSE`. Catalogue names are already translated. The assistant translates the shop's own menu lines (`menu_item`). |
| Spend per guest | `_guest_spend()` | This platform, then Google's guests, then a matched platform with its badge. No platform states an amount: no cell. |
| Pills, hours, seats, dates, walk, prices, buttons | Templates in `strings.json` | Never sent to the assistant. |
| Phone, booking number, URL, rating, count | Nobody | Shown as received. |

### One rule for every country

| Topic | Owner | Rule |
| --- | --- | --- |
| Money | `money_label` in `presentation/muse/common.py` | Every card uses the sign of the destination, such as `NT$`, `HK$`, `S$`, `฿`, `₩` or `¥`. No conversion. A menu item whose source explicitly leaves currency unknown retains the amount as displayed. `$$` is a price level, not an amount. |
| Currency of a country | `MARKET_DIRECTORY` in `domain/market_directory.py` | Add the country there, not in an adapter. |
| Time zone | `time_zone` in `domain/destination.py` | Dates, "today" and opening hours follow the restaurant's clock, never the device's. A country with several zones needs the city. |
| Address | `venue_address` in `domain/values.py` | The one place that picks the line shown. The recommendation card, summary, itinerary and booking card all follow it. |
| Name | `venue_title` in `presentation/muse/common.py` | Pass `name` and `venue_alias`. Do not join them in the adapter. |
| Ratings | `ratings()` in `presentation/muse/ratings.py` | Each platform keeps its own scale and count. No averages. |
| Photos | `restaurant_photos` in `domain/values.py` | The restaurant's own photos only. Declare guest folders in `guest_photos`. |

### Which cards show the address

| Card | Address |
| --- | --- |
| Recommendation | Local line, copy button, map link, optional reading line |
| Booking success | The same, because this is the card shown to a driver |
| Itinerary | Opens under the address label, selectable |
| Comparison, favorites, booking platforms, seat picker | None. They are narrow and serve a choice, not a trip. |

### Platforms

`Price` is `price_model` in `platforms.json`; `text` means that the shared parser reads
the amount as written. `tests/test_card_integration_doc.py` fails when a platform is
missing here or its price or countries differ from the code.

| Platform | Countries | Price | Address it returns |
| --- | --- | --- | --- |
| tabelog | JP | text | Japanese |
| tablecheck | JP | text | Japanese |
| ikyu | JP | text | Japanese, from the detail page |
| hotpepper | JP | text | Japanese, from the detail page |
| omakase | JP | budget_bounds | As listed |
| opentable | directory | budget_band | As listed |
| resy | US, CA | ordinal_id | English |
| yelp | any | ordinal | As listed |
| google_maps | any | guest_text | Local language, read again when the search answered in another |
| tripadvisor | any | ordinal | Street in Latin letters with a translated city. The matched Maps place replaces it |
| ifoodie | TW | text | Chinese |
| inline | TW, SG, HK, JP | price_bounds | As the shop wrote it |
| naver | KR | none | Korean road address. The translated one goes to `address_display` |
| kakao | KR | none | Korean |
| catchtable | KR | meal_bounds | Korean when `shopAddressKo` is present |
| wongnai | TH | text | As listed |
| openrice | HK | local_dollar | Chinese |
| eatigo | SG, HK, TH, MY, PH | ordinal | In the language of the site |
| hungry_hub | TH, SG, MY, VN | package | As listed |
| chope | SG, TH, ID, CN | ordinal | As listed |
| grab_dineout | SG, MY, TH, ID, PH, VN | ordinal | As listed, from the detail page |
| sevenrooms | any | none | As listed |
| thefork | FR, ES, IT, GB, DE, NL, BE, CH, PT, AT, SE, PL | price_bounds | As listed |
| reztoran | TR, NL, ES | ordinal | Turkish / local address from the detail page |
| zomato | AE | text | English / local UAE address from the detail page |
| eatapp | AE | ordinal | English / Arabic address from JSON-LD |

## Connect the source

1. Declare hosts, image hosts, markets and supported commands in
   `providers/profiles.py`. Check routing in `providers/markets.py` and capability
   checks in `providers/registry.py`. Discovery alone does not imply seat access.
2. Parse source responses in `providers/adapters/<provider>.py`. Return a stable
   branch URL, provider key and source name. Keep listing and detail fixtures.
   Use the same branch for partner enrichment. Reject a different branch even
   when the translated names match.
3. Check platform metadata in `platforms.json`, including price model, rating
   label, market and photo exclusions. Supply a square lossless WebP under
   `presentation/muse/platforms/<provider>.webp` and verify the packaged
   `platform_logo_html` output. Use the registered key even for translated labels.
4. Exercise the ordinary recommendation flow through preparation, host handoff,
   rendering and image embedding. A provider-specific preview misses these steps.

## Required contract from the adapter to the screen

Follow one branch through the whole pipeline. A successful detail API call
does not prove that a selected card contains its fields. Preserve field names
and types across listing, shortlist, completed detail, partner enrichment,
host translation, final rendering, embedding and rebuilding. Keep this
contract in sync with `tests/test_provider_cards.py` and `tests/test_media.py`.

| Destination on the card | Producer, precedence and missing data | Required negative check |
| --- | --- | --- |
| Main title | `row.name` is required. Use the guest translation when present. Keep the branch. Render a distinct branch on its own line via venue_branch. Supply a verified branch_name. A dash alone is insufficient. Splitting a suffix without branch_name requires a branch ID, matching Google place IDs and a matching map label. Preserve internal hyphens. | No area, rating, price or promotional sentence in the name. |
| Original sign | `info.venue_alias` or the untranslated name when different. Render directly under the translated heading, above any separate branch. Never reserve a subtitle gap. | Omit identical repeats. Never put cuisine on this line. |
| Area and cuisine | `venue_labels` splits the first slash in `area_genre`. Keep further slashes in cuisine. Fall back to station and listing cuisine, detail cuisine, then a category. The cuisine the guest asked for comes first (`asked_first`). Keep one primary category in the header. Hide an exact title suffix if location is present. Keep regional alternatives intact. Match walk minutes to the named station before estimating from its listed meters. | A search city alone does not prove the branch address. A trailing slash must not hide detail categories. |
| Price | Use a full-width location line followed by a wrapping row with one cuisine on the left and the price aligned right. Wrap the price as a unit when space is tight. Localize the missing price. Render an amount with the destination currency, a menu range with the menu label or a symbolic tier with the price level label. Keep the amount and label together where possible. | No invented midpoint, exchange rate or per-person claim. No bare dollar signs masquerading as a cash price. |
| Figures | Show rating, reviews, heat and spend per guest in that order. Leave out the spend cell when no platform states an amount. Use the leading rating and its raw review count for heat. Preserve zero and use an em dash for missing values. Supply average_price_text with currency only for a reported mean. Without one the card shows the stated amount or range per guest as it is, never a midpoint, a price level ($$), a package or a menu price. Put a 16 px source badge and rating in one centered row with a 5 px gap and 4 px below the label. Keep number, scale and count tied to the same provider. | At widths 320, 390 and 420 check icon width, text separation, label truncation and page overflow. Unrated rows must not acquire another source's rating. |
| Gallery | Populate `hero_photo_urls` from shop images in the adapter. `photo_url` is the cover fallback. A verified secondary page may supply `additional_photo_urls`. | A standalone `gallery()` or `photos` array does not establish that the card has slides. Do not promote an unfiltered review or menu board gallery. |
| Directions | Keep source street, unit, floor and postcode. `address_display` and guest translation are optional reading aids. | Inspect the map target and copy value. A translated address must never replace either. |

### Menu handoff and coverage

1. Decode provider fields inside the adapter before building flat rows. Keep
   original labels, item IDs, currency, numeric price, option prices and links
   separate. Check a real nested response, including empty wrapped fields.
2. Use the same menu_description key in visible_items and the renderer.
   Include the recommended course, eligible alternatives, lunch and regular
   dishes, descriptions, choices and options. A later course can become
   visible after date filtering. Deduplicate strings before host submission.
3. Request translations in text, selection and follow-up passes. Preserve
   quantities, surcharges, allergens and warnings. Keep the original dish
   under a changed label. An omitted translation retains the source and is
   not proof of translation. Never infer a menu from review mentions.
4. Open the rendered menu and compare every visible source row with its
   guest-language label and price. Count source-only, already localized,
   translated and unavailable separately. A link, image or empty response
   alone is not translated menu coverage. Verify the source link too.

### Cross-platform acceptance

For each market check route membership, profile joins, lookup priority,
search locale, listing results, identity details and the final source link.
A provider can support direct searches while being absent from mixed results.
Test the reverse direction as well. Use the original branch, alternate
script and local spelling. Check nearby branches and conflicting units as
negative controls. Record unsupported, no hit, ambiguous and verified
separately. A missing search result does not establish absence. Do not cap
a card at two sources or treat Google Maps as guaranteed.

### Host work and deterministic work

- The CLI owns identity, source attribution, date and zone, currency,
  reservations, score, price type, photo selection and exact address actions.
  The assistant must not infer a missing source or promote an unverified branch.
- `visible_items` sends `venue_name`, `venue_area`, `venue_cuisine` and
  `venue_address` independently. Translate each returned ID in context,
  using local spellings for the sign and a conservative address reading.
  Preserve the order of unit numbers. Do not replace the branch with a chain.
  Untranslated fields retain source text. Only a different validated reading
  creates a second address line.
- For `description`, `course`, `menu_item` and `review_title`, keep portions,
  exclusions, ellipses and conditions. Use only supplied reviews and stated
  facts for summaries. Include a drawback only if supported. Separate a dish
  mentioned by a reviewer from an independently rated dish. No evidence means
  no invented dish, praise or criticism.
- Exercise both a real host response and an omitted-translation response.
  Check the selected IDs, cached lookup and final visible strings, including
  cards rebuilt after the batch. Distinguish a browser replay from a host run.

### Adapter checklist by family

| Providers | Inspect before enabling a new route |
| --- | --- |
| Tabelog, Ikyu, Hot Pepper, TableCheck, OMAKASE | Test shortlist callbacks and final gallery order. Prefer TableCheck large images before thumbnails. Verify that a limited event is actually a branch result before counting it. |
| Google Maps, Tripadvisor, OpenTable, Yelp, Resy | Keep place identity separate from map search links. Check list and detail coverage, booking links and independent counts. Select the largest declared OpenTable thumbnail. Check full-width Yelp and Tripadvisor derivatives. |
| Naver, Kakao, Catchtable | Retain the Korean sign and road address. Filter visitor uploads. Use the NAVER app badge. Restrict larger downloads to the manager image path, with two eligible originals and a 4 MiB per-file cap. Check PNG end markers before removing Samsung camera trailers. |
| iFoodie, inline, OpenRice | Keep branch evidence and original writing. Exclude visitor photos from shop galleries. Deduplicate size variants. Do not replace a missing photo with a blog image. |
| Eatigo, Grab Dine Out, Hungry Hub, Chope, Wongnai | Exercise partial detail and package reads, cover-only fallback, quota errors, photo provenance and a missing menu. Confirm that usable images reach the selected card. Never call opening hours an available seat. |

### Acceptance evidence for a new platform

1. Add sanitized list, detail, alternate branch and missing-field fixtures.
   Cover the adapter output itself and the actual recommendation boundary.
2. Run the shared registry tests and the provider tests. Confirm price tier,
   area, cuisine, original name, address, source badges, missing fields,
   gallery ownership and cache reuse. Rebuild a comparison from the same data.
3. Run real read-only searches for at least two branches and one ambiguous
   result. Report URLs, branch evidence, unmatched states, failed reads,
   surviving slides, rendered sizes, local currency and local visit date.
4. Run `python3 tools/check_card_output.py --min-slides 2 /tmp/tabetai-paris/recommend-card-1.html`
   for a multi-photo branch. Use 1 for a known cover-only result and 0 for
   a known photo-free result. This checks actual bytes, display blocks,
   lossless encoding and carousel markup. Browser interaction remains a
   separate test. Verify the packaged platform asset and both themes.
   Keep live captures out of version control. Record unresolved checks
   explicitly. Passing a fixture is insufficient evidence of live support.

## Field ownership

| Section | Adapter and shared code | Muse or another assistant |
| --- | --- | --- |
| Hero | Supply `hero_photo_urls` in order and a listing `photo_url`. `restaurant_photos` filters and deduplicates. `card_photos` feeds prefetch and display. | Run the installed recommendation command. Never invent image URLs. |
| Title and access | Keep `name`, branch, `venue_alias`, station, distance and source `address` separate. `venue_title` handles fallback. `address_html` shares map and copy text. | Translate pending `venue_name` values with the branch intact. Preserve the spelling of the sign. Translate requested `venue_address` as an optional second line. Preserve numbers, postcodes, floors and units in order. Leave phone numbers, IDs and URLs untouched. |
| Prices | Keep source text and currency. Use `money_label` for amounts and ranges, `foreign_price` to retain unparsed text. A currency in the source wins. Resolve ambiguous dollars from the destination. Keep price levels, estimates, per-person amounts and package totals distinct. | Never convert currencies or infer a price from a rating. |
| Ratings | Pass source rating, scale, count and link separately. Use `ratings.py` for attribution and ordering. Keep missing ratings unknown. | Do not average unlike scales or invent counts. |
| Reviews | Feed `reviews_recent` with title, excerpt and rating. Keep Google evidence separate. `_review_section` deduplicates up to three source snippets. | Use the supplied samples and the task's `SUMMARY_STYLE`. Keep clipped text clipped. Do not treat a sample as the entire review population. |
| Pros and cons | `_review_pills` and `WARN_PILLS` classify tags with preferences and course facts. | Mention only supported tradeoffs. No mandatory criticism when evidence is absent. |
| Dishes | `card_dishes()` looks for the shop's own menu lines and the food catalogue's names in `reviews_recent` and in Google's reviews, so a new adapter only passes `menu` and original `reviews_recent` with ratings. Praise wording (`extract_dishes()`) also runs where `mine_reviews` is true. For a language the catalogue lacks, add spellings and a test. | Name dishes supported by the sample. Leave out one that only disappointed guests name, cuisines, sets and plain rice. A visit rating is not a vote for a dish. Do not turn menu presence into popularity. |
| Menu and introduction | Supply descriptions, courses, lunch and regular menu items, prices and photos separately. | Translate requested descriptions, courses and menu items. Keep amounts, restrictions and portions intact. |
| Hours and seats | Resolve destination with `domain/destination.py`, local date with `local_day.py`, visit status with `food_hours.py`. Keep hours, checked slots and booking links separate. | Clarify ambiguous locations or repeated local times. Never infer seats from opening hours. |
| Terms and receipt | Use verified booking fields for fees, deadlines, policies and contact. Keep missing facts unknown. | Follow the [booking handoff](../../integrations/muse/references/booking.md) for guest-facing terms. Preserve confirmation data. |

## Handoff and acceptance

- `application/host/card_assist.py` owns `visible_items`, task prompts and reply
  mapping. `localization/translate.py` filters cached and readable text. Refer to
  IDs from the current batch only. Omitted translations keep the source. Fixed
  interface words belong in `strings.json` for all five languages.
- Check both the listing-only and full-detail path. Test a missing field, an
  unselected candidate, an alternate branch, a clipped review and a locale
  different from the destination. Include local midnight and daylight-saving
  gaps and folds where applicable. A dated search with an unresolved zone
  must not silently use the device clock.
- Check the final HTML after `application/host/media.py`. Compare source URLs,
  surviving slides, failed downloads and byte limits. A course may use one
  image slot. A single surviving slide cannot rotate. Test reduced motion and
  touch separately from normal playback. Record browser and Muse results separately.
- Run `PYTHONPATH=src python3 -m unittest tests.test_media tests.test_card_photos tests.test_card_money_title tests.test_destination_context tests.test_regional tests.test_render_snapshots`
  before the full suite. Inspect changed HTML before refreshing snapshots.
  Stage the bundle and check the installed assets before release.

## One branch across platforms

Normal mixed recommendations aim to corroborate each branch with Maps and
at least one independent platform. Keep the user's explicit single-provider
selection and the `TABETAI_GOOGLE=0` opt-out. Discovery routes differ by
market. For instance, Japan can use Maps enrichment without making Maps
a primary discovery catalog.

1. Keep the originating provider, URL and branch evidence.
   `application/integration/combined.py` owns `identity`, `distinct`,
   `OtherSources.matches` and `completed`. Use proven links and matching
   evidence before adding partner pages to `also_on`. Keep booking terms,
   plan price and available times attached to the seller and requested visit.
2. `application/recommendation/preparation.py` starts Google enrichment for
   each emitted venue when enabled. `GoogleFacts` reuses a known Maps entity.
   Otherwise `domain/google_place.py` tries local name near the coordinates,
   phone, then name and address. A single proven match can supplement the card.
   Shared buildings, similar translations and chain names alone are insufficient.
3. Keep `unsure`, missing, failed and late matches out of the merge. Show the
   confirmed sources even when only one remains. A generated map search URL
   is a navigation aid and supplies no evidence. A Maps-only venue needs
   an independently proven partner to become a two-source result.
4. Keep the origin of a rating in `rating_source`. Deduplicate by provider key,
   including a Maps discovery result returned again by enrichment. Count only
   actual ratings in the expandable rating list. A seller without a score can
   still provide a booking link. Do not add review counts across platforms.
5. `venue_address` prefers detail, listing, then the verified Maps address.
   `local_line` in `domain/street_address.py` prefers the matched Maps line when
   it is in Korean, Thai, Chinese or Japanese script and the platform's is not.
   The door number must match, except in Korea, where one door has a lot number
   and a road number. A floor or unit that only the platform gives keeps its line.
   For a Latin street with a Chinese locality in a country that writes Latin
   letters, both numbered street lines must match. Preserve local spelling where available. Naver reads the Korean road address
   with the sign name and may supply a separate localized `address_display`.
   Only the local line feeds copy and map actions. A localized source alone
   cannot establish native spelling. Keep the available text without guessing.

## Checking local addresses

Use `domain/venue.py` for every market. Pass the local address, market,
native names, branch, geographic coordinates and phone through `identity`.
`domain/street_address.py` compares normalized street spellings, door numbers,
units and floors without translating the displayed text. An international
address match without coordinates also needs the full name or an exact alias.
Do not equate a postcode with a door. Japanese blocks retain the dedicated
chome and floor rules. When adding an address format, extend
`tests/test_international_addresses.py` with a matching pair and nearby
conflicts through deduplication, partner matching, source projection and Maps.

## Media and logo checks for every new provider

- Supply a real gallery fixture and a cover-only fixture. Check the same
  full-width URLs during prefetch and embedding. Keep server resizing specific
  to each image host. Naver's supported image hosts use `w560_sharpen`.
  Never apply another provider's resize parameters. Check the 900 KiB HTML
  limit in `application/host/media.py` before increasing photo sizes.
- Register the provider in both the profiles and platform metadata. The
  registry-driven tests in `test_provider_cards.py`, `test_media.py` and
  `test_google_places.py` exercise badge resolution, embedding and branch
  joins. They supply normalized fixtures. Add adapter tests proving the
  website actually provides those fields, including a nearby wrong branch.
- Use a square lossless WebP at least 96 pixels wide for badges up to 24 CSS pixels.
  Paint edge to edge without a CSS border. Check 16 and 24 pixels in both themes. Record its origin here.
  Runtime cards embed the local bytes and make no logo requests.

### Sources for the added and refreshed badges

The following icons use the publishers' App Store artwork at 96 pixels.
- [catchtable](https://apps.apple.com/kr/app/id1485193566) by WAD corp
- [eatigo](https://apps.apple.com/th/app/id879030389) by Zoek Inc
- [hungry_hub](https://apps.apple.com/th/app/id879303325) by Appservation Company Limited
- [ifoodie](https://apps.apple.com/tw/app/id757992884) by TsunamiWorks Co., Ltd.
- [kakao](https://apps.apple.com/kr/app/id304608425) by Kakao Corp.
- [naver](https://apps.apple.com/kr/app/id393499958) by NAVER Corp.
- [openrice](https://apps.apple.com/hk/app/id310663323) by OpenRice.com
- [opentable](https://apps.apple.com/us/app/id296581815) by OpenTable, Inc.
- [resy](https://apps.apple.com/us/app/id866163372) by Resy Network Inc
- [tripadvisor](https://apps.apple.com/us/app/id284876795) by Tripadvisor
- [wongnai](https://apps.apple.com/th/app/id403745899) by Wongnai Media Company Limited
- [yelp](https://apps.apple.com/us/app/id284910350) by Yelp, Inc.

[inline](https://inline.company/wp-content/uploads/2018/03/inline-x76@2x.png)
uses its published touch icon. [OMAKASE](https://omakase.in/en) uses the
[128 px site icon indexed for omakase.in](https://www.google.com/s2/favicons?domain=omakase.in&sz=128).

## Proving the handoff on real branches

1. Use a read-only sample per destination. For example, run
   `python3 tools/tabetai_cli.py recommend --market FR --area Paris --keyword crêpe --lang zh-TW --also all --limit 3 --embed-images --photos 5 --out-dir /tmp/tabetai-paris`.
   Record the requested market, actual providers, date, local clock, query and cache state.
   A configured provider and a returned branch are separate observations.
2. Check the selected URL against the sign, branch, map identifier, telephone,
   coordinates and address from both sources. Retain each original URL. Flag
   inconsistent units, entrances and relocations for review. Include a nearby
   namesake as a negative control. Never count a navigation link as a match.
3. A deferred listing must reach branch detail before the first Maps lookup.
   Never stop at two providers. Keep all proven list and partner matches and
   check each remaining enabled catalog independently. Include the primary
   catalog when a secondary row wins. Skip self, already matched, unavailable,
   refused and paused sources. Avoid a new query on quick or course reads.
   Enable a name search only for catalogs with a tested `listing` method
   and a positive `name_lookup_priority`. Lower values start first, with
   up to three simultaneous lookups per branch and five candidate URLs per
   search. Keep completed matches when a slower catalog misses the deadline.
   Search with the Korean sign in Korea. A station marketing prefix can
   supply an alternate name, never evidence of a branch by itself. The
   common identity check must still confirm it. Reject conflicting branches
   even within the same building. No source may vote twice. Keep the rating
   ledger and footer links independent because unrated pages can still help.
4. Compare pending and applied text. Reject a different sequence of numbers
   in the address, including a lot number substituted for a road address.
   Inspect the source line, copy value and map destination independently.
   A local replay of host translations does not verify Muse execution.
5. Save the final HTML outside the repository. At phone width check image
   decoding and horizontal overflow. After five seconds, the slide position
   and active dot should change together unless there is only one slide,
   reduced motion is on or the visitor has interacted. Repeat on the host.

## Photo size, encoding and latency

- Check native dimensions at the source, after adaptation and after embedding.
  Never infer image detail from CSS width. Prefer the supplied large variant.
  Use Tripadvisor's dynamic 800 by 500 image for cards and request 1600 by
  1000 on click. The CDN can return fewer pixels. Use the 300 square fallback
  only for compact uses or an unavailable derivative. Do not count resized
  copies of one photo as separate slides.
- `ImageStore` shares source reads and submits selected conversions to the
  worker pool before collecting them in display order. Cache source bytes
  separately from rendered variants. Version the variant key when changing
  pixel processing. Restrict speculative downloads to the requested count.
- `card_image.py` applies orientation, bounded Lanczos resizing and mild
  unsharp masking to small heroes. The display crop follows the center of
  the wide hero. Do not crop menus. WebP encoding is lossless for the final
  pixels. Resizing and sharpening change pixels and cannot recover detail
  absent from the original. Keep click-through links to the provider.
- Test cold and warm batches with `tests.test_media`. Inspect VP8L payloads,
  alpha, orientation, source and output bytes, whole card size, failed image
  counts and surviving slides. Measure source network traffic separately
  from encoded HTML. Lossless WebP can be larger than the supplied JPEG.

## Pre-ship checklist for avoiding repeat fixes

Before marking a new provider complete, verify each item below directly against live read-only responses and the CLI entry points:

- **Direct-lookup `vacancy` and `picker` wiring**: Expose `restaurant_id` and `booking_link` as methods on the catalog class (not only module-level functions). For link-only / widget platforms without `search()`, implement `availability_slots(venue, date, people, locale)` returning sorted unique `HH:MM` strings, then run `tabetai_cli.py vacancy --provider <name> --url ...` and `picker --url ...` end to end.
- **API parameter limits**: Probe accepted parameter values live (for example, SevenRooms `/availability/ng/widget/range` accepts `num_days` of `1` or `3` only and returns HTTP 400 for other values) and validate them in the client before sending requests.
- **All-day shifts and request-only slots**: When filtering by `meal`, keep all-day shifts (such as `DAY`) so venues without split lunch/dinner shifts do not return zero slots. Keep `request`-only / waitlist slots separate from bookable slots (`available=False`) and expose `request_only` / `request_slot_count` so they are not confused with closed dates.
- **Multi-venue text, locale, and address cleanup**: Test venues in more than one country. Collapse stray whitespace in venue names (`"Rules\t"` -> `"Rules"`), strip dangling commas and collapse empty/duplicate segments in addresses (`"London,"` / `"London,, England"` -> `"London"`), and use the upstream's exact locale code format (for example underscore `zh_HK` / `zh_CN` rather than hyphen `zh-TW` / `zh-CN`).
- **Menu / upgrade items**: Skip `deleted` records, respect `is_price_hidden`, map `category_id` names, sort by `(category.sort_order, item.sort_order)`, attach `currency`, and drop non-URL blob keys (such as `encoded_gs_file:...`) instead of emitting broken `photo_url` values.
- **Hero photos and image bytes**: Select a single highest-resolution entry per `*_photo_dict` instead of appending every size variant, exclude logo fields (`large_logo_url`) from `hero_photo_urls`, and verify that returned URLs decode as HTTP 200 images.
- **Verified map links**: Set `"verified_map_link": true` in `platforms.json` when the API provides a verified Google Maps `place_id` (such as `gmaps_link_by_place_id`).
- **Test isolation and live probes**: In offline tests that trigger `reject_html(..., record_refusal=True)`, patch `tabetai.providers.transport.web.limited` so the test never writes a real cooldown file to the user's cache. Only declare `search`/`recommend` when the platform provides a consumer directory with ratings, and add a probe in `tools/check_platform_apis.py`.

### Shared module reuse and request reduction

- **Single-egress transport and keep-alive reuse**: Send every request through `providers/transport/web.py`, `providers/transport/reading.py`, or `providers/transport/browser_http.py` (`get_session().fetch_text(...)` for imitated-browser HTTP) so TLS/HTTP/2 connections are reused across calls and `tests/test_one_way_out.py` stays green. When tests inject a fake `opener`, also add one test that patches `browser_http.get_session` to verify the default transport method name and arguments.
- **Batching and zero duplicate reads**: Combine independent read-only operations into one batched POST where supported (for example detail + menu + photos in one GraphQL batch, availability dates + intervals in one batch). Reuse `DiskCache("answers")` and `web.one_reader(...)` for read-only responses (`reading.PAGE_S`, `reading.LIST_S`), and retain fetched `hero_photo_urls` on the catalog instance so `gallery()` after `detail()` or `enrich()` makes zero extra requests.
- **Live-only availability and time zones**: Never cache seat, slot, or offer endpoints. Compute date windows (`n_days`) dynamically from the requested date instead of hardcoding a short window, distinguish dates outside interval coverage from closed dates, and format timestamps with `zoneinfo.ZoneInfo` (falling back to the regional URL TLD when `area`/`market` are omitted).
- **Host pacing and refusal handling**: Record per-host spacing in `providers/transport/host_turn.py` (`RULES`). Treat HTML or challenge JSON payloads received on API endpoints as rate limits via `reading.reject_html` / `web.limited(provider)` and `status_error(..., 429, ...)` rather than retrying or failing with a JSON parse error.
- **Reuse shared parsing and list helpers**: Use `providers/clients/listing.py` (`place_id`, `rating`, `count`, `point`) so URLs with embedded usernames are rejected uniformly, and reuse `providers/adapters/list_workflow.py` (`target_of`, `order`, `limit`, `ranked`, `genre_mark`) instead of re-implementing paging, sort aliases, or target lookup.

### Branch and photo regression checks

- Capture the original selected branch URL before repeating discovery. Search the same branch against every eligible secondary catalog, including a displaced primary. Record route exclusions, refusal or timeout, empty responses, detail evidence, rejected candidates, and final card links separately. Reordered search results are a separate sample. Recheck exact Maps place IDs after deferred detail and before assigning host review ranks. Preserve the higher-ranked card and the additional source link. Check that conflicting units remain separate.
- Verify area aliases against each catalog. A new listing area must not default a different catalog to another city. Keep discovery geography independent of calendar coverage.
- For different middle descriptors or joint-brand separators, require the same phone, the same numbered door, compatible units and a pin within 20 meters. Never promote a name alias by itself. Do not transfer menu or photography between possible matches.
- Check every slide, including covers and fallback URLs. Use explicit menu_board_urls when menu_photos also includes food. Compare original and resized keys, exclude logos, check source IDs and look at a contact sheet. A header size variant is not another photo. Keep the largest supported derivative.
- Reject non-venue media by provenance, normalized menu board keys, repeated panels and high-contrast graphic features. Never maintain individual asset hashes. Include a food negative control and invalidate stale derivatives when changing detection. Check both a direct URL and its image proxy. The inline repeated-panel check cannot identify arbitrary artwork. Inspect new uploads for artwork, menu boards, advertisements, portraits, and unrelated landmarks before accepting a provider.

## Menu source rows

Adapters keep the original dish name, category/section, displayed amount and explicit currency when known, descriptions, size/price variants, channel and source annotations. Unknown amounts and currencies stay unknown. A note about spice, an allergen or diet belongs to its source text, not an independently inferred guarantee. Sold-out or explicitly non-serving items may appear as source rows but are not positive current food evidence. Full retrieved rows use the shared contract in domain/values.py and appear in the recommendation summary and source-grouped collapsible card list; the short preview retains its display budget. Official-branch supplemental rows preserve the source page and do not replace a different marketplace's prices. Images, PDFs and link-only sources remain distinct; local image/PDF extraction emits review candidates, not automatically verified menu rows.
