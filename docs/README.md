# Tabetai documentation

- [Canonical flow](../integrations/muse/FLOW.md): the authoritative
  end-to-end process (States 0–12, gates, forbidden improvisations) every
  host agent executes; identical copy in `integrations/claude-duet/`.
- [Architecture](architecture/README.md): source layout, ownership, and extension points.
- [Japanese food understanding](architecture/food-understanding.md): proposed knowledge structure, evidence sources, reasoning contracts, and implementation plan.
- [Food-understanding requirements](architecture/food-understanding-requirements.md): host requirements for the Tabi knowledge engine.
- [Development](development/README.md): naming, tests, and documentation rules.
- [Project and skill discovery](development/discoverability.md): repository topics and agent entry points.
- [Claude Duet setup](integrations/claude-duet.md): package and smoke-test the read-only skill.
- [Muse acceptance](integrations/muse-acceptance.md): install and iPhone verification.
- [TableCheck integration](integrations/tablecheck.md): proposed provider integration.
- [Performance](operations/performance.md): request budgets, benchmarks, and rollout limits.
- [Decision record: Provider-neutral source layout](decisions/0001-provider-neutral-source-layout.md).
- [Privacy and third parties](operations/privacy-and-third-parties.md): booking-record privacy rule and external services.
- [Plain-HTTP booking](operations/plain-http-booking.md): what can be plain HTTP (vacancy API, form pre-check) and what stays in the browser (auth, card/3D, submit).
