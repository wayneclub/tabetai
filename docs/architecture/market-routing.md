# Destination markets and public venue indexes

## What ships today

The country of the restaurant decides which platforms are asked. `choose` in `providers/markets.py` reads it from
`--market` or from the place name (`domain/destination.py`). With no area or market the default is Japan. Supply
an explicit market for an unrecognized locality. Conflicts and known ambiguous
places require clarification before provider calls. A user's language, location and login country say nothing about it.

| Destination | Discovery and named lookup | Seat comparison | After selection |
| --- | --- | --- | --- |
| JP | Tabelog by default, TableCheck, Ikyu, Hot Pepper and OpenTable as additional catalogs. Existing OMAKASE eligibility still applies. Mixed discovery adds Tripadvisor where verified. | Direct readers with booking checks, preserving alert-only results | Muse OpenTable connector as fallback |
| US | Google Maps and OpenTable. Discovery adds Yelp, Resy and Tripadvisor in verified areas | Every platform of the `seats` table below | Muse OpenTable connector. A Resy page that Google names is given as a link |
| TW | Google Maps, inline, iFoodie, OpenTable and Tripadvisor discovery in supported areas. Named lookup uses Maps | Every platform of the `seats` table below | `vacancy` asks the `seats` platforms. inline page with matching place ID |
| FR, ES, IT, GB, DE, NL, BE, CH, PT, AT, SE, PL | Maps for names. Discovery adds TheFork, Yelp, OpenTable, and Tripadvisor in supported cities | Every platform of the `seats` table below | The restaurant’s own page or phone. `vacancy` asks TheFork and OpenTable |
| CA | Maps for names. Discovery adds Resy (Toronto, Montreal, Vancouver), Yelp, OpenTable and Tripadvisor | Every platform of the `seats` table below | The restaurant’s own page or phone |
| AU | Maps for names. Discovery adds Yelp, OpenTable and Tripadvisor | Every platform of the `seats` table below | The restaurant’s own page or phone |
| CN | Maps for names. Discovery adds OpenTable and Tripadvisor in Beijing and Shanghai | None | The restaurant’s own page or phone |
| SG | Maps, Eatigo, Hungry Hub, Chope, Grab Dine Out | Every platform of the `seats` table below | `vacancy` asks the `seats` platforms. inline page with matching place ID |
| TH | Wongnai, Maps, Eatigo, Hungry Hub, Chope, Grab Dine Out | Every platform of the `seats` table below | `vacancy` asks the `seats` platforms |
| MY, VN | Maps, Grab Dine Out, Hungry Hub in Kuala Lumpur or Ho Chi Minh City, and Eatigo in Kuala Lumpur or Johor Bahru | Every platform of the `seats` table below | `vacancy` asks the `seats` platforms |
| ID | Maps, Chope and Grab Dine Out | Every platform of the `seats` table below | `vacancy` asks the `seats` platforms |
| PH | Maps, Grab Dine Out, and Eatigo in Manila, Cebu or Davao | Every platform of the `seats` table below | Platform page when provided |
| HK | OpenRice, Eatigo and Maps for names, plus Tripadvisor and OpenTable for discovery | Every platform of the `seats` table below | `vacancy` asks the `seats` platforms. inline page with matching place ID, else the restaurant’s own page or phone |
| KR | Naver Place, with Kakao Map and Tripadvisor beside it | Every platform of the `seats` table below | `vacancy` asks the `seats` platforms, whose seats are on the card, else the restaurant's own page or phone |
| TR | Reztoran and Maps for names. Discovery adds Tripadvisor and OpenTable | Every platform of the `seats` table below | `vacancy` asks the `seats` platforms |
| AE | Zomato, Eat App and Maps for names. Discovery adds Tripadvisor and OpenTable | Every platform of the `seats` table below | `vacancy` asks the `seats` platforms |
| Other supported markets | Google Maps plus OpenTable for discovery | Every platform of the `seats` table below | The restaurant's own page or phone |

