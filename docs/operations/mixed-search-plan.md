# Mixed search latency and candidate coverage

**Proposal for Claude implementation.** Inspect the current checkout before coding. The observations below refer to 255010b and the local five-city run. New targets are proposed engineering gates. No new performance result is claimed here.

## Outcome and scope

Make the first five independent restaurants faster to obtain with `recommend --also all`. Explain why Hot Pepper contributed zero cards, repair evidence loss and unfair selection where demonstrated, and retain diversity and relevance. Keep single-provider behavior, explicit filters, next-five exclusions, dated availability, primary failure recovery and Muse selection intact. Keep every valid unmatched shop eligible. A confirmed match can add evidence but never an extra slot. No quotas, turns, seller bonuses, invented ratings or automatic broadening. No Maps lookup on the first-five critical path.

Fetch main before changes. Record base SHA, dirty paths and environment. Preserve concurrent work, especially food knowledge and dietary changes. Run the existing tests first. Work in the shared checkout and keep unrelated files out of the change. No publishing, booking or account actions.

## Baseline evidence and open questions

Local files under `scratch/rank/` include `current/run.py`, `current/*-all.json`, `timings.csv`, `restaurants.csv` and `RESULTS.md`. These ignored artifacts may be absent elsewhere. Use the protocol below to reproduce them. The comparator is the mixed implementation called **current**, not the earlier all-Tabelog run.

| Recorded measure | Mixed baseline |
|---|---:|
| CLI mean / median / nearest-rank p90 in seconds | 4.229 / 4.157 / 4.582 |
| Internal / discovery / ranking and detail means in seconds | 3.438 / 1.934 / 1.389 |
| Tabelog / TableCheck / Ikyu / Hot Pepper cards | 31 / 10 / 9 / 0 |
| Mean distinct primary sources per five / mixed areas | 2.9 / 10 of 10 |
| Tabelog first places / failed enrichment | 10 / 0 |

All ten summaries report Hot Pepper ok. That status can include empty lists and does not prove inclusion by the selection deadline. All 30 `elsewhere` links were TableCheck. Preview takes a prefix and is separate from top-five selection. The historic run overlapped other local activity. Repeat a clean baseline before attributing changes.

- In `application/integration/combined.py`, `OtherSources.arrived` waits for every list or an absolute two-second deadline from launch. Primary work overlaps this window. Discovery includes other costs. Measure actual blocked time, CPU and transport separately. Later pages can publish again.
- In `providers/adapters/hotpepper.py`, broad district queries use the one-page net1 route. `parse_web_search` requires a shop-owned label for `area_genre` and sets rating, reviews and budgets to None. Detail parsing can read aggregateRating. Whether each page actually carries trustworthy values remains unknown.
- `new_places` requires area_genre, suppresses shown URLs and proven duplicates, moves raw scores to source fields and marks secondary rows unrated. `application/recommendation/candidates.py` mix checks meal and cuisine, orders by photo presence and computes reputation before detail reads. Check which later facts actually reach `enrichment.py` and `domain/ranking.py`. Missing ratings receive 0.4 quality and unknown volume 0.5. Secondary recent reviews can be neutral. Missing data alone cannot explain TableCheck winning all ten comparisons.
- Check equal-score ordering in `domain/discovery_rank.py`, registration order, late snapshots, duplicate ownership and competition with the fifth and last shortlisted shops. Confirm which path is active for CLI, Muse and explicit thresholds.

## P0 — Make the loss and delay observable

