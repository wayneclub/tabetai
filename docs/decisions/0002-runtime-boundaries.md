# Runtime boundaries and extension checklist

Accepted for the source tree and shared public directory. Complements
[the original layout decision](0001-provider-neutral-source-layout.md).

## Stable interfaces

The checkout root holds project files. The Python import root is `src/`.
Its one package `tabetai/` supplies the same qualified names under the Muse
bundle's `lib/`. Keep imports stable for workers and existing skills.
Use `tools/tabetai_cli.py` in a checkout and `bin/tabelog.py` in a bundle.
The legacy sample location `tabelog/examples/` moved to `examples/`.
Generated graphs, card output and interpreter caches are disposable artifacts.
Never publish them as a second source tree.

## Runtime flow

```mermaid
flowchart TD
  entry --> worker
  entry --> cli
  worker --> cli
  entry --> warmup[commands/warmup]
  worker --> warmup
  cli --> warmup
  cli --> commands
  commands --> application
  commands --> providers
  commands --> presentation
  application --> ports
  providers --> ports
  application --> domain
  providers --> domain
  providers --> pool[shared_pool client]
  pool -->|canonical public GET| edge[Pool Worker]
  cron --> feeds[reviewed sites and group parsers]
  feeds --> D1
  edge --> D1
```

Arrows describe principal calls. The module map in `docs/architecture/README.md`
lists additional responsibilities. Command composition owns provider selection,
language and host callbacks. Lightweight warmup must not load the CLI.
The local Python worker is optional and distinct from the Cloudflare Worker.
Google Maps and OpenTable share a URL parser in `providers/opentable_links.py`.
Keep URL parsing independent of search and network initialization.

Inside `providers/` imports go one way: registry, then `adapters/`, then
`clients/`, then `transport/` and `geography/`. A client serves one platform and
never imports another platform's client, an adapter or the registry. Move what
several clients share to a module named for its purpose, as
`clients/korean_query.py` does. A caller passes in registry lookups a client
needs. `tests/test_dependency_boundaries.py` checks this.

## Where to extend

| Change | Owner | Required evidence |
| --- | --- | --- |
| New country or city | Market routes, geography and public area aliases | Native and alternate spellings, district isolation, unavailable provider |
| Cross-border platform | Adapter, client, provider profile and per-market task routes | Test search, detail, matching and seats independently |
| Single restaurant | Search and verified venue identity | Branch, floor, conflicting IDs, phone and distance controls |
| Broad recommendations | Candidate discovery, enrichment, preparation, publication | Top five, distinct labels, live coverage and per-stage latency |
| Official branch | Pool sources.json and public-directory.mjs | Exact link from the official page, expiry and withdrawal |
| Group feed | Regional parser or dedicated source parser, explicit UTC slot and feed-refresh.mjs | New branch, missing branch, conflicting scope and stale response |
| Host or card | Integration instructions and presentation callbacks | Build outside checkout and test the installed command |

Keep the search workflow independent of seller count. Start optional public
reads in parallel with eligible discovery. A directory hit carries no proof of
price, rating, dietary safety or seats. Do not send private filters, favorites,
allergies, booking records or saved locations to the directory. A single-place
lookup must not silently widen to a regional recommendation.

Use the first review page alongside the detail request only when the ID is
already known. At most three extra reads can run per process. Later pages use
their own continuation rules. Treat rate limits as provider failures. Preserve
the catalog's partial-result policy and avoid using stale availability.

## Verification and migration

1. Inspect current main and the installed command before moving code. Keep
   shared logic in one owner. Move pure helpers below their consumers.
2. Use Graphify on a temporary copy of src to identify highly connected code.
   Run `python3 -m unittest discover -s tests -p test_dependency_boundaries.py`
   for the module-level cycle gate. It includes local imports and relative
   imports. Dynamic plugin loading also needs runtime tests.
3. Exercise the modified adapter and its neighbors, build a fresh bundle,
   run all tests, compare regional pilots and check the Worker emulator.
4. Release compatible server additions before clients consume them. Check
   actual D1 timestamps after cron. A successful GET proves readability only.
   For rollback disable a bad listing or restore the previous Worker version.
   Preserve the public envelope and deployed command names across releases.
