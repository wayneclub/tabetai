# Architecture

Tabetai is the product. Tabelog and future sources are providers; Muse and
future clients are hosts. Neither a provider nor a host owns the shared
application. The repository checkout and host-installable bundles are
separate layouts.

See [runtime boundaries](../decisions/0002-runtime-boundaries.md) for the current
dependency graph, migration rules and release checks. Historical V2 plans
describe design intent. Use the module map here for changes to shipped code.

Before adding a platform or changing a card, follow the [card integration guide](card-integration.md).

## Ownership and imports

| Directory | Responsibility | Does not own |
| --- | --- | --- |
| `src/tabetai/domain/` | Ranking, signals, money and value rules | HTTP, templates, host state |
| `src/tabetai/ports/` | Normalized lookup inputs and provider capabilities | Provider construction |
| `src/tabetai/application/` | Discovery, recommendation, availability, local workspace workflows | Tabelog parsing, Muse widget APIs |
| `src/tabetai/providers/` | HTTP and conversion of source responses to the provider contract | Ranking, user-facing widgets |
| `src/tabetai/localization/` | Language selection and translated strings | Fetching or persisted user state |
| `src/tabetai/presentation/muse/` | Existing Muse renderer, templates, style and widget-specific behavior | Provider calls and ranking decisions |
| `src/tabetai/storage/` | File-backed helpers | Host publication and booking submission |
| `src/tabetai/entry.py` | Command entry: answer host handoff commands without loading the application | Importing providers for a handoff |
| `src/tabetai/cli.py` | Composition: inject provider and renderer into workflows | Parsing provider HTML |
| `integrations/muse/` | Host skill instructions and design reference | A duplicate Python core |
| `tools/` | Checkout command and portable bundle builder | Running services or deployments |

The application receives its provider and card callbacks from the entry point;
it does not construct Tabelog or import a Muse renderer. Domain and port
contracts do not import providers, presentation, or the application. Providers
normalize responses; they do not render. The default CLI intentionally still
wires Tabelog and the existing Muse output to preserve the public command and
HTML contracts.

See [destination markets and public venue indexes](market-routing.md) for routing, rollout and index updates.

## Runtime map

Follow a recommendation from `entry.py` through `cli.py` to `commands/`.
Arguments and validation live in `arguments.py`. Provider and renderer wiring
lives in `commands/recommendation.py`. Keep search independent of the number of sellers.

| Area under `src/tabetai/` | Ownership |
| --- | --- |
| `application/recommendation/` | The public `recommend` coordinates plan, candidates, enrichment, preparation, publication and retry. Run state belongs to one invocation. |
| `application/search/` | Discovery, regional alternatives, availability and snapshots for a single catalog |
| `application/integration/` | Multi-source matching, source records, venue lookup and booking comparison |
| `application/host/` | Host exchange, card assistance, media and updates |
| `application/workspace/` | Selection, favorites, waitlist and bookings. Muse owns calendar actions. |
| `application/itinerary.py` | A trip draft to a plan. Lookups are injected by `commands/itinerary.py`. The draft rules and the scheduler are pure functions in `domain/itinerary_draft.py` and `domain/itinerary.py`. |
| `providers/` | Profiles and registry select adapters, markets routes by destination, and the pool readers use the shared directory. |
| `providers/adapters/` | One module per platform: the catalog the registry loads. It turns platform answers into the shared row contract. `list_workflow.py` holds the paging, ordering and menu reuse that plain list platforms share. |
| `providers/clients/` | One module per platform for requests, URL checks and response parsing, when an adapter needs that apart. `korean_query.py` holds the search words Korean platforms share, and `listing.py` reads ids, ratings and photos that platforms write the same way. |
| `providers/transport/`, `providers/accounts/`, `providers/geography/` | Shared HTTP and pauses, signed-in sessions, and area resolution |
| `domain/signals/` | Diet, preferences, text, offers and policies. Ranking consumes these signals. |
| `knowledge/`, `storage/` | Curated inputs and persistence. Workspace writes use `storage/workspace.py`. Hold `locked(path)` from read to save. |
| `localization/`, `presentation/muse/` | Language resources, translation access and linting, then host-specific HTML and images |

For seller boundaries and verification see [cross-platform restaurant data](data-integration.md).

## Add a provider without moving the core