1. Extend `tools/benchmark_recommendation.py` where compatible, or add a thin mixed runner sharing its measurement helpers. Add opt-in structured tracing with a no-op default. Keep stdout, host payloads and default ranking unchanged. Use monotonic time from one common start and a run ID. Store sanitized traces only under scratch. Exclude credentials, cookies, personal inputs and raw documents.
2. For every source, record queued, request start, first byte if available, parse end, each page published, first usable row, snapshot cutoff, late changes, counts, retries, cache state and terminal status. Distinguish empty, unsupported, failed, refused, paused, late and eligible. Time primary, exclusive wait, dedup CPU, scoring, detail, photo and seat calls, serialization and shutdown. Compare external subprocess wall with internal elapsed. Never sum overlapping spans as elapsed time.
3. For each area and provider, reconcile unique (provider, shop ID or canonical URL) counts through parsed, in snapshot, labeled, unseen, distinct, eligible, shortlisted, detail attempted, usable, final distinct and selected. Give each exit one first reason. Separate merged contributors and links from winning primary sources. Track later pages and replacements without counting a row twice. Log preview separately. Flag missing evidence by field, unknown versus zero, tier, raw score parts, penalties at selection, tie key, rank and stage. Record selector decisions separately from CLI scoring.
4. Deliver a ten-area Hot Pepper loss table with last viable stage, counts and largest loss. For each area inspect the strongest excluded shop against its actual cutoff competitor at that step. If none survived parsing, show a sanitized card and parser outcome or explain absence. Compare with TableCheck. Replay frozen rows with reversed provider order, shuffled arrivals within cutoff, photo ties, and one evidence change at a time using verified values only. Demonstrate causal changes or mark unresolved. Do not tune production using fictional live evidence.

## P1 — Repair only demonstrated causes

### Candidate evidence and fair comparison

- Keep HTML, URL rules and seller-specific semantics in each adapter. Inspect permitted public district and genre pages for labels, rating scales, counts, meal-specific price and photos. Bind evidence to a single shop ID. Test neighboring ads, missing district, duplicated anchors, commas, zero counts, ranges and unrelated structured data. Never copy the query into the restaurant category or treat popularity, reservation counts or satisfaction percentages as star ratings. Keep unsupported fields unknown.
- Reuse the common row contract and `providers/profiles.py` optional scale. Add capability metadata only when multiple adapters need the same decision. Preserve raw value, units, provenance and observation time. A new provider should require an adapter and registry/profile entry, without provider-name branches in search, scheduling or ranking.
- If verified detail evidence is currently ignored, reuse already fetched data for all eligible sources. Recompute reputation consistently on the frozen eligible cohort with updated facts, retaining the original comparison population. Do not compare a detail-only percentile among finalists against a list-wide percentile. Keep scoring pure and explainable. Avoid detail calls for every listing. Consider bounded probes only for near-cutoff uncertainty within existing request and time budgets, with cache reuse and no provider-specific slots.
- If ordering changes tied winners, use relevance and evidence completeness followed by stable venue identity. Neither network completion order nor registry position should decide a tie on an identical snapshot. Keep hard tiers ahead of diversity. Preserve rating shrinkage, logarithmic review volume and diminishing returns unless isolated replay justifies a change. Evaluate preview ordering separately using already ranked unused rows. Never feed the preview cap back into selection.
- Keep branch, telephone, floor and address safeguards. Use the maintained Tabelog address only after identity confirmation and keep conflicting evidence. Never transfer another seller's plan or availability to an unproven shop.

### Latency

- Rank bottlenecks by measured critical-path contribution. First overlap independent primary work with list reads and reuse completed parsing, identity checks and detail requests. Profile the pairwise same_place loop before adding indexes. If needed, cache normalized identity features within the query and verify exact duplicate decisions against exhaustive comparison.
- Replay first-page readiness at 1.0, 1.25, 1.5, 1.75 and 2.0 seconds against the same arrivals. Compare lost eligible rows, winners, quality and slow-source inclusion. Evaluate early completion when all relevant sources have published usable first pages or terminal states. Preserve room for a slower source with credible contenders. Never stop solely because five primary rows exist. Keep an absolute deadline, a single immutable ranking snapshot and deterministic late-result handling. Preserve next-five pagination when earlier pages are exhausted and the separate primary-failure budget.
- Inspect background pagination, executor joins and transport shutdown for the 0.791 s historical mean gap between internal and external timing. Stop unnecessary work cooperatively after the snapshot where safe. Ensure no orphan requests, hidden work after return or lost fallback. Keep existing per-host start gaps, concurrency, robots rules and cooldowns. Stop live probes on 401, 403, 429 or refusal. No retry loops or extra crawling.
- Compare evidence-only, scheduling-only and combined changes on replay. Run only the best passing combination live. Revert individual regressions and retain instrumentation if no combination passes.

## P2 — Verification and promotion

