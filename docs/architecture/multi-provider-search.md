# Multi-provider search plan

Status: partly built, as `recommend --also all`. The rest of this page is the plan it
came from. OpenTable facts come from the pages linked in its section, read on 2026-12-22.

## Built

| Part | Where | What it does |
| --- | --- | --- |
| Matching | `domain/venue.py` | Proven, conflicting or only possible. Japanese names and aliases, branch, position, address and phone |
| Selected restaurant | Optional `VenueCandidates` in `ports/catalog.py` | Seller-specific candidates verified by the shared identity rules |
| Search beside Tabelog | `application/integration/combined.py` | One list per provider, on its own thread |
| Who joins | `providers/profiles.py` (`joins`) | TableCheck, Ikyu, Hot Pepper and OMAKASE (`joins=True`) |
| List request | `listing()` in each provider | TableCheck: public search within 1.2 km of a station. Ikyu: `/api/v2/restaurants` within 1 km (3 km for a whole city), best reviewed first because its default order changes between requests, else a keyword search; its rows hold every plan with its price, so the plan query runs only when the dishes matter. Hot Pepper: its district and cuisine pages, or the district's online-booking list (`net1`) without a cuisine |
| Later pages | `listing_page()`, optional | Hot Pepper cuisine pages only. Read in the background, one at a time with a second between, up to page 10 |

- Every search waits for the other lists until 2.5 s after the start, however long the Tabelog list
  is. It goes on at once when all lists are in. While it waits, an ordinary run reads the pages of
  places that stay in the five even if each missing list brings five strong rivals
  (`start_certain`). A wrong guess costs one page and never a card. With a requested minimum rating or review count, only Tabelog places are ranked. If Tabelog fails, the others answer alone, with a limit of 5 s for their lists.
- A place whose list names no district and cuisine, such as an Ikyu suggestion, is never offered
  by itself. It only adds a booking page to a proven match. Search words are not used as its label.
- OMAKASE is asked only for counter cuisines, or when the budget is ¥10,000 or more, or the words say
  high-end (`omakase.suits`). Any other search gets `no_cuisine` and sends it nothing. Its list names only the
  prefecture, so for a district it adds proven booking pages and offers no place by itself.
- Without a login OMAKASE names no free day. Its Japanese shop page still tells whether any seat is on sale, the last
  day on sale and when more seats come (`omakase._public_seats`), and its row on the platform card prints that.
- `discovery.lists_at_choice` holds the state of each list when the cards were chosen. A list that
  came later is `late` there, even when `sources` says `ok` at the end.
- Each profile names the hosts of its list and pages in `connects`. `providers/transport/keepalive.py`
  opens those connections while the program loads and reuses them for later GET requests. A provider
  that is paused or refused us is not contacted.
- Hot Pepper list cards show an average budget for lunch and dinner. A price is taken only from the
  card that owns its label. Without one the price stays unknown.
- Dishes come with the shop page, except where a catalog sets `menus_apart`. Hot Pepper keeps them on
  a separate page, which is read only when the courses are not enough.
- A Hot Pepper course page is requested as soon as that shop's page has been read, when a finished
  card may still need it. The shop page itself still leaves the courses for later. A shop that is
  not being read does not get that request. A shop that loses the choice has its unfinished course
  read cancelled. The card still waits for the course.
- When a diet or a preference needs the dishes, Hot Pepper's dish page is requested together with the
  shop and course pages.
- Requests to one browser-paced site wait in one queue. Shop, course and dish pages go first, then
  reviews, then the next list page. The interval between requests does not change.
- The same rule covers a Tabelog course list and a menu page. The course list starts when the shop
  page shows that the courses on it are incomplete. The menu page starts when the shop page already
  shows that those courses cannot fill the card, or as soon as the completed course list shows that.
  A shop that is not being read does not get those requests. A shop that loses the choice has its
  unfinished course or menu read cancelled. The card still waits for the page.