The minimum directory integration has two runtime edits. Add a module under
`src/tabetai/providers/adapters/` and a declaration in `providers/profiles.py`. Keep
sanitized examples in `tests/fixtures/<name>/` and test the adapter offline.

```python
# providers/profiles.py, inside PROFILES
Profile("demo", "Demo", frozenset({"demo.example"})),
```

`providers/adapters/demo.py` supplies `create_catalog()`. The default profile enables
only `search`. Its catalog implements `search(SearchQuery)` and returns rows.
The registry supplies the CLI envelope. A module can override `search(args)`
for source-specific metadata, as TableCheck does. The same convention applies
to `detail`, `card` and `gallery`. Keep new request parameters and HTML parsing
in the adapter. Extend SearchQuery only for a shared user intent.

| Capability | Opt in | Implementation |
| --- | --- | --- |
| Direct lookup | Add commands to the profile | Catalog methods for those commands. Use `VENUE_COMMANDS` for the full existing set |
| Upstream recommendation filters | Catalog sets `accepts_preferences = True` | Receive budget, meal and preferences in the primary query. Leave disabled for broad discovery |
| Combined recommendation | `joins=True` | `listing(query)` or `listing_page(query, page)`, plus enrichment for selectable rows. Optional `identity(row, locale)` supplies proof. `connects` in the profile names hosts to open early, and `menus_apart = True` on the catalog marks dishes on a separate page |
| Direct booking check | `booking_module="demo"` | The named module supplies read-only `booking_check(args)`. A link-only source sets `commands=frozenset()` |
| Booking comparison and waitlist comparison | Booking check plus search and detail | Registry supplies the same readers to both workflows |
| Session planning | `session` | Approved login hosts, links and markers. Keep credentials out of profiles |
| Photos and source labels | `images`, `label`, optional `card_label` | Exact image hosts and display text. CLI passes labels to Muse |

## Provider registry

`registry.resolve(name, url)` returns the named provider, else the one that
owns the URL, else Tabelog. Profiles contain static data. The registry loads
the selected implementation on first use. The CLI derives command choices
from declared capabilities.

```mermaid
flowchart LR
    P[Provider profiles] --> R[Registry]
    R --> D[Direct search]
    R --> M[Primary discovery]
    R --> O[OtherSources]
    R --> B[Booking comparison and waitlist]
    M --> C[Recommendation]
    O --> C
    C --> V[Confirmed match]
    B --> V
    V --> E[Domain venue evidence]
```

One direct search stays on its selected catalog. Only combined recommendations
start side listings. `OtherSources` owns pagination, deadlines and snapshots.
`Routed` sends selected rows back to their source. `application/integration/venue_lookup.py`
checks all available list evidence before spending an identity read. A card
allows one identity read per other source for a row missing coordinates.
A booking comparison allows up to five per source. Both keep the original
listing URL and use `domain/venue.py` for the match decision.

`Provider.limits()` wraps each command. A 429 pauses that provider only, on
disk, so the next command does not send requests. `wait --provider <name>`
sleeps until it is ready. A 401 or 403 stops the command and is left to the
user. Searches and comparisons that only add this provider beside another then
leave it out for 30 minutes; a command that names it still goes out. A mixed
`recommend` does the same: if the main catalog is paused or returns 429, the
other lists still answer. Tabelog does the same inside its own HTTP client.
Every request leaves through `transport/`. One machine-wide turn per host in
`transport/host_turn.py` keeps the gap between starts, and hosts never wait for
each other. Its `RULES` hold the measured gaps; a host that nobody measured waits
0.5 s. `transport/web.py` adds the provider pause and a reused HTTPS connection.
A 429 starts the pause there, also for account and booking pages, and even when
the adapter goes on without that part. A catalog method that
catches its own errors hides a limit from this wrapper. Read a part that may
fail alone through `cooldown.optional`: it lets 401, 403 and 429 through, and
the caller lists the missing part in `read_failed`.

`recommend --also all` lists other providers beside Tabelog; see
[Multi-provider search plan](multi-provider-search.md). `booking-check --also all` and
waitlist comparison reuse `registry.booking_sources()`. See [cross-platform data](data-integration.md) for fact priority and seller-specific offers.

## Add a feature or a host

Add a workflow in `application/` when it has a distinct use case; add shared
business rules in `domain/`. The directory only gets a new subpackage when
there are several modules with one owner, not for every small feature. A new
host gets its own skill and renderer, with shared result data and the same
domain rules. Do not import Muse runtime code from a new host.

