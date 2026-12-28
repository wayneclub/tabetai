# V2.1 discovery across all eligible platforms

Design decision for general recommendations. Search breadth and live freshness are independent. Account for every applicable, approved discovery provider on every general search. Reuse a qualifying snapshot or schedule a bounded read for each. Finding five good restaurants never closes discovery early. Defer optional enrichment, not independent discovery. This is a proposal. Production admission, data retention and rollout remain separate decisions.

## What the diner experiences

For “Ginza sushi tonight for two”, resolve Ginza and its local date once. Return up to five different qualified branches, each with an evidenced reason, price basis if known and one optional licensed thumbnail. Never imply that dinner availability was verified from a directory. If exact seats are requested, count only freshly verified matching offers. If fewer than five qualify, show fewer and explain why. Never fill with an allergy unknown, a different cuisine or a nearby time as an exact match.

No platform menu or extra user turn for a clear request. If coverage is incomplete or stale, add one short sentence such as “Five of seven sources were current. One used older information and one timed out.” Show details on request. Keep matching branch IDs for comparison, selection and next results. Do not reorder a delivered list when late data arrives. Ask for clarification only when uncertainty affects the answer or an action.

## Who participates

Freeze a plan before reads using the destination, city, task, approved grants, channel capabilities, scope and policy revision. Each platform has one discovery slot, even when multiple channels, queries or pages are needed. Choose permitted substitutes within the slot only when the grant allows it. A denied channel cannot be bypassed. Count a syndicated directory once under the configured canonical source. Keep channel attempts separately for cost and diagnostics. Preserve policy exclusions in the reviewed matrix so a temporary outage cannot be hidden by editing the denominator. Alert on changes in eligible counts, page caps or exclusion rates.

| Mode | Required work |
|---|---|
| General or broad recommendation | All approved discovery slots, with lawful reusable data or bounded live reads. |
| Explicitly fresh across platforms | Same breadth, skip snapshots. A timeout cannot silently fall back to old data. |
| Explicit single source | Only the specified provider, no shared snapshot or automatic second source. |
| Single venue | Resolve aliases and branch evidence, then fetch needed facts. No area-wide pool build. |
| Compare or next | Reuse pinned eligible branches, filter seen IDs, recheck rights, fill gaps if needed. |
| Exact availability or transaction | Private live checks against the verified branch, instant, party, terms and offer. Never cache inventory across users. |

Provider presence alone does not make it a discovery provider. A channel must be capable of introducing independent branches for this query. On 7f16a9a the JP discovery route names Tabelog, TableCheck, Ikyu, Hot Pepper and OMAKASE, subject to eligibility. US discovery names Google Maps. US OpenTable, Yelp and Resy partner lookups can describe a known venue. That behavior cannot demonstrate four-source discovery. Other markets inherit Maps unless overridden. The [market evidence](../integrations/v21-market-evidence.md) lists candidates for admission tests, not granted rights. To widen the US pilot, test each provider's independent city and cuisine recall, direct read permission, channel availability and unique branch yield before adding a discovery slot.

## Coverage contract

Let E be the frozen set of eligible discovery providers. Exclude genuinely unsupported operations, out-of-scope markets and sources without initial read permission. Record exclusions and the configured candidate count separately. Never remove a planned provider from E because it is slow, unavailable, rate limited, becomes revoked or lacks a reusable snapshot. A live-only grant still participates via private ephemeral reads if mixing is allowed. If mixing is prohibited, keep results separate or exclude from the mixed task with a reason.

Before execution bind each slot to a documented query, boundary, page/depth budget and required subqueries. Record page cap and truncation. Complete means this scope finished, never exhaustive catalog coverage. If more results exist beyond a planned cap, disclose bounded depth. Cutting the plan short counts as partial. Validate that the requested scope was actually applied. No matching results after personal filters does not prove a source was empty.

| Terminal state | Current | Usable | Meaning |
|---|---|---|---|
| hit, live | yes | yes | Complete for planned depth with current permitted data. |
| empty | yes | yes | Explicit, successful, current empty result for that scope. No branch contribution. |
| partial | no | yes | At least one qualifying page was read but planned work did not finish. |
| stale | no | yes | Authorized pre-stop data reused after refresh time. |
| late, failed, paused, refused, unavailable, revoked, missing | no | no | No usable contribution by the deadline. Keep reason and attempt timing. |

Report current coverage and usable coverage as their respective counts over E. If E is empty, both are unavailable. With one slot say “one source”, even at 100%. Separately report nonempty providers, verified unique additions, unresolved branches, and provenance in the selected five. Never sum per-provider branch counts as unique venues. Require exactly one final record per slot. Preserve freshness, completeness, cache origin, expiry, refresh outcome, subquery errors and cutoff independently. Stale plus partial counts only once as partial with stale freshness. A successful discovery followed by a failed gallery retains discovery status. Availability has its own denominator.

Example of an internal run summary after slot resolution, outside the shared API. The Worker can only report reusable sources. The host combines its live results and never uploads personal results. Do not extend the closed V2 response schema without negotiation.

