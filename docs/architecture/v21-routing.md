# V2.1 cross-market routing and pool cache

Proposed extension to the [V2 design](v2-design.md) and [read contract](v2-api.md). The [current router](market-routing.md) remains authoritative for shipped capabilities. No new API, cloud storage or platform grant is active. Pilot candidates come from the [evidence register](../integrations/v21-market-evidence.md).

## One destination and one plan per request

1. Resolve explicit market, subdivision, locality and area as a consistent hierarchy. Country names, ISO codes and city aliases use versioned dictionaries. An unambiguous supported Japanese station remains valid. Unknown, conflicting or ambiguous input returns clarification before network, prewarm and pool lookup. Ask which Portland or Springfield. Resolve Paris in Texas and London in Ontario from subdivision evidence. Never combine US and Australia/Sydney. Use device coordinates only with nearby consent. Store destination ID, boundary version, IANA zone and currency with the run. A destination change invalidates previous cursors and pending selections.
2. Keep interface language, input script, provider locale, time zone and user location independent. Normalize aliases using V2 n1. Retain the original five locales and Thai. Include French accents and Traditional Chinese variants in fixtures. Preserve unknown zones for discovery only. Require venue-local time, offset, party, fees, minor currency units and confirmed branch for offers.
3. Resolve task (discover, named, identify, enrich, compare, availability, handoff, manage), explicit provider, permitted channels, deadline and call budget. Compute eligible sources from profile, geography, rights, consent and supported operation. A city may narrow a market. Expanding access requires a reviewed grant. A worldwide adapter grants no implicit country access. Explicit source bypasses shared snapshots and never fans out. An unavailable source gives a reason and permitted alternatives without silently switching. Only explicit freshness forces all eligible reads live in broad mode. Broad mode alone allows reuse. Freeze eligible slots before evaluating transient health and host availability.
4. Keep public research as an input to a reviewed plan. Never infer residence. Optional preferences such as local-language results, visitor-friendly booking or an international phone requirement affect private decisions only. Start with the same public pool. Evaluate the original-language result and verified translated name side by side. Keep unmatched venues eligible without borrowing an offer or rating.
5. Account for every eligible discovery source even when five results are already available. Run discovery, qualify hard constraints, deduplicate by verified branch and rank locally. Add optional partner data for finalists under a single monotonic deadline. Each call receives the remaining budget including transport time. Limit fan-out across cards and per provider. Cancel pending work and discard late results. Ensure executor cleanup cannot add another timeout. Never start transaction retries. Check live offers just before use. Existing bookings always retain their original channel.

For example, a Korean query for Manhattan sushi selects US and the venue time zone. Maps discovery can lead to independently verified Yelp and Resy pages. The OpenTable web path can find a listing while the Muse connector, if available and authorized, verifies a selected offer. A Sydney OpenTable page alone cannot enable the same adapter or connector in AU. Google Maps, Places, Google Search and Muse location are distinct capabilities with separate permissions.

## Proposed data model

Keep static profiles and versioned policy in source control initially. Generate a single validated policy artifact for the host and Worker. Avoid a second editable registry in D1. Reuse V2 markets, areas, listings, proofs, grants and evidence. The logical records below specify keys, even when represented as configuration.

| Record | Key and mandatory data |
|---|---|
| Channel | provider, channel, operation. Declare direct, host or link execution, domains, ID namespace, locales, limits and adapter version. |
| Admission | market, optional city, operation, provider, channel, revision. Include role, enabled flag, grant references, effective dates, rate and timeout budgets, reviewer and fallback order. Reject duplicates and cycles. |
| Study | study ID and measure ID. Record URL, dates, geography, cohort definition, sample and eligible base, question, selection mode, value, uncertainty, sponsor and review date. Unknown measures are null. |
| Observation | time bucket, market, city, task, channel and policy version. Store aggregate successes, eligible unique branches, calls, late results, latency distribution and cost. Suppress small cells and precise queries. |
| Source pool | Separate internal table keyed by market, area, cuisine, meal, scope version, provider, channel and source query version. Store opaque ID, lease, generation, coverage and expiry. Include source locale only where output differs. |
| Integrated pool | Keep existing v2_candidate_pools uniqueness. Scope version covers boundary, taxonomy, normalization and sampling strategy. Each immutable generation records policy revision and ordered contributing source generations. |
| Dependencies | Integrated generation, branch, source generation, listing proof and evidence ID. Index reverse edges by market and grant. Remove individual projected fields or block the generation when membership becomes unsupported. |