The public JSON and CLI shapes are compatibility contracts. Internal imports
may change. Existing HTML is regression-tested against its original renders.
Existing user data remains in its established locations; the bundle builder
does not migrate or modify it.

See the [contributor workflow](../development/README.md),
[performance notes](../operations/performance.md) and
[TableCheck integration design](../integrations/tablecheck.md).

The [food workflow](food-understanding.md) has two entry points. Ordinary
recommendations use the compact lexical index. Explicit food commands use
`application/food/` for retrieval, memory and meal evaluation. The provider
registry supplies the evaluation catalog. Domain policy and service hours
stay separate from corpus validation and private file storage.

## Optional phased enrichment

`PhasedCatalog` adds ranking material, deferred menus, and a single-page
shortlist photo lookup without changing the existing `Catalog` methods.
The application defers menus only when a selected course and existing lunch
service evidence settle those score inputs and no preference/dietary/AYCE
filter needs menu evidence. Other providers keep the existing full path.
Full emitted cards finish menus before translation strings are collected.

Image bytes use the separate, bounded provider image transport. The
`embed-images` application workflow runs after rendering/translations, reuses
local public raster files, and rewrites only HTML image sources. The compact
JSON retains original photo URLs and reports counts, not Base64. Host inline
image support is an acceptance gate, not a provider guarantee.

## Recommendation lifecycle

1. `application/recommendation/plan.py` resolves the meal, page cap, evidence requirements and output size once.
   A menu-sensitive query can widen the ranking pool without adding backup
   cards. Budget evidence uses the same meal as ranking.
2. `application/recommendation/__init__.py` coordinates discovery,
   ranking and final artifacts. Tabelog owns page parsing and source
   completeness. The CLI injects renderers and the image prefetch callback.
   The full manifest records the comparison and pick after successful rendering.
3. `application/host/updates.py` applies translations and review summaries in one
   pass per restaurant. The injected Muse editor owns text markup. Comparison
   generation failures propagate to the caller. Rebuilding a comparison
   reapplies the manifest's inline image policy only to the new file.
4. `application/host/media.py` owns image budgets and output-local reuse. Only the current run’s comparison is included. Check pending translations,
   missing review ranks and omitted images separately before publishing.

The editor still relies on generated HTML and review markers. A future host
with a different template supplies its own editor. A full re-render from a
versioned restaurant model would also support layout changes after discovery.

## Regional food discovery

For regional discovery the host passes an explicit willingness to consider local alternatives.
A station is a different search scope from its surrounding district. Unknown
Fuji locations need clarification before any HTTP call.

| Decision | Owner | Evidence and limits |
| --- | --- | --- |
| Resolve area and cuisine IDs | Tabelog provider | Station or district code, including the station suffix. Hoto uses RC012404. |
| Resolve food evidence | FoodIndex and FoodIntent | Unambiguous names identify categories. Shared traits indicate similarity. Independent regional references support provenance. |
| Bound the search | Application regional discovery | Read the requested category and an unfiltered area page in parallel. The third read probes a sourced local category or the strongest shared traits. Dated requests use it for an unrestricted primary list. Never widen to a parent area on this path. |
| Admit a venue | Domain and recommendation plan | Exact published category token, unique ID, explicit thresholds, budget proximity and compatible meal evidence. No name-only matches. |
| Compose cards | Recommendation workflow | Keep original matches at 3.4/80 or higher. If fewer than two, consider up to two originals in total at 3.2/20 or higher. Fill remaining places only with qualifying alternatives. No guarantee of five. |
| Explain results | Muse | Show category evidence on each alternative and in comparison. Keep requested cuisine and observed category distinct. The regional source cannot prove a menu item. |

Flexible discovery is enabled only for flexible requests
without keyword, menu-dependent constraints or backups. Explicit minimums
override the default on that dimension. A known meal conflict is excluded
before and after enrichment. Unknown service is not confirmation. The budget
proximity check is the existing twice-budget discovery heuristic, not a final
price guarantee. The top five share one enrichment and media queue.
The candidate score still measures fit to the original cuisine. Presentation
groups original choices before alternatives, then ranks within each group.

### Knowledge provenance

