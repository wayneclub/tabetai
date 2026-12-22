# Provider-neutral source layout

**Status:** Accepted for the source tree; host deployment is separate.

## Context

The previous Muse-first layout nested shared Python modules inside
`tabelog/bin/tabetai/`. That path conflated product, provider and install
layout and made new providers look like extensions of Tabelog.

## Decision

Use `src/tabetai/` for source, `integrations/` for host instructions, and an
explicit bundle builder for installation. Inject the provider and renderer at
the CLI boundary. Keep hard dependencies on provider selection and the existing
Muse renderer at that boundary. Keep fixtures offline and verify import rules.

## Alternatives considered

Moving the directory without changing imports would still hard-wire Tabelog in
shared code. Creating separate installable projects for each provider or host
would introduce duplicated packaging and release maintenance before it is needed.

## Consequences

The old source-checkout CLI path is replaced by `tools/tabetai_cli.py`. A built
Muse bundle keeps its `bin/tabelog.py` command (the `bin/calendar_feed.py`
subscription feed was later removed, 2026-12-22: calendar is paired-device
only) and unchanged card output. Other providers and hosts can be added without a shared
core move; wiring new providers and validating their capabilities are still
separate work.
