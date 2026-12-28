# Tabetai V2.1 agent handoff

Use the 2026-12-28 review first. The V2 archive below supplies historical context. The sequence in V2.1 supersedes conflicting work orders. All changes remain proposals.

> Read AGENTS.md and the V2.1 links below. Start with R0 only on latest main. Reproduce routing and pool findings in a disposable environment. Return the SHA, capability differences, evidence gaps by cohort, existing implementations to reuse, failing fixtures, ownership and rollback points. Do not edit, deploy, contact restricted providers or perform booking actions.

1. Read the [work plan](v2-plan.md) and [shipped market behavior](../architecture/market-routing.md).
2. Review the [ten-market evidence](../integrations/v21-market-evidence.md) before selecting any pilot.
3. Follow the [routing and cache design](../architecture/v21-routing.md) and [reproduction guide](../operations/v21-validation.md).
4. Report observed, simulated, proposed and unknown separately. Missing research is not a zero. A page, channel capability and grant are distinct. Never turn a survey percentage into a routing weight automatically.

## Supporting V2 references

1. [Work packages](v2-plan.md) assigns dependencies, scope and acceptance tests.
2. [Design and query paths](../architecture/v2-design.md) explains branch identity, languages, candidate reuse and private state.
3. [Market decisions](../integrations/v2-markets.md) separates research evidence from permission.
4. [API and update contract](../architecture/v2-api.md) pairs with the [reference specimens](v2-examples/).
5. [Validation runbook](../operations/v2-validation.md) covers reproductions, release gates and rollback.

## Coordination

Use one isolated worktree per approved package. One integrator owns shared CLI dispatch, registry, ports, shared fixtures and integration order. Agree on typed inputs and outputs before parallel edits. Keep provider details inside adapters and ranking in the domain. Follow repository skill-authoring rules before changing host instructions. Preserve unrelated edits and never publish a development snapshot wholesale.

For each return include task ID, tested base and diff, changed paths, before/after fixture outcomes, commands and failures, untested environments, privacy review, rollback and remaining decisions. Run the full repository suite and whitespace checks after integration. Check dependency declarations and stage a fresh Muse bundle for path or asset changes. Refresh against main before pushing any separately authorized work.

This edition consolidates the local plan, design review, checks and handoff. Diagnostic output is summarized. Local caches, credentials, raw traces and installation state do not belong in this package.