Southeast Asian discovery also considers Tripadvisor and OpenTable where
supported. A link to a booking page does not confirm a time or a seat. For each
new provider, check the [pool registration and coverage steps](../../infra/pool/README.md#adding-a-provider)
and render the shortlisted cards with embedded photos.

The `seats` task lists the readers that `vacancy` may choose without `--provider`. With a name it looks the place up on
each of them, then asks the pages found until one has the time. A paused platform does not stop the next one. With a
link and an area it asks the platform that owns the link.

The `compare` task serves `booking-check --also all` and `waitlist --also all`. Abroad it is every `seats` platform plus
SevenRooms, which is asked only when a page of it is known. Google Maps (Naver Place in Korea) tells which restaurant it
is, with the status `identity_only`. A page of another platform joins only when it is proven to be the same place: the
same Google place ID, `same_listing`, or a name that continues the other one within 50 m without a different phone.
China has no platform with seats, so both commands refuse and nothing is saved.

Outside Japan both commands also read the restaurant's own site, because many places sell tables only there. The systems
are those of [`official-check`](../integrations/official-site-booking.md): Zenchef, CoverManager, ResDiary, DISH and
SevenRooms, among others. The system joins `providers` and `choices` under its own name with `own_site: true`. A
platform that the route asks is not read twice: when its search missed the place, the link on the site is used instead.
`official_site.state` tells how the site answered, and `only_platforms` means that it links to platforms of the route
only. The site is known when Google Maps names the restaurant, so a comparison that starts from another page may lack it.
A widget that names no restaurant counts only when the site has one of them. In Japan `official-check` stays a separate
step after the platforms. On 2026-12-31 the site gave a further system for 6 of 18 places in Europe, Asia, Australia and Canada.

| Country | `seats` |
| --- | --- |
| US, CA | Resy, OpenTable |
| The twelve TheFork countries | TheFork, OpenTable where supported |
| AU and other OpenTable markets | OpenTable |
| TW | inline, OpenTable |
| HK | OpenRice, inline, Eatigo, OpenTable |
| KR | Catchtable, Naver |
| SG | Chope, Hungry Hub, Eatigo, inline, OpenTable |
| TH | Hungry Hub, Chope, Eatigo, OpenTable |
| MY | Hungry Hub, Eatigo, Grab Dine Out, OpenTable |
| VN | Hungry Hub, Grab Dine Out, OpenTable |
| ID | Chope, OpenTable |
| PH | Eatigo, OpenTable |
| TR | Reztoran, OpenTable |
| AE | Zomato, Eat App, OpenTable |

No free times could be read from Yelp, so it stays a discovery source.

Grab Dine Out sells the tables that Chope keeps. A Grab page names its `chope_merchant_id`, and Chope answers for that
id in all five countries (20 of 20 places on 2026-12-31). In SG, TH and ID the comparison asks Chope itself, and a Grab
link still answers on its own. Chope writes the times in the clock of the city in the address: `singapore` for SG and MY,
`bangkok` for TH and VN, `jakarta` or `bali` for ID. The wrong city shifts every time by an hour.

One search by name (`?query=`) returns every branch of a chain with its address, exact position and
`chope_merchant_id`, so the comparison needs no list of the area and no restaurant page. A branch without a link opens by
its number. The restaurant page rounds the position to three decimals, up to 80 m off, and often has the phone of the
head office. In Vietnam the house number and street therefore prove a place together with the main part of its name. All 11 bookable places
checked in Ho Chi Minh City on 2026-12-31 matched. One stands on a corner and has another street on Google. The exact
position of the search by name proves it, and accents such as in "Café" do not count in names.

`tests/test_market_coverage.py` compares every country in `Profile.markets` with the routes. A country without a route
needs an entry in its `NOT_ROUTED` table with the reason. These gaps were measured on 2026-12-30:

| Platform | Left out | Finding |
| --- | --- | --- |
| Yelp | Asia | Rows exist, but half of a 20-place sample in Taipei, Singapore, Hong Kong, Kuala Lumpur and Manila had about 16 reviews or fewer |
| Resy | ES, IT, GB, HK | At most 47 reviews on a place in Barcelona, Rome and Madrid, 4 in Hong Kong. A London search returned Belgium |
| TableCheck | Outside JP | 7 places within 5 km of central Singapore, none in 14 other cities |
| OpenRice | Outside HK | Every `uiCity` value returned the same Hong Kong list |
| Chope | CN | Shanghai rows have no rating or address |
| Reztoran | NL, ES | One city each (Amsterdam, Barcelona), so only a named lookup uses it |
| inline | JP, and discovery in SG and HK | Its search matches the text of a name, so a Hong Kong search returned a Singapore branch |

See the [country and currency directory](../../src/tabetai/domain/market_directory.py).
Pass the city with `--market` when it lacks a local alias. Korea allows explicit
OpenTable searches only. See [international checks](../integrations/opentable.md).

OpenTable's list (`MultiSearchResults`) brings places that Google did not name. They are ranked by OpenTable's own rating
on its own scale, and a place on both lists stays one Google row. In Japan it joins the same way, but
only with places inside the asked district (1.2 km) or city (10 km), because its short lists reach other cities. A place
without a review there is left out.

Yelp's GraphQL listing brings places that Google and OpenTable did not name. They are ranked by Yelp's own rating
on its own scale, and a place already on the Google list stays one Google row. In the United States Yelp joins
default discovery and `recommend`. It also joins discovery in Canada, Australia and the twelve TheFork countries, where the
request names the country (`Valencia, Spain`). Elsewhere it answers only when it is named with `--provider yelp`.

In Taiwan the partner is inline. It uses Google's place ids, so the match is exact. It adds the booking link, price band,
photos and seats. It does the same in Singapore and Hong Kong. Its rating is Google's, so it is left out. A place that takes no bookings there gives facts and no link.

The first undated US recommendations reuse verified list matches and direct seller links.
Unlinked searches such as Yelp business names wait for selected, dated, gallery or subsequent
batch requests. Missing secondary ratings or badges do not imply absence from that platform.
List evidence alone never authorizes a seat probe. See the [pilot results](../operations/v21-validation.md#us-preview-latency-and-seven-market-feasibility-2026-12-28).

In the US and Taiwan, `partners` complete a card. In the US each finds its own page of one place that Google listed (`counterpart`), and the page
counts only when name and position, phone or street agree (`same_listing`). OpenTable adds its rating, price band, photos and
menu link. Yelp adds its link and rating after resolving the alias to its business id. Resy adds its rating, price sign and photos. Google Maps lists where a place takes bookings (`opentable_url`, `resy_url`),
which leads straight to the page. An OpenTable address with a name instead of a number is
searched by name. What guests on Google paid and photographed fills
only what no partner has. With a date, `seat_times` asks up to
15 booking pages as soon as the lists arrive, while the restaurant pages load. That is about twice the places read, and one from
further down that has a seat is read too when fewer places than cards have one. Lookups still open when the pages are
read get at most 2 more seconds, and `partner_days` completes the cards after the choice. Only independent discovery listings compete in ranking, and a card stands without them. Outside Japan any words can be the cuisine.

A platform named with `--provider` that does not serve the country is refused before any connection opens, with the step
that works. Yelp can be named in any country: it lists restaurants, ratings, reviews and photos. It joins discovery in the countries of the table above.
台東 alone is the city in Taiwan. The ward in Tokyo is written 台東区, and `_WARDS` in `geography/tabelog_areas.py` gives
each ward that only Tokyo has its wider area. 港区 and 中央区 exist in several cities, so the user is asked which one. A city may be written with 市 (大阪市).

Outside Japan OpenTable finds nothing for a city in Chinese or Japanese, so the adapter searches by the English name that
Google gives (`_area_word`).

A source is asked only for a city it lists. An unknown city gets no rows, never those of the country's main city, so districts
that people name without their city (Sukhumvit, Ubud, Senopati) are listed in `DISTRICTS` in `domain/market_places.py`.
Resy's cities are in `_CITIES` in its adapter: 23 in the US and three in Canada.

Tripadvisor can also be named in any country: it lists restaurants, ratings, reviews and photos, and it joins discovery in the cities of its `_GEOS` table.
iFoodie can be named in Taiwan: it lists restaurants, ratings, reviews and photos, and it joins discovery there.
Kakao Map's Daum listing brings places that Naver did not name. They are ranked by Kakao Map's own rating
on its own scale, and a place already on the Naver list stays one Naver row. In Korea Kakao Map joins
default discovery and `recommend`. Catchtable is the Korea partner: once a leading place's page is read it finds its own page
and can add the booking link, price band, photos, rating and seats. The match counts only when name and
position, phone or street agree.

Google Maps can still be named in Korea with `--provider google_maps`. Kakao Map and Catchtable can be named
with `--provider kakao` and `--provider catchtable`. Naver's rating is judged by its own scale, never by Tabelog's or Google's.
Kakao Map and Catchtable ratings are judged the same way, each on its own scale.
Wongnai is the default in Thailand. OpenRice is the default in Hong Kong. Tripadvisor joins discovery in both.
`Sukhumvit` and `Pattaya` count as Thailand. `Causeway Bay`, `中環` and `銅鑼灣` count as Hong Kong.
Google Maps can still be named there with `--provider google_maps`. Wongnai and OpenRice ratings are judged on their own scales.
`西門町`, `台中` and `新北` count as Taiwan. `高雄` and `仁川` alone mean Kaohsiung and
Incheon. With a Japanese place beside them, as in `京都 高雄` or `宝塚 仁川`, they stay in Japan.
OpenTable answers name and keyword searches, with rating and price on listing rows, and its seats answer on the Taiwanese host only, see [its page](../integrations/opentable.md#united-states).

Dates are checked at the restaurant's local time (`time_zone`). A country with several zones is known by city only, and an
unknown zone requires clarification before a dated lookup. Budgets are in yen, so they are refused outside Japan.
Google's rating is judged by its own scale (`rating_scale` in its profile), never by Tabelog's.

## Ownership

- `providers/markets.py` selects eligible direct and host sources per destination
  and task. The first direct discovery source supplies Japan's default.
  A host-only route never creates a local catalog. Only the direct lists are
  executed by the registry today. The JP after-pick action remains host driven.
- Profiles describe adapter capabilities. The registry intersects eligibility
  with implemented operations, refusal state and cooldowns. Preconnection
  uses the discovery policy. A user-supplied URL identifies an adapter, never
  grants permission to submit. `Profile.markets` holds the countries a platform
  serves, `None` for every one.
- The host owns connector availability and consent. A disconnected host source
  means unavailable coverage. A directory entry cannot prove live inventory.
- Keep identity, discovery, availability, and transactions separate. Feed
  normalized evidence to the existing venue matcher and domain ranking.
  Match provider listing IDs within market and provider. Preserve conflicting
  branches as candidates. Never transfer a booking across providers.

## Still open outside Japan

1. Thread an explicit destination through CLI, host handoff, warmup and follow-up
   commands. Resolve city and subdivision before interpreting local dates.
   Ambiguous cities require clarification. Persist the destination with the run.
2. Replace Japan-only validation with venue IANA time zones, handling ambiguous
   and nonexistent local times. Represent money in integer minor units with
   ISO currency and explicit tax, tip and service-charge assumptions. Distinguish
   per-person, per-table and deposit amounts. Never compare raw JPY and USD.
3. Add host discovery results as an input to the same ranking pipeline. Test
   connector absence, delisted venues, duplicate branches, conflicting evidence
   and unavailable inventory. Keep raw scores and counts with their source.
   Calibrate ranking per market using judged queries before blending scores.
4. Run a read-only pilot by city for names, cuisines and dated availability.
   Compare verified matches, top-five relevance, usable slots, request counts,
   first result and final delivery P50/P95 against the local baseline. Report
   sample size, failures and cold versus warm separately. Enable a task only
   after reviewing its results. Keep transactions disabled until separately
   authorized and verified. Roll back by disabling that market's route.
5. For later expansion add city overrides only where measured coverage differs.
   Keep admission per task. A strong name lookup need not imply good discovery.
   Avoid a global fallback to the JP default or to OpenTable.

## Read-only distribution

R1 passes market, subdivision, city, original area, IANA timezone and currency
through search, warmup and recommendation runs. Unresolved city or subdivision
can be null. Dated searches require a known zone. For repeated local times use
an explicit offset such as `--utc-offset=-08:00`. Skipped times are invalid.
A change of destination requires a new run. Yen filters do not convert currencies.

R2 changes the v1 Worker contract. Apply the additive schema emitted by
`infra/index/seed.py` before switching the Worker, then verify it before
upgrading clients. This script imports no historical venues or grants.
See the [rights register](../integrations/v21-market-evidence.md#r2-channel-and-rights-register).
Without reviewed grants expect live fallback. Each read checks D1, even for
conditional requests. Positive responses are no-store. Purge old edge entries
during transition and allow the previous one-hour TTL for older clients.
Run `node infra/index/check.mjs` for the offline withdrawal probe.

## One restaurant on several platforms abroad

`booking-check --also all --name` asks Google Maps (Naver in Korea) which place is meant, then finds it on every platform.

- **The name on the map.** When no row has the typed name, one row with the same words counts, or one with the same first
  and last word in Chinese and Japanese. Two such rows ask the user which branch. In Korea an English name is searched
  again in English. When only one of several branches has exactly the typed name, it is taken. A namesake more than 100 km from the city is refused.
- **A name the map does not know** is asked on every booking platform at once. Pages that are proven to be one place
  confirm each other, and `identity.agreed` names them. The map is asked again with the platform's own name and address:
  one phone at one spot and a shared word of the name are enough there. Two places of the name are listed for the user.
  `domain/name_match.py` judges a place that only one source has. Each word that only one of the two names has is a kind of
  restaurant, the city, a part of the address, or unexplained:

  | Verdict | Meaning | Confirmed when no source has another place of the name and |
  | --- | --- | --- |
  | `same` | Only kinds, the city, or the address the user typed differ | every platform and the map answered, or three sources did |
  | `branch` | The listing adds a part of its own address | three sources answered |
  | `close` | The listing adds a word that nothing explains, or one telling word that other places have too ("Espresso") | another source has the same place |
  | `other` | The user typed another city, or mostly words that do not fit | never: the page is dropped |

  While the seats are read, OpenStreetMap and the catalogs of the `witness` task are asked too. The same place there
  confirms it. OpenStreetMap is also asked when the map gives one place for a name with one telling word ("Saffron").
  Another place of exactly this name in the city gives `identity.confirmed: false` with both in `identity.places`.
  Anything else has `identity.confirmed: false`.
- **Proof.** Accents, apostrophes, `&` and the hotel after `@` or `at` do not count in a name. A related name also needs
  the phone, the street number or the spot. Within 15 m an equal name is enough, because a platform may print the phone
  of its call centre. Up to 2 km an equal name needs an equal phone: some lists give the middle of the district.
- **A restaurant and its bar** ("Caprice", "Caprice Bar") are two places unless their phone is the same.
- **Time.** With a seat found the others get 8 seconds from the start, otherwise 15. A platform that already has the
  restaurant gets 15 and 20. One that still gives no answer has `state: late` and, when known, the `url` of its page.
- `availability_reason` of each platform is kept in the comparison. Chope answers a full day, a day off, a day that is
  not on sale and a party that it does not take in the same way, so an empty day there is unknown.