Use composite market foreign keys throughout. A provider's local ID must remain unique within its declared namespace and market. No cross-country merge by slug. Do not encode a provider as a fake scope version. The original [schema](../development/v2-examples/design/schema.sql) supports integrated pools only. Add separate source tables, version and member tables plus dependency edges in an isolated migration first. No in-place changes to v1.

## Read and invalidation rules

| Layer | Reuse boundary | Refresh policy |
|---|---|---|
| Destination | Public canonical area and boundary version | Revalidate on dictionary or boundary change. |
| Identity | Market, provider namespace, listing, proof revision | Block contradictions, moves and withdrawn evidence immediately. |
| Source pool | Approved source key above | Build only with explicit storage and cross-user rights. |
| Integrated pool | Market and public scope above | Merge only with derivative and mixed-display rights. No private inputs. |
| Fact | Market, branch, field, qualifier, locale and evidence | Expire independently. Attribute prices, scores and assets. No copied images by default. |
| Session and inventory | Private run and account | Keep seen IDs and comparison privately. No shared availability, holds, loyalty, allergy, booking, exact location or preference fields. |

The public GET pools route returns the integrated projection only. Source pools and lineage are internal. Preserve the V2 schema for compatible responses. Advertise supported tasks through capabilities. Version incompatible changes separately. No audience, party, date or free text in shared keys. Private ranking may change presentation but cannot change public membership.

- On hit, revalidate enablement, policy, dependencies and expiry before returning any page or 304. Before refresh_at serve fresh only for a complete validated scope. From refresh_at until stop_at serve stale only when explicitly permitted, otherwise miss. Stop at the earliest grant or dependency deadline. Restricted content defaults to no-store. If authoritative revocation status is unavailable fail closed.
- On miss, permit bounded live fill in the host. A trusted worker alone may claim refresh. Collapse concurrent rebuilds by key with a conditional lease and increasing epoch. Enforce global provider quotas across countries and narrower channel quotas. Preserve partial coverage on timeout or refusal. Respect Retry-After. Never turn denial into absence or an automatic alternate channel for the same restricted data.
- Stage and verify source generations before merging. Recheck every input generation, digest, policy and lease at atomic publication. A changed source invalidates staging. Keep older eligible generations for rollback. Bind cursors to market, filters, policy, scope and generation. Restart on 409 and suppress seen branches privately.
- Revoke reads before purge, then traverse dependencies, invalidate aliases, facts, both pool layers, conditional reads and v1. Rebuild from allowed inputs. Never restore a revoked generation. A provider with no reuse rights can participate only through a separately authorized live path. If no sources qualify, disable shared pools entirely.

## Selecting sources

The approved market policy defines the discovery universe. Survey evidence guides admission trials only. Preserve breadth at runtime. The discovery guide in the documentation index governs coverage and refresh semantics.

Optimize by city and task. Test each additional source against the same baseline. Measure incremental unique qualified branches per upstream request, independently judged top-five relevance, exact branch precision, successful handoffs and time to visible results. Use survey evidence only for experiment order. Do not assign missing rates zero or apply universal fixed weights. Promote after paired quality, cost and safety gates. Record the winning policy revision and disable switch. No automatic promotion from observed traffic.

Compare no cache, live optimization, integrated only and two-layer reuse. Start with 10/30/50/all and refresh intervals of 1/3/6 hours on synthetic fixtures only. Production TTLs require field-specific rights and staleness measurements. Maintain separate logical source slots. Use ephemeral live results where storage is prohibited or adds no value. Never drop a source for that reason. Measure bytes separately for text, one licensed thumbnail per card, comparison and pagination. Keep the public install free of restaurant databases, manual synchronization and service credentials.
