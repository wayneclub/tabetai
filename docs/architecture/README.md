# Architecture

Tabetai is the product. Tabelog and future sources are providers; Muse and
future clients are hosts. Neither a provider nor a host owns the shared
application. The repository checkout and host-installable bundles are
separate layouts.

## Ownership and imports

| Directory | Responsibility | Does not own |
| --- | --- | --- |
| `src/tabetai/domain/` | Ranking, signals, money and value rules | HTTP, templates, host state |
| `src/tabetai/ports/` | Normalized lookup inputs and provider capabilities | Provider construction |
| `src/tabetai/application/` | Discovery, recommendation, availability, local workspace workflows | Tabelog parsing, Muse widget APIs |
| `src/tabetai/providers/` | HTTP and conversion of source responses to the provider contract | Ranking, user-facing widgets |
| `src/tabetai/localization/` | Language selection and translated strings | Fetching or persisted user state |
| `src/tabetai/presentation/muse/` | Existing Muse renderer, templates, style and widget-specific behavior | Provider calls and ranking decisions |
| `src/tabetai/storage/`, `src/tabetai/calendar/` | File-backed helpers and calendar export | Host publication and booking submission |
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

## Add a provider without moving the core

1. Add the provider implementation under `providers/<provider>.py` and
   sanitized response fixtures under `tests/fixtures/<provider>/`.
2. Implement the read-only `Catalog` contract; implement `VenueCatalog` only
   if the provider can safely parse an identifier and resolve an official
   booking handoff. Treat availability as unknown unless exact time, date and
   party size are supported and matched.
3. Add one row to `providers/registry.py`: name, official hosts and whether
   its HTTP client already handles limits. Every command then accepts it; the
   CLI has no per-provider branch. Keep provider identifiers scoped before
   combining providers, and do not pretend that discovery, menus and booking
   capabilities are equivalent across sources.
4. Test the provider against the common workflow using fixtures before any
   live traffic. Define its supported operations and rate limits separately.

## Provider registry

`registry.resolve(name, url)` returns the named provider, else the one that
owns the URL, else Tabelog. A provider module supplies `create_catalog`,
`search`, `detail` and `booking_check`. It loads on first use.

`Provider.limits()` wraps each command. A 429 pauses that provider only, on
disk, so the next command does not send requests. `wait --provider <name>`
sleeps until it is ready. A 401 or 403 stops the command and is left to the
user. Tabelog does the same inside its own HTTP client. A catalog method that
catches its own errors hides a limit from this wrapper. Read a part that may
fail alone through `cooldown.optional`: it lets 401, 403 and 429 through, and
the caller lists the missing part in `read_failed`.

`recommend --also all` lists other providers beside Tabelog; see
[Multi-provider search plan](multi-provider-search.md). Every other command uses one
provider. Joining their facts is proposed in [Data integration plan](data-integration.md).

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

The [Japanese food understanding proposal](food-understanding.md) specifies
reviewed culinary knowledge, host-model reasoning, evidence-based meal offers,
and a staged implementation. It is design-only; the current ranking and host
contracts remain in effect until its migration and acceptance steps pass.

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

1. `application/recommendation_plan.py` resolves the meal, page cap, evidence requirements and output size once.
   A menu-sensitive query can widen the ranking pool without adding backup
   cards. Budget checks use the same meal as ranking.
2. `application/recommendation.py` coordinates discovery,
   ranking and final artifacts. Tabelog owns page parsing and source
   completeness. The CLI injects renderers and the image prefetch callback.
   The full manifest records the comparison and pick after successful rendering.
3. `application/updates.py` applies translations and review summaries in one
   pass per restaurant. The injected Muse editor owns text markup. Comparison
   generation failures propagate to the caller. Rebuilding a comparison
   reapplies the manifest's inline image policy only to the new file.
4. `application/media.py` owns image budgets and output-local reuse. Only the current run’s comparison is included. Check pending translations,
   missing review ranks and omitted images separately before publishing.

The editor still relies on generated HTML and review markers. A future host
with a different template supplies its own editor. A full re-render from a
versioned restaurant model would also support layout changes after discovery.

## Regional food discovery

The [food understanding proposal](food-understanding.md) has one executable
slice. The host passes an explicit willingness to consider local alternatives.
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

Run `python3 tools/sync_food_names.py ../tabetai-food-understanding` to
refresh the lexical projection. The original FoodIndex resolves draft
names and aliases only. No draft relation is evidence. The 36 entries in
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
