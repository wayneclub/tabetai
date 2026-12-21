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
3. Wire the new provider at an entry point, not in a ranking function. Keep
   provider identifiers scoped before combining multiple providers. TableCheck
   remains design-only; do not pretend that discovery, menus and booking
   capabilities are equivalent across sources.
4. Test the provider against the common workflow using fixtures before any
   live traffic. Define its supported operations and rate limits separately.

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