Edit only the source files listed by `editorial/food-authoring/manifest.json`.
Run `python3 tools/food_knowledge.py check` after authoring changes and then
`sync --write` to regenerate every fixed projection. `food_names.json` and
`category_names.json` contain search names and aliases, not factual evidence.
See [the authoring contract](../development/food-knowledge-authoring.md).
For search, recommend and prewarm, resolve the destination before interpreting
food aliases. Outside Japan, `domain/market_food.py` keeps explicit styles
distinct from local defaults. For example, 火鍋 maps to hot_pot in Taiwan,
while 日式火鍋 maps to nabe. Providers render these IDs as search terms.
Tripadvisor uses English facets across markets. Unknown local terms stay intact.
These mappings describe search vocabulary only. They do not certify regional
origin, menu availability or dietary suitability. The V2 record contract covers
claims, sources, retrieval, plans, evaluation and local preferences. The
authoring guide describes
migration and review. Vocabulary entries never become reviewed claims.

### Global food vocabulary

`knowledge/food-v2.json` holds stable IDs, sparse language labels, aliases,
parents, discovery tags and market packs. Add a locale to a label without
changing the schema. Each pack declares its search language, suggestions,
city-specific priorities and defaults for ambiguous terms. Display labels
fall back from locale to language to English. Keep explicit styles distinct.
The offline Japanese guide still owns seasons and festivals.

- `food resolve --market TW --term 火鍋 --language en` returns the global
  entity and separate matches across the original lexical corpus.
- `food guide --area Seoul --language zh-TW --topic light` produces local
  search words. Use the chosen word as the recommendation keyword. Pass
  `--market JP` for V2 in Japan. Omit V2 options for the seasonal guide.
- `--personalize` reads active preferences, restrictions and consented
  taste data locally. `--no-memory` bypasses all personal reads. Unknown
  ingredients and cross-contact still require confirmation with the venue.

Increment the positive integer revision with every published change.
The learning Worker serves the public vocabulary for Muse and the index Worker supports older clients at `GET /v2/food`.
`--refresh` sends only a revision validator. A 304 reuses the bundled data.
A newer validated pack applies for the current command. Invalid graphs,
older versions, missing IDs, timeouts and unsupported responses fall back
to the bundle. There is no persistent client copy or personal upload.
Run `node infra/index/check.mjs` and the market food tests before deployment.
Deploy the Worker separately. Omit `--refresh` to bypass the service.

In Japan, `application/search/dish.py` turns a dish the user names into a cuisine, its
Japanese name and evidence. `dish_cuisines.json` maps name endings to cuisines:
add an ending, not each dish. `--genre` from the host overrides that guess.
A dish is a food of its own, never an alias of its cuisine.
A provider with `dish_listing` also reads its own page for the dish. Hot Pepper's
codes are in `hotpepper_dishes.json`. Its text search is closed to crawlers, and
Ikyu's list API ignored the keyword when tested, so neither is used for dishes. No draft relation is evidence. The 36 entries in
`knowledge/categories.json` encode approximate traits for retrieval.
Never infer ingredients, allergies or a local tradition from similarity.
`knowledge/place_evidence.json` stores geographic scope, category and
attribution independently of the requested dish. New areas work without
entries. Every alternative requires a matching venue category.

By default Muse receives all eligible recognized categories in one batch with live
venue labels, price, rating, review counts, location and availability.
Traits guide reasoning and cannot establish actual ingredients. Explicit
floors and meal conflicts still apply. The host determines both the mix
and the order before enrichment. Only IDs from this batch are accepted.
Invalid replies stop the run. The process retains the original rows until
selection or cancellation, without a model deadline or a second search.
See the Muse skill for the file and stdin protocols.

### Overlap and single-response selection

The split workflow starts at most four detail reads if selection is still
pending after 150 ms. It reuses matching futures in the original selection
order. Unselected rows never start menu or photo reads on this path.
The host can disable this with `--prefetch-limit 0`. The delay is a
speculation threshold and never a deadline for the host.

The optional `--muse-once` workflow moves enrichment before selection.
It offers the requested limit plus two options, capped at seven. For
explicit broad analysis `--all-candidates` includes the entire eligible
discovery batch. Search scope and explicit floors are unchanged. The
application validates selected IDs, remaps summaries from venue IDs to
ranks and translates only the selected union of text IDs. It keeps the
selected rows in host order. Each venue has up to three review samples
and bounded menu excerpts. The input does not claim exhaustive coverage.