- All places are ranked together, as in [Ranking](ranking.md#several-platforms). Those from elsewhere
  carry `unrated`, and the card shows that platform's own rating by name. The host checks their dishes.
- Links to the same restaurant are added only when proven, from data that has already arrived or
  one shop page. They wait at most 0.3 s.
- Places that were not chosen are named in `elsewhere`, up to three.
- The first page of a list is used at once. Later pages serve what comes after it: matches for
  `also_on`, `elsewhere` and ranks 6-10. If every place on the first page was shown before, as in
  a new search, the first later page with another place counts as the answer.
- Hot Pepper cuisines use its cuisine page, a kind within it, or its page of places serving a dish
  (`_GENRE_PAGES`). Such a place may be an izakaya, so the host still judges by dishes. Buffet and
  deep-fried skewers have no exact page.
- Ikyu's list API ignores free text. A cuisine is sent as its number in `genreFeatureIds`
  (`_GENRE_FEATURES`). The number means "serves this dish", so a row must also name the cuisine.
  Izakaya and regional places only fill a list up to five.
- A row from a platform's own cuisine list carries `genre_listed`: it may be filed under a broad
  label, such as yakitori under 和食, and still counts as that cuisine. A label naming another cuisine
  still excludes it.
- Hot Pepper confirms a time per course via `/CSP/imrCourseCalendar/ajaxCourseFullDateStock` (requires
  `SP`, `RDT`, `CN`, `RTM`, `RPN`; omitting `RTM` returns HTTP 500). Without a chosen course, a
  seat-only course is checked. If that one is full, other courses may still be sold, so the answer
  stays `date_only`. When the requested time is not instant-available, `/CSP/psi010/ajaxChangeCalendarDate`
  (`SP`, `RDT`, optional `CN`) supplies the selectable `reserveTimeList` JSON (business/course hours,
  not seat stock; `value: ""` marks disabled separators), and up to four nearby times within ±60 min
  are probed with `ajaxCourseFullDateStock`.
- `domain/booking_steps.py` adds `to_confirm` to every seat check that a platform cannot settle:
  choose a course, send a request, open the page, phone, or queue (`walk_in`). The comparison adds the
  phone number that any platform gave. Only when none did, Hot Pepper's `/tel/` page is read, once.
- A Tabelog place with an empty calendar may take no online bookings. Its page then decides:
  `walk_in_only`, `online_booking_closed` (by phone), or really full.
- `domain/cuisines.py` holds the words for each cuisine, and each adapter the platform's own code for
  it. Codes come from the platforms' public category lists. Never guess one. A drink names the kind of
  place that serves it (調酒 is a cocktail bar). Where a platform prints only 酒吧 or 咖啡店, that wider
  label counts too (`LABELLED_AS`). A bar or cafe with a Tabelog drink menu gets that page read as well.
- Hot Pepper fills a short result page with other places. Only the block of real results is read.
  Each row carries its position, so most matches need no shop page.
- TableCheck details come from its public shop page (`/<locale>/<slug>`), in one request: phone,
  address, tags, photos, and courses with their dishes and terms. About half of its shops use a
  new booking page that loads its times later. Those seats are `times_not_shown`, never "none".
- Tabelog lists show translated names only (博多站前通店), and Hot Pepper lists add slogans. A different name there proves nothing, so
  a comparison reads up to two such pages, which carry the original name, phone and position.
- Ikyu plans name no period. `booking-check` asks for the visit date, time and party, so Ikyu itself
  leaves out plans it does not sell then. A chosen plan it leaves out is `plan_not_sold`.
- Hot Pepper courses state their months, weekdays and hours only in words. `hotpepper_terms.py`
  reads an explicit 限定 and the party size, and ignores a weekday that only earns an extra.
- A plan that names only a season (冬季限定) or an occasion such as Christmas is offered in its usual
  months, with a month to spare, on any platform (`course_rules.py`). Stated dates come first.
- One name in kana and in kanji (かんべえ, 官兵衛) is one place only when the rest of the name, phone,
  door and pin agree, and never in a hotel, where restaurants share all of these.
- TableCheck searches 1.2 km around one point: a station, else the town centre or sight. A
  prefecture spelled out (静岡県) is too wide for that and is `no_area`; the name alone means the city.
- Hot Pepper districts are read from its own area pages (`_DISTRICTS`). A prefecture by name uses the
  prefecture's page. A place without a district is `no_area`: a neighbour or a wider area never
  answers for it. Known gaps: Fukuoka and Saitama as cities (several districts each), Azabu, Kibune,
  Kurama, Ine, Shirakawa-go and some mountain areas.
- A 401, 403 or 429 on a later page stops that provider and is reported. Places already found stay.
- Reading stops when the command ends, so a large district is not always read to its last page.
- Not built: the shared request budget, `venue_id`, stored matches and
  the labelled set of real pairs. A list that arrives after the choice adds no restaurant.

## Original proposal

The remaining sections preserve the original design and provider research.
Use the Built section above for current CLI behavior. Combined summaries now
include venue facts and separate offers. Extra course reads require explicit opt-in.

## Goal

One request searches Tabelog, TableCheck, Ikyu and Hot Pepper together. The user
gets one list with each restaurant once, and each fact shows where it came from.

- The first five cards arrive no later than they do with Tabelog alone.
- One provider failing, pausing or being slow never blocks the others.
- Muse still chooses once, up to ten. Five cards are delivered, five prepared.
- Two gains, useful separately: finding restaurants Tabelog did not surface, and
  finding seats or courses for a chosen restaurant on another provider.
- Unknown stays unknown: no rating is "no rating", an unread seat is "not checked".

## Data flow

```mermaid
flowchart TD
    Q[Request: area, cuisine, date, people, budget] --> A[Resolve area once]
    A --> T[Tabelog]
    A --> C[TableCheck]
    A --> I[Ikyu]
    A --> H[Hot Pepper]
    T --> R[Source records]
    C --> R
    I --> R
    H --> R
    R --> M[Match and merge into venues]
    M --> D[Filter, rank, one candidate list]
    D --> S[Muse chooses up to 10]
    S --> E[Read details of the chosen venues]
    E --> V[Match again with phone and position]
    V --> F[Deliver 5 cards]
    F --> N[Prepare 6-10]
    V --> B[Booking check on the provider the user picks]
```

1. **Resolve.** Turn the area into what each provider needs, once. A provider
   without a mapping for that area is skipped and reported.
2. **Search.** One search request per added provider, at the same time as the
   Tabelog lists. Each provider keeps its own pace, pause and stop rules.
3. **Cut-off.** The list goes to Muse when Tabelog is ready. Added providers do
   not extend that moment. See "When a late answer may be used".
4. **Merge.** Records become venues (see Matching).
5. **Choose.** Muse sees one list. Each row says which providers have it.
6. **Read.** Details are read only for chosen venues, at most one read per added
   provider and venue.
7. **Book.** Seats, price and cancellation terms are read again, live, from the
   one provider the user picks.

### Cut-off

| Situation | What happens |
| --- | --- |
| Tabelog list arrives | Go at once with whatever the others have returned |
| Tabelog list comes from the cache | Go at once, with the others' cached lists |
| Tabelog is paused or fails | Wait for the others until the overall limit, then say ratings are missing |
| Every provider has answered | Go at once |
| Overall limit reached (5 s, starting value) | Go with what exists and name the sources that did not finish |

Record for each provider how often its list arrived before the cut-off. A provider
that rarely makes it adds little to the choice, even when every timing target passes.

### When a late answer may be used

The candidate list freezes when it goes to Muse. A restaurant Muse has not seen is
never delivered.

| Answer arrives | It may |
| --- | --- |
| Before the list goes to Muse | Add restaurants, merge, add facts |
| After that | Only add facts and offers to restaurants Muse chose |
| When the user asks for more than ten | Join the list for a new choice |

If checks leave eight of the ten, eight are delivered.

### Request budget

One budget is shared by the whole recommendation and counts HTTP requests, not
method calls: one detail read can also fetch courses and menus. Redirects, retries,
seats and pages all count.

```text
RequestBudget
  total, per_provider      HTTP requests allowed
  deadline                 no new optional read starts after it
  retries                  allowed per provider; never after 401, 403 or 429
```

When it runs out, optional reads stop and what was read is kept. Tabelog keeps its
current behavior; the budget limits what the added providers may add. Set the
numbers from the stage 0 count.

- Skip the detail read when the search row already identifies the restaurant.
- Read seats only with a date and party size, and only for chosen restaurants.
- Read full courses and terms only on the provider the user picks.

## What each search returns today

| | Tabelog | TableCheck | Ikyu | Hot Pepper (web) |
| --- | --- | --- | --- | --- |
| Name | yes | yes, several languages | yes | yes |
| Rating, reviews | yes | no | yes, its own scale (`/api/v2/restaurants` & detail) | yes, in detail (`JSON-LD`) |
| Area, cuisine | yes | yes | yes (`/api/v2/restaurants` & detail) | yes |
| Budget | yes | yes | lunch & dinner (`/api/v2/restaurants` & detail) | in detail |
| Position in the search row | no | yes | no | no |
| Phone, position in detail | yes | partner API or session only | yes (phone also in `/api/v2/restaurants`) | yes |
| Seats | times | times | times | day only |

Consequences:

- Ikyu and Hot Pepper rows cannot be matched without a detail read. Before Muse chooses they carry a name and little else.
- TableCheck gives phone and address only through the partner API or a signed-in
  session. On the public route, match with the search row's position and name.

## Search filters supported per provider

`SearchQuery` (`src/tabetai/ports/catalog.py`) and `tabetai search` accept these parameters across providers:

| Filter / parameter | Tabelog | TableCheck | Hot Pepper | Ikyu |
| --- | --- | --- | --- | --- |
| Area & genre (`--area`, `--genre`) | Path + `genre_name` | `lat`/`lon`/`radius_km` + `cuisine` | `SA`/`MA`/`SMA` + Japanese word / `G001`..`G017` | Text `q` or `coordinate`/`radius` + genre filter |
| Keyword (`--keyword`) | `sw` | Hit text/tag filter | `FWT` | `q` / `keyword` + hit filter |
| Paging (`start_page`) | `PG` | `offset` | `bgn{page}/` (directory pages) | `from`/`to` (`/api/v2/restaurants`) |
| Vacancy (`--vacancy-date`, `--vacancy-time`, `--people`) | `svd`/`svt`/`svps` | `party_size` + slots | `RDT`/`RTM`/`RPN` + `ajaxCalendar` (day marks) + `ajaxChangeCalendarDate` (selectable times) + `ajaxCourseFullDateStock` (per course/seat-only time check) | `visitDate`/`visitorsCount` + GraphQL `GetTimes` |
| Budget (`--max-lunch-budget`, `--budget-min`, `--budget-max`, `--meal`) | Post-filter | Post-filter | `CBF`/`CBT`/`SLB` | `lowerBoundPrice`/`upperBoundPrice` |
| Seating & rules (`--private-room`, `--non-smoking`, `--counter`, `--kid-friendly`, `--ayce-food`, `--ayce-drink`, `--card-accepted`, `--scene`) | Post-enrichment scoring/notes | Post-enrichment tags | `SMK`, `FCS` (`U002`/`U003`/`U004`/`U033`/`U012`), `SIT` (`sit1`..`sit10`) | `seatTypes`, `smokingAllowed`, `childUses`, `freeFlow`, `buffet`, `cardPaymentAvailable`, `sceneFeatureIds` |
| Sort (`--sort`) | `SrtT=rt` / `low_price` | `sort=distance` / `low_price` | Default order | `sortOrder` (`REVIEW`/`LOW_PRICE`/`DISTANCE`/`RECOMMEND`) |

## Languages supported by each provider

| Provider | Native site / API languages | What arrives localized vs Japanese |
| --- | --- | --- |
| **Tabelog** | `ja`, `en`, `zh-TW` (`/tw/`), `zh-CN` (`/cn/`), `ko` (`/kr/`), `th` (`/th/`) | Area/genre/UI labels and restaurant names are localized (`--locale tw\|en\|kr\|cn\|th`); restaurant-authored prose, reviews, and some courses stay `ja` for Muse translation |
| **TableCheck** | `ja`, `en`, `zh-TW`, `zh-CN`, `ko` (`LOCALE_MAP`) | `name_translations`, `content_body_translations`, `fine_print_translations`, and menu item descriptions return in the requested locale when provided by the venue, reducing Muse translation |
| **Ikyu** | `ja` only | All search, detail, course, and plan text is `ja` and requires Muse translation for non-Japanese users |
| **Hot Pepper** | `ja` only | All search, detail, course, menu, and calendar text is `ja` and requires Muse translation for non-Japanese users |

## Problems to fix first

1. **Unknown areas search Tokyo.** Fixed. Both resolve names through
   `tabelog_areas.py`. An area a provider cannot search returns `no_area` and
   sends nothing. Positions are
   in `places.py`; a place without one uses its district and reports `wider_than_asked`.
2. **Hot Pepper areas are whole prefectures or cities.** Ueno and Ginza would be the same query.
   Fixed: the search uses Hot Pepper's district code, or the Japanese
   place name, and reports `area_searched`.
3. **Bare ids can collide.** Tabelog and Ikyu both use numeric ids, and the
   recommendation removes duplicates by `id`. Use `provider:id`.
4. **Venues without a rating never reach Muse.** The host-selection filter in
   `recommendation.py` requires a rating and reviews, and later code compares the
   rating as a number. See Eligibility.
5. **Cuisine words are passed through unchanged.** Fixed for Ikyu and Hot Pepper:
   `domain/cuisines.py` gives them the Japanese word. TableCheck gets its own code.

## Access

Searching four sites for every request multiplies traffic. Today:

| Provider | Today | Default search status |
| --- | --- | --- |
| Tabelog | Public pages, paced | Enabled |
| Hot Pepper | Public district/cuisine pages; keyword search and calendar use `/CSP/` | Explicit `--provider` / URL |
| TableCheck | Public search service | Explicit `--provider` / URL |
| Ikyu | Public `/api/v2/t/suggestions`, `/api/v2/restaurants`, detail, and `/api/v2/graphql` plans/times via the provider HTTP transport (`403` to plain `urllib`) | Explicit `--provider` / URL |

A source without a configured route is reported as `not_connected`. No shared key goes in Git or in the skill.

## OpenTable

OpenTable is different from the four providers: Muse holds the connection and Tabetai
reads its answers. The working design is [OpenTable integration](../integrations/opentable.md).
This section keeps the research behind it.

| Route | What was found | Use |
| --- | --- | --- |
| Built-in Muse connector | [Reported live since launch](https://builtwithmuse.com/blog/muse-opentable-connector) by unofficial sites. One [catalog](https://theopenapps.com/app/muse/opentable) lists restaurant lookup, availability, book, change and cancel. Meta's [Japan launch did not mention it](https://muse-life.jp/muse/howto/muse-restaurant-booking/), and no official list of its actions or countries was found | In use after a pick |
| Directory API | [Restaurant data and reservation links](https://www.opentable.com/restaurant-solutions/api-partners/faqs/), after [partner approval and an agreement](https://docs.opentable.com/). Credentials may not be shared | Not now: the skill cannot carry the credentials |

No page read says that a script on the Muse host can call a built-in connector, so
the plan assumes only Muse can:

1. Tabetai delivers the first five cards as usual. OpenTable never delays them.
2. When the user picks a restaurant, or asks for other ways to book, Muse looks it up
   through the connector by name and area, with date, time and party size.
3. Muse passes the answer to Tabetai as a source record: id, name, address, phone,
   position, times, link. Missing fields stay missing.
4. Tabetai applies the same matching rules. Only a confirmed match becomes an offer.
5. Booking uses the existing single final confirmation, then the connector. Any
   approval that Muse itself asks for stays on. Dietary needs are sent only as part
   of a booking the user confirmed.

A missing or unconnected connector is `not_connected`, never "no seats". An
OpenTable rating is shown under its own name and does not affect ranking.

The connector was checked on a real Muse account without booking; the integration page
has the results. Coverage is probably small: [one guide](https://real-japan-guide.com/?p=182)
describes mostly hotel restaurants and Western chains (seen only as a search
summary; the page did not open).

## Venue format

```text
Venue
  venue_id       local UUID, never changes when a source is added
  former_ids     ids of records later merged into this one
  sources        {provider: {id, url, checked_at}}
  facts          name, address, phone, position, cuisine, hours, budget, photos
                 each: value, provider, checked_at
  ratings        {provider: {score, reviews}}      never averaged or converted
  offers         [{provider, courses, seat_state, times, cancellation, booking_url, checked_at}]
  match          how the sources were joined, evidence, rule version, verified_at
  not_read       {provider: paused | refused | late | failed | not_connected | no_area}
```

`provider:id` identifies a source; `venue_id` identifies the restaurant. Finding it
first on Hot Pepper and later on Tabelog gives the same `venue_id`, so favorites and
seat watches keep working. If a match proves wrong, the sources are split again.

### Seat states

| State | Meaning |
| --- | --- |
| `exact_available` | A seat at the requested time for this party |
| `nearby_available` | Seats only at other times that day, listed |
| `day_available` | The day is open; times unknown |
| `unavailable` | The provider said no for these conditions |
| `not_checked` | Not asked yet, or the answer is older than 90 s |
| `unsupported` | This route cannot answer |
| `failed` | Asked, but no usable answer |

Only `exact_available` counts as a seat at the requested time in ranking. The states
are per provider and never merged: full on Tabelog and free on TableCheck are both shown.

When sources disagree, the card uses this order and keeps the other value:

| Fact | Order |
| --- | --- |
| Name, address, phone, hours | Tabelog, then the most recently checked |
| Rating | Tabelog in the ranking; others shown with their name |
| Course, price, seats, cancellation | Only the provider that sells it. Never mixed |
| Allergy and vegetarian wording | All of them, quoted with the source |

## Matching

Check conflicts first. Any one keeps the records apart, whatever else agrees:

- different branch names (本店, 新宿店, 2号店) or different floors;
- different city or ward in the address;
- clearly different names in the same script. Names in different scripts, such as
  kanji and English, are unknown, not a conflict.

Then look for evidence:

| Evidence | Result |
| --- | --- |
| Same phone, positions within 300 m, and similar names | Same venue |
| Positions within 50 m and names equal after normalising | Same venue |
| Missing coordinates, equal names, matching street and block, same phone, no floor conflict | Same venue |
| Same phone, but far apart, or names that cannot be compared | Keep apart, mark possible duplicate |
| Similar names only | Keep apart, mark possible duplicate |
| Different phones | Proves nothing: booking sites may publish forwarding numbers |

- Position alone is never enough: one building or hotel holds many restaurants.
- Hotels and department stores share one phone between restaurants, so a phone never
  decides alone.
- A group is valid only when no pair in it conflicts. If A matches B and B matches C
  but A conflicts with C, C stays apart.
- Before Muse chooses there is little evidence, so possible duplicates are marked
  for Muse. After details are read, a confirmed pair becomes one card and
  the next choice moves up.
- The result must not depend on which provider answered first. Compare all pairs,
  then build groups in a fixed order.
- The distances are starting values. Check them on a labelled set of real pairs.

A wrong merge can send a user to the wrong restaurant. A missed merge only shows
it twice. When unsure, keep apart.

## Eligibility

| Class | Condition | Treatment |
| --- | --- | --- |
| Rated | Tabelog rating meets the request | Ranked as today |
| Unrated | No Tabelog rating, but name, area, cuisine and a link | Offered to Muse with the label "no Tabelog rating" |
| Insufficient | Anything less | Not recommended |

A missing rating is not a low rating. If the user sets a minimum rating, unrated
venues are left out.

## Ranking

- The formula in [ranking.md](ranking.md) stays. Only a Tabelog rating feeds it.
- A venue without one has no score. It is placed after rated venues that match the
  request, says "no Tabelog rating", and Muse may still choose it.
- Being on several providers adds no points. A confirmed seat at the requested time
  counts the same from any provider.

## What is kept, and where

Everything stays on the user's host.

| Data | Kept |
| --- | --- |
| Search and detail pages | Existing per-provider cache times |
| Seats | Up to 90 s, and read again before booking |
| `venue_id` and its sources | Until a check shows the match is wrong |
| Match evidence | 30 days, then checked again |
| Pause after a limit | Until it ends, per provider |
| Dietary needs, bookings | Existing private files. Never sent to a provider by search |

## Code shape

- `domain/venue.py`: the venue format, `match` and `merge`. No network.
- `application/integration/combined.py`: a coordinator above the catalogs. It starts the existing
  Tabelog discovery unchanged and one search per added provider, then applies the
  cut-off, request budget, merge and routing of detail reads.
- Each provider keeps its own `Catalog`. A single combined `Catalog` was rejected:
  one recommendation calls `search` about three times, more when it widens, and
  each call would have gone to every provider.
- `providers/registry.py`: says which providers are connected and builds them with
  their limits. The CLI passes them in: `recommend --provider all`.
- One area table with a Tabelog path, a position and provider codes per area.

`--provider tabelog` stays the default. `--provider all` is opt-in until measurements
show better choices or more bookable seats.

## Stages

| Stage | Work | Done when |
| --- | --- | --- |
| 0. Baseline | Record today's results, timing and HTTP request count on fixtures, with injected delays | Later stages can be compared |
| 1. Correct areas | Skip a provider with no area mapping; provider cuisine terms; `provider:id` keys | Ueno never searches Ginza; single-provider results otherwise unchanged |
| 2. Venue and matching | Format, `venue_id`, conflicts, evidence and merge on fixtures | In the labelled set: no wrong merge (shared phones, branches, floors, A-B-C chains), at least 80% of true pairs found, same result in any input order |
| 3. Coordinator | Cut-off, freeze, request budget, seat states, eligibility, with fake providers | A slow, paused or failing source leaves the first five and their timing unchanged; Tabelog failing still gives an answer |
| 4. First provider | One allowed source behind `--provider all` | No request outside its allowed route |
| 5. Cards and Muse | Sources, labels, offers per provider; rules in the owning skill files | A Muse run on a phone shows five complete cards |
| 6. Measure | See below | Targets met |
| 7. Other providers | One at a time, repeating 4-6 | Each passes alone |

The OpenTable route needs stage 2 and the owner's check, not stages 3-4.

Targets, none measured yet, against Tabelog alone:

| Measure | Target | Where |
| --- | --- | --- |
| Candidate list ready, median | At most 0.1 s later | Offline and live |
| First five delivered, median | At most 5% later | Offline and live |
| First five delivered, 95th percentile | At most 10% later | Offline only |
| 401, 403 or 429 | None | Live |
| New restaurants, and new offers for chosen ones | Recorded | Live |
| Lists that arrived before the cut-off, and HTTP requests, per provider | Recorded | Live |

A 95th percentile needs many runs, and repeating them live would strain the sites,
so it uses injected delays.

Stages 0 to 3 are offline and need no decision about access.

## Decisions for the owner

1. **First added source.** Hot Pepper uses public district and cuisine pages
   without a key. For seats, TableCheck needs approval, and OpenTable
   goes through the host connector.
2. **Venues without a Tabelog rating in the first five.** Proposed: allowed when
   Muse chooses them, with the label.
3. **Ikyu.** Proposed: link only.