Use sanitized fixtures and fake clocks. Cover fast, slow, empty, late, skipped, unsupported and failed providers, duplicate IDs across sellers, unknown labels, confirmed and uncertain matches, explicit floors, budget, cuisine, dietary exclusions, dated slots, available-only, primary failure, next five and Muse. Add a fifth fictional adapter with and without a scale. Show it can win first place on merit, lose on merit, and cannot displace a better tier. Show five winners from one seller remain possible. Verify identical frozen input gives identical results under registry permutations. Assert request counts and no default trace leakage.

Run focused tests first, then `python3 -m unittest discover -s tests -v` and `git diff --check`. Run the repository privacy checks. Stage and smoke-test a Muse bundle if paths or assets change. Update ranking, integration and performance documentation for shipped behavior. Keep experimental results separate from production guarantees.

### Five-city protocol

| City | Query A | Query B |
|---|---|---|
| Tokyo | 銀座 | 新宿 |
| Osaka | 梅田 | 難波 |
| Kyoto | 祇園四条 | 京都駅 |
| Nagoya | 名古屋駅 | 栄 |
| Fukuoka | 博多駅 | 天神 |

Use separate cold processes, empty per-run caches, the same machine, Python, locale, network and time window, no simultaneous test suites. Use public read-only mode without credentials. For each area run the following with a unique output path.

```sh
PYTHONPATH=src TABETAI_NO_CACHE=1 python3 -m tabetai recommend \
  --area "$area" --also all --limit 5 --backup-limit 0 \
  --search-pages 1 --availability-days 1 --prefetch-limit 0 --out-dir "$out"
```

Verify the module entry point and flags against current help. Use the same entry point for both versions. Preserve a runnable baseline snapshot outside the working tree before edits. Alternate baseline-first and candidate-first across areas in a paired final run, respecting at least the prior three-second gap and any longer provider cooldown. Reuse that baseline for comparison. Avoid duplicate live rounds if access budgets preclude them. In that case disclose the timing mismatch and report exploratory results only. Use offline replay for repeated trials. Do not silently drop failed pairs or substitute cities.

Report ten queries and fifty primary slots per version, not fixed restaurant IDs. Show each area's ordered winners, provider, normalized cuisine, verified venue identity, raw reviews and ratings, missing fields, score, exit reasons, unique venues, repeat rate, provider share by rank, mean sources per five, multi-source areas, concentration (sum of squared shares), eligible-to-win conversions and highest-ranked exclusions. Collapse synonymous cuisine labels, report unknowns separately. Show paired deltas, mean, median and nearest-rank p90 (ninth of ten), request counts and late rates by provider. Distinguish CLI, internal search and host rendering. Ten pairs cannot support a reliable p95 claim.

### Proposed release gates

| Dimension | Pass condition |
|---|---|
| Speed | Mean CLI at least 15% faster than paired baseline, median faster, p90 no worse, at least 7 of 10 faster. Historical reference target about 3.59 s. |
| Diversity | 10/10 mixed areas, mean at least 2.9 sources per five, at least 19/50 secondary winners, no lower normalized cuisine diversity than paired baseline. These are aggregate checks only. |
| Relevance | Five distinct eligible restaurants per area, zero new hard-filter or false-merge failures, no increase in failed detail reads. Review changed winners against excluded peers with the same scoring reference. |
| Hot Pepper | Explain every area with stage counts and evidence. Demonstrate a plausible qualifying fixture can win. Zero live wins is acceptable if no unfair exclusion remains. |
| Cost and safety | No increased total live requests per paired batch or higher per-host concurrency, no new refusal or cooldown violations. |
| Extensibility | Fifth-adapter tests and existing suites pass without seller-specific ranking or coordinator edits. |

If a gate misses, report the tradeoff and keep the last passing default. Do not meet aggregate targets by forcing individual slates. Include a rollback path for each independent change.

## Handoff artifacts

Return a Traditional Chinese summary with root causes ranked by evidence, before/after tables, remaining limits, test results and exact reproduction commands. Save a run manifest, sanitized per-stage JSONL, `hotpepper-funnel.csv`, `restaurants.csv`, `timings.csv` and `RESULTS.md` together under a fresh scratch directory. Include paths, commit IDs, configuration and any concurrent changes. Keep raw captures and credentials out of Git. The final report must distinguish measured gains, inferred causes and unresolved items.
