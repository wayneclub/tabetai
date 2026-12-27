# Tabetai V2 agent handoff

Proposal reviewed on 2026-12-27. Start with V2-00 only. These documents grant no implementation, production access, deployment or reservation authority. Existing runtime instructions remain in force.

## First assignment for Claude or another coding agent

> Read AGENTS.md and this handoff on current main. Perform V2-00 in read-only mode. Record the upstream SHA, available development revision and working changes separately. Reproduce applicable failures with synthetic data outside the checkout. Return a file ownership map, failing examples, dependencies, suggested first fix and rollback point. Identify unavailable evidence explicitly. Stop before editing or publishing.

## Reading order

1. [Work packages](v2-plan.md) assigns dependencies, scope and acceptance tests.
2. [Design and query paths](../architecture/v2-design.md) explains branch identity, languages, candidate reuse and private state.
3. [Market decisions](../integrations/v2-markets.md) separates research evidence from permission.
4. [API and update contract](../architecture/v2-api.md) pairs with the [reference specimens](v2-examples/).
5. [Validation runbook](../operations/v2-validation.md) covers reproductions, release gates and rollback.

## Coordination

Use one isolated worktree per approved package. One integrator owns shared CLI dispatch, registry, ports, shared fixtures and integration order. Agree on typed inputs and outputs before parallel edits. Keep provider details inside adapters and ranking in the domain. Follow repository skill-authoring rules before changing host instructions. Preserve unrelated edits and never publish a development snapshot wholesale.

For each return include task ID, tested base and diff, changed paths, before/after fixture outcomes, commands and failures, untested environments, privacy review, rollback and remaining decisions. Run the full repository suite and whitespace checks after integration. Check dependency declarations and stage a fresh Muse bundle for path or asset changes. Refresh against main before pushing any separately authorized work.

This edition consolidates the local plan, design review, checks and handoff. Diagnostic output is summarized. Local caches, credentials, raw traces and installation state do not belong in this package.
