# V2 implementation work packages

Paths are relative to `src/tabetai/` unless explicitly repository-level. Owners describe responsibilities. F and D references map to the [validation runbook](../operations/v2-validation.md). Approval to start one package does not release dependent packages.

## V2-00 • Integrator baseline

Compare current main, development HEAD, tracked edits and untracked files. Inventory the existing Worker, index, locales, connector, comparisons, wait monitoring and recommendation code. Identify independent changes worth porting. Capture versions, baseline failures and restore points. Run diagnostics on each available version. Supply fixture contracts for missing integrations. Return the ownership map before splitting work.

## First independent changes after 00

- **01 Private records** — `application/workspace/bookings.py`, `storage/workspace.py` and reminders. Address F1. Test same slot with different numbers, providers and accounts, missing numbers, replay, changed confirmation, concurrent writes and stale selections. Assert only the selected record changes. Dry-run a reversible synthetic migration with record and conflict counts. Never recreate lost data by inference.
- **02 Venue and availability** — `domain/venue.py`, `domain/venue_data.py`, integration adapters for OpenTable and booking comparison. Agree with 03 on destination and instant. Cover F2, F3 and F7 with conflicting evidence, multiple matches, equal instants, wrong listing, absent or future timestamps, expiry, exceptions and hung or exited workers. Return unknown or late within the request deadline.
- **03 Routing** — `providers/markets.py`, geography, prewarm and integrator-owned entry points. Cover F4 and F6 before any outbound call. Assert zero wrong-market calls for disabled US, unknown and ambiguous destinations, including background jobs. Explicit Ikyu calls only Ikyu. Exercise local dates, DST, money and existing JP commands.
- **04 Rights and v1 withdrawal** — repository `infra/index/` and `providers/venue_index.py`. Inventory source grants, derived membership, attribution, expiry, redirects and cache keys. Reproduce F5. Simulate withdrawal across warm v1, v2, batches, cursors and conditional reads. Reject old 200 and 304 responses and quantify residual client TTL. No production purge.

## Dependent changes

| ID and owner | Requires | Deliverable and proof |
|---|---|---|
| 05 Data service | 03, 04 | Isolated v2 schema and Worker contract. Test empty and synthetic v1 databases, ordered binds, bounded batches and D1–D5. Exercise rival publishers, equal-count content swaps, expired rights, wrong scope, restore, cursor rotation, throttling and load. Preserve v1. |
| 06 Identity | 02, 03, 05 | `application/search/by_name.py`, venue index and dictionaries. Test five locales including decomposed Hangul, kana, long vowels, Chinese variants, mixed scripts and former names. Find the last area match among 20 namesakes. Test fresh bypass and each HTTP fallback. |
| 07 Recommendation | 05, 06 | `application/recommendation`, search and domain ranking. Replay identical sources with no pool, optimized live fill and 10/30/50/unlimited candidates. Check parent fallback, branch deduplication, strict filters, sixth-place replacement, seen exclusions and total disablement. |
| 08 Muse | 03 to start, 07 to integrate | `application/host`, `presentation/muse` and repository `integrations/muse`. Verify five languages, no images, slow network, missing connector, comparison and pagination. Separate model, card, device and transfer measurements. |
| 09 US read pilot | 02, 03, 04 plus 07 and 08 for pool trials | Verify permitted OpenTable named search, city discovery, slot reads and host handoff independently in NYC and LA. Reject Tokyo defaults and Japanese URLs. Leave unsupported routes disabled. No holds. |
| 10 Integrator | All packages in proposed scope | Deliver a per-city and task decision, compatibility report, disablement, withdrawal and recovery drills, monitoring owners and manual escalation. Leave failing paths disabled or retain a safe existing flow. No deployment. |
