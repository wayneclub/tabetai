# Tabetai documentation

- [Runtime skill](../integrations/muse/SKILL.md): what Muse reads first. It holds the recommendation and opens the other files.
- [Flow after a pick](../integrations/muse/FLOW.md): order and gates from a pick to the visit.
- [Architecture](architecture/README.md): source layout, ownership, and extension points.
- [Japanese food understanding](architecture/food-understanding.md): proposed knowledge structure, evidence sources, reasoning contracts, and implementation plan.
- [Food-understanding requirements](architecture/food-understanding-requirements.md): host requirements for the Tabi knowledge engine.
- [Multi-provider search plan](architecture/multi-provider-search.md): proposed combined search, data flow, matching and stages.
- [Ranking formula](architecture/ranking.md): weights, preference bonuses and penalties.
- [Development](development/README.md): naming, tests, and documentation rules.
- [Writing skill instructions](development/skill-authoring.md): which file owns each rule, and how to add one.
- [Project and skill discovery](development/discoverability.md): repository topics and agent entry points.
- [Muse acceptance](integrations/muse-acceptance.md): install and iPhone verification.
- [TableCheck integration](integrations/tablecheck.md): proposed provider integration.
- [Card design](../integrations/muse/DESIGN.md): principles, tokens, card layouts and layout checks.
- [Muse widget limits](operations/muse-widget-limits.md): what was tried on a device and what failed.
- [Performance](operations/performance.md): request budgets, benchmarks, and rollout limits.
- [Decision record: Provider-neutral source layout](decisions/0001-provider-neutral-source-layout.md).
- [Privacy and third parties](operations/privacy-and-third-parties.md): booking-record privacy rule and external services.
- [Plain-HTTP booking](operations/plain-http-booking.md): what can be plain HTTP (vacancy API, form pre-check) and what stays in the browser (auth, card/3D, submit).