~~~json
{"plan_revision":12,"eligible":["A","B","C","D","E","F","G"],"current":5,"usable":6,"slots":{"A":"hit","B":"hit","C":"hit","D":"hit","E":"empty","F":"stale","G":"late"},"exclusions":[{"provider":"H","reason":"enrichment_only"}]}
~~~

## Source updates and integrated views

1. Key each logical slot by market, canonical area and boundary, category, meal, provider, channel and query version. Add locale only if results differ. Keep public population independent of taste, cohort, exact coordinates, account, date, allergies and party size. Use separate source tables and the integrated generation model in [routing](v21-routing.md). An integrated view may be computed on demand. A source without storage rights has no persistent rows or membership derivatives.
2. Resolve all allowed source heads in one bounded read. Recheck policy, dependency revisions and hard stops first. Before refresh_at a complete eligible snapshot is current. At or beyond refresh_at refresh that source only. At or beyond stop_at remove it. Clamp deadlines to the earliest dependency expiry, including grants. A revoked dependency overrides every timer. Short negative caching requires explicit empty evidence and permission. Never cache refusal or parse failure as empty.
3. For seven illustrative slots with five hits, refresh only the other two in parallel. Cold requests schedule every admitted source subject to global, provider and channel limits. Use fair scheduling with a shared monotonic deadline. Reserve time for qualification and rendering. Unstarted jobs become explicit misses. Do not wait indefinitely, retry around a refusal or mark a cancelled task complete. Honor Retry-After, exponential backoff and jitter for retryable failures. Stale fallback needs independent permission. Never depend on Muse staying alive after return.
4. One trusted publisher acquires a conditional lease per scope with a fencing epoch. Other readers use eligible data, wait within budget or mark incomplete. Never multiply identical refreshes per caller. Stage pages privately, validate expected scope, source, lineage, member identities and positions against a reviewed immutable manifest. Reject equal-count substitutions, unapproved membership and illegal state transitions. A failed or truncated refresh must not displace a still-valid complete snapshot. A verified empty replacement must suppress the old population.
5. Atomically publish only if policy, ownership, lease, expected generation and every input revision still match. Keep the previous view on abort. A source update invalidates only dependent integrated views. Rebuild from permitted source generations or merge at read time. Keep an input generation vector for diagnostics, cursors and invalidation. Never refresh unrelated providers just because the integrated view expired.
6. On a move, split, proof withdrawal or grant loss, block dependent reads before purge. Remove only unsupported fields and memberships, retain a branch with independent surviving proof, recheck location and re-rank. Revalidate on hydration, cursor, conditional response, cache hit and restore. A blocked generation cannot reactivate. Restore by publishing a newly checked generation. If revocation state is uncertain, omit restricted data. Personal follow-ups retain the displayed selection mapping and must ask again if identity changed.
7. Tune refresh by observed change rate, popularity, unique yield and cost within rights. Compare 1/3/6-hour synthetic schedules. No blanket production TTL. Record coalesced refreshes, stale and hard misses, upstream reads including background work, D1 rows and client bytes per successful recommendation. Disable a failed layer without dropping the source from coverage.

## Ranking diverse branches

- Merge verified listings before truncation. Keep unlinked listings independently eligible. Preserve source evidence without awarding duplicate votes. Do not discard a strong single-source venue, an unrated venue, or a row with missing cuisine metadata solely because of source. Verify missing evidence for hard constraints or withhold. No restaurant can satisfy a hard condition through another branch.
- Start from the existing domain/discovery_rank.py reputation and diversify functions. Compare ratings on their own scale, keep reliability and sample counts, and respect strict ranking tiers. Do not concatenate lists in response order. Ensure every source has an opportunity before global pruning. Preserve unique additions when paging. A provider with no relevant candidates gets no guaranteed place.
- Within the best eligible tier, compare base utility against a bounded repeat penalty for reliable evidence of repeated chain, style, price band and neighborhood. Prioritize distinct branches with comparable fit. Suppress variation on dimensions fixed by the diner. Unknown labels get no novelty bonus. A source is not a dining style. Test replacing versus retaining the existing source/cuisine penalties, never stack both without measurement. Resolve ties by stable branch ID. Allow all five from one provider when best.
- Keep the best qualified result first. When a feature is unavailable for many candidates, omit that feature for the whole comparison and report missingness. Revalidate finalists and refill within the deadline from the same union. Persist the chosen IDs, generation and order for this private session only. Keep explanations grounded. Never invent a “local favorite” from a country, platform or rating alone.
- Separate retrieval loss from ranking changes. Compare cached and full live replay with identical ranker and inputs. Separately compare diversity variants on the same union using blinded relevance, fill, suitability, chain repetition, style spread among known labels, missing-label rate and single-source inclusion. Report top-five overlap for both. A style count alone cannot justify rollout.

## Release boundary

No public write path, production migration or deployment follows from this design. A broad result can be partial. Never advertise complete multi-platform results when evidence is insufficient. Keep the current ranker unless the [validation plan](../operations/v21-validation.md) passes. Disable optional diversity, integrated reuse, source reuse or individual operations independently while preserving exclusions, revocation and original booking management.
