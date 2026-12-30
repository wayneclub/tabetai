# Market rating and ranking audit

Measured 2026-12-29 UTC with the direct CLI on 1bef20b plus the rating-origin change and pilot instrumentation. The subsequent 2682421 updated installation documentation and tests. No booking actions, user histories or host selection. Keep the score weights, scales, admission ladder and shipped diversity policy for now.

## Scope

The main sample contains 27 successful searches in 16 cities across 14 markets, 135 cards and 1,158 comparison-row observations. Repeated restaurants can contribute to more than one query. Each query used one page, five cards, no backups and no image embedding. Tokyo means Ginza and Osaka means Umeda. The sample deliberately includes expensive districts and a single cuisine. It cannot estimate national rating distributions, recommendation preferences or booking conversion.

Use `python3 tools/market_pilot.py --paired` with quoted city arguments from the table. Repeat the multi-source cities with `--genre sushi`. The tool reports aggregates to stdout. Respect refusal and cooldown states. The pilot compares alternatives in memory on the same observations without sending extra ranking requests. Network results can change on later runs.

Only one successful observation per city and cuisine enters the tables. The first broad pilot provided Seoul. Later attempts were skipped during Naver cooldown, so Seoul lacks a primary threshold trace and a listing comparison. The other broad results use the instrumented repeat. Two diagnostic probes in Taipei and Tokyo are reported separately.

## Rating provenance and eligibility

The original rating feed determines the percentile, review-count reference and scale. The discovery provider still owns the listing and the shipped diversity penalty. Verified Google place IDs prevent duplicate inline rows. A direct rating supersedes a syndicated copy in the merged venue record. Neither extra booking links nor missing secondary scores add rating votes.

On a separate Taipei run, replaying the same Google feed with the old catalog grouping versus the shared feed changed mean quality by −0.04549 for 10 Maps entries and +0.02400 for 19 inline entries. Maximum absolute differences were 0.10606 and 0.05628. Review volume can also move. This measures sensitivity, not preference.

Of 336 primary rows before the default ladder in 26 instrumented runs, 332 had a rating, 330 reached 3.5 and 246 also had 100 reviews. The review floor accounts for 84 of the 90 rows below the starting requirements. The ladder relaxed in five runs. Bangkok's broad search had 20 rated primary rows, only one passing both starting requirements and five entering the comparison after relaxation to 3.0 and 20. Additional providers are checked against explicit user floors. Applying the initial primary rule uniformly to additional catalogs would suppress most Ikyu and iFoodie observations. Keep explicit floors intact. For the next experiment, vary only the implicit review gate on the same pre-admission rows and track the additional detail requests and the actual replacements.

The counts below describe the last reputation pass per query, including any scores learned from details. Missing scores here do not establish that the platform has no public score. The last column is a counterfactual count passing 3.5 and 100 reviews. Below and above count strict excursions beyond the scale endpoints before clipping. The percentile component can still distinguish clipped scores.

| Catalog | Rows | Rated | Count known | Scaled | Below | Above | Pass both |
|---|---:|---:|---:|---:|---:|---:|---:|
| google_maps | 156 | 152 | 152 | 152 | 14 | 0 | 135 |
| hotpepper | 83 | 1 | 1 | 1 | 0 | 0 | 1 |
| ifoodie | 30 | 27 | 30 | 27 | 2 | 1 | 5 |
| ikyu | 67 | 67 | 67 | 67 | 0 | 10 | 7 |
| inline | 38 | 38 | 38 | 38 | 7 | 0 | 37 |
| kakao | 6 | 6 | 6 | 6 | 1 | 0 | 5 |
| naver | 20 | 20 | 20 | 20 | 0 | 0 | 20 |
| omakase | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| openrice | 29 | 29 | 29 | 29 | 0 | 0 | 29 |
| opentable | 50 | 50 | 50 | 50 | 2 | 1 | 42 |
| resy | 68 | 68 | 68 | 68 | 1 | 26 | 45 |
| tabelog | 75 | 75 | 75 | 75 | 0 | 34 | 75 |
| tablecheck | 78 | 0 | 0 | 0 | 0 | 0 | 0 |
| tripadvisor | 354 | 354 | 354 | 354 | 1 | 61 | 324 |
| wongnai | 11 | 11 | 11 | 11 | 0 | 3 | 7 |
| yelp | 93 | 93 | 93 | 93 | 1 | 10 | 83 |

OMAKASE returned live sushi lists in both districts. Its prefecture-only locations were eligible for matching only. A separate sushi query covering Tokyo prefecture admitted 20 OMAKASE rows, all without ratings. Catchtable was a partner only in Seoul. Five counterpart checks were unverified, so no rating comparison was possible. Hot Pepper was partial for both sushi requests. Osaka OpenTable was empty.

Tabelog exceeded its upper bound in 34/75 observations and Resy in 26/68. Ginza alone had 15/19 above the Tabelog bound in the broad query and 5/19 for sushi. Compare additional districts and price bands before changing any endpoint. The figures are conditional on upstream list order and admission.

## Diversity sensitivity

At listing time, 22 mixed queries had a paired comparison. Disabling diversity changed top-five membership in 18, replacing 25 of 110 slots. Bounded diversity also changed membership in 18, replacing 23 slots. Both retained the first result in every comparison. Average top-five base scores increased by 1.27 and 1.25 points respectively, while both lost six distinct first-cuisine labels summed across queries. A higher base score is expected when its competing penalty is removed. Only style met the bounded evidence threshold on the 11 broad slates. No dimension was active in the 11 sushi slates because style was fixed. The alternative tie key can also affect order.

The final comparison contained exactly five rows on every run. Off reordered 19/27 lists and bounded reordered 18/27. Neither changed first place. Final comparisons alone cannot show whether other restaurants would have been preferable. Listing alternatives did not fetch new details or replace the production selection. Test a larger detail shortlist before considering rollout. Keep listing admission separate from final ordering.

The listing columns count retained members of the shipped top five. The final columns count changed positions. Dashes indicate unavailable traces or single-source routes without a mixed listing sort.

| Market | City | Cuisine | Comparison rows | Actual primary floors | Listing off | Listing bounded | Final off | Final bounded |
|---|---|---|---:|---|---:|---:|---:|---:|
| AU | Sydney | any | 28 | 3.5/100 | 4 | 4 | 4 | 4 |
| AU | Sydney | sushi | 20 | 3.5/100 | 4 | 4 | 0 | 0 |
| CA | Toronto | any | 10 | 3.5/100 | — | — | 2 | 0 |
| CN | Shanghai | any | 10 | 0.0/0 | — | — | 3 | 2 |
| ES | Madrid | any | 10 | 3.5/100 | — | — | 0 | 0 |
| FR | Paris | any | 30 | 3.5/100 | 4 | 4 | 2 | 2 |
| FR | Paris | sushi | 28 | 3.5/100 | 4 | 4 | 0 | 0 |
| GB | London | any | 29 | 3.5/100 | 4 | 4 | 3 | 3 |
| GB | London | sushi | 23 | 3.5/100 | 4 | 4 | 4 | 4 |
| HK | Hong Kong | any | 36 | 3.5/100 | 5 | 5 | 2 | 2 |
| HK | Hong Kong | sushi | 23 | 3.5/100 | 5 | 5 | 2 | 2 |
| IT | Rome | any | 9 | 3.5/100 | — | — | 2 | 2 |
| JP | Osaka | any | 84 | 3.5/100 | 4 | 4 | 0 | 0 |
| JP | Osaka | sushi | 68 | 3.5/100 | 3 | 3 | 2 | 2 |
| JP | Tokyo | any | 103 | 3.5/100 | 3 | 3 | 4 | 4 |
| JP | Tokyo | sushi | 81 | 3.5/100 | 4 | 4 | 3 | 3 |
| KR | Seoul | any | 46 | — | — | — | 0 | 0 |
| SG | Singapore | any | 30 | 0.0/0 | 4 | 4 | 3 | 3 |
| SG | Singapore | sushi | 22 | 3.5/100 | 4 | 4 | 0 | 0 |
| TH | Bangkok | any | 25 | 3.0/20 | 3 | 3 | 2 | 2 |
| TH | Bangkok | sushi | 22 | 3.5/100 | 5 | 5 | 2 | 2 |
| TW | Taipei | any | 69 | 3.5/100 | 4 | 4 | 3 | 3 |
| TW | Taipei | sushi | 49 | 3.5/100 | 4 | 4 | 3 | 3 |
| US | Los Angeles | any | 91 | 3.0/20 | 5 | 5 | 4 | 4 |
| US | Los Angeles | sushi | 59 | 3.5/100 | 4 | 4 | 4 | 4 |
| US | New York | any | 86 | 3.5/100 | 2 | 4 | 0 | 0 |
| US | New York | sushi | 67 | 3.4/80 | 2 | 2 | 0 | 0 |

## Isolated policy trials, 2026-12-29 UTC

A second direct CLI pilot started on 2682421 and incorporated 439db76 during the sushi pass, with the local origin fixes and a test-only call to the production greedy sorter with a variable step. Production still uses 6. This experiment did not change production ranking. Upstream added a context bonus disabled for named cuisines and absent date, time and temperature inputs. Comparisons are paired within a query, never between checkouts.

To reproduce a broad search, use `python3 tools/market_pilot.py --trials "New York" Taipei`. For a cuisine run add `--genre sushi`. Each invocation emits one JSON line per city. Use the city keys in the table below. Tokyo means Ginza, Osaka means Umeda and Tokyo prefecture covers the wider Tokyo area so OMAKASE can supply candidates. Respect limits and keep only aggregate evidence. The pilot requests a page of results with five cards, no backups and no embedded photos. It runs alternatives in memory and never fetches extra pages for those alternatives.

- **Primary review floor.** Hold the actual relaxed star cutoff fixed. Cap the effective count threshold at 100, 50, 20 or 0. A live threshold of 20 stays at 20 for the 100 and 50 caps. Restore only rows that failed the count condition. Recompute mixed-list reputation and price references when the pool grows. A single-source list uses its original full reference population. No user-specified floors, budget, diet, time or booking constraints were supplied.
- **Additional catalogs.** They have no implicit count gate today. As a separate stress test, require 20, 50 or 100 observations from these catalogs only, retaining the shipped primary pool and original scores. A missing count cannot pass a positive floor. This measures exclusion risk, including the effect of missing listing data before a detail read.
- **Platform step.** Hold rows, tiers, base scores, cuisine cost (4 per previous selection, capped at 8) and tie breaks fixed. Vary only the platform cost per prior selection, capped at three repetitions. The four settings are 6/18, 3/9, 1/3 and 0/0. The first pick pays no cost by construction. Repeat on the actual detail shortlist separately. No alternative changes which details are requested.
- **Checks.** Compare the replayed baseline against the live listing order before accepting a trial. Check the zero-change control at each stage. Count membership changes by listing URL within each query and export only aggregates. Distinct first genre labels are a coarse proxy, sensitive to spelling and platform taxonomies. Base scores favor the objective that generated them and cannot establish diner satisfaction.

The experiment cannot recover restaurants removed by upstream paging, simulate a different joint star/count relaxation ladder, or verify that hypothetical new picks would survive detail checks. Count rows as repeated observations across queries. The menus, prices and card photos of hypothetical replacements were never compared.

### Primary findings

The main panel has 32 searches in 14 markets, 1,275 admitted listing observations and 160 displayed cards. The 16 open searches and 16 sushi searches have different geography. Seoul ran only once because Naver was limited. The successful Seoul fallback used Kakao and Tripadvisor. One of five Catchtable partner checks supplied a rating after selection. The Tokyo prefecture sushi probe added a second Tokyo geography. No alternate rankings were sent to diners.

| Effective count cap | Additional primary rows | Newly admitted top-five slots | Queries changing membership | First picks changed |
|---|---:|---:|---:|---:|
| 100 (shipped) | 0 | 0 | 0 | 0 |
| 50 | 27 | 4 | 3 | 0 |
| 20 | 43 | 6 | 4 | 1 |
| 0 | 67 | 7 | 5 | 1 |

All membership changes occurred in sushi queries. At 50 the affected cities were Bangkok, Rome and Sydney. A cap of 20 also changed the Toronto leader. Removing the remaining floor admitted 24 more observations than 20 and added just one top-five slot in Madrid. In the 16 broad searches, removing the floor restored 22 rows and changed no membership. A different primary pool changes percentile and review references. Comparing raw point totals across those pools would conflate recalibration and restaurant selection.

Applying a gate to additional catalogs only removed 250, 315 and 395 of 1,206 mixed-list rows at floors of 20, 50 and 100 respectively. These removed 4, 5 and 12 top-five slots. Leave optional catalogs ungated. A 20 floor would have removed every TableCheck, Hot Pepper and OMAKASE listing in this sample, including candidates whose details might have supplied later evidence.

### Isolated platform cost

The mixed panel uses 24 queries and 120 top-five positions. The other eight had only one source and no cross-platform choice. All mixed baselines reproduced the first five in the original order. The final detail-stage rerank had exactly five candidates on each of 32 searches. The 3, 1 and 0 settings reordered 12, 15 and 17 final lists respectively. No final-stage membership comparison was possible.

| Step / cap | Queries changing membership | Replacements | Mean base-point change | Mean catalogs per five | Lists from one catalog | Total distinct genre labels summed per query |
|---|---:|---:|---:|---:|---:|---:|
| 6 / 18 | 0 | 0 | 0 | 2.83 | 0 | 92 |
| 3 / 9 | 8 | 8 | +0.484 | 2.54 | 0 | 90 |
| 1 / 3 | 17 | 20 | +1.103 | 2.25 | 2 | 91 |
| 0 / 0 | 18 | 27 | +1.260 | 2.00 | 4 | 88 |

Treat 3/9 as the conservative pilot if retaining more than one catalog matters. With 1/3 the measured genre count was similar and the base score was higher, with more churn. At zero, the additional gain over 1/3 was 0.157 points, with seven more replacements. Excluding both Bangkok queries still left eight lists with changed membership at 3/9. No ground-truth preference labels are available. Before switching defaults, evaluate changed choices with independent relevance judgments and equal detail coverage. Do not combine a new gate and a new diversity policy in that first comparison.

### Catalog exposure to a count gate

The denominator here precedes the primary gate but follows identity matching and eligibility for extra catalogs. Zero counts include unavailable evidence. Columns show rows retained by the count rule alone. The Naver limit prevented a fresh measurement. In the preceding pilot all 20 Naver rows passed 100, but those aggregates cannot reconstruct a platform-penalty trial.

| Catalog | Rows | At least 20 | At least 50 | At least 100 |
|---|---:|---:|---:|---:|
| google_maps | 211 | 175 | 169 | 152 |
| hotpepper | 104 | 0 | 0 | 0 |
| ifoodie | 30 | 22 | 13 | 5 |
| ikyu | 83 | 78 | 34 | 9 |
| inline | 38 | 38 | 38 | 37 |
| kakao | 6 | 6 | 6 | 5 |
| naver | unavailable | — | — | — |
| omakase | 20 | 0 | 0 | 0 |
| openrice | 40 | 38 | 33 | 29 |
| opentable | 56 | 49 | 48 | 45 |
| resy | 68 | 62 | 57 | 45 |
| tabelog | 100 | 100 | 100 | 95 |
| tablecheck | 96 | 0 | 0 | 0 |
| tripadvisor | 358 | 357 | 353 | 327 |
| wongnai | 39 | 23 | 12 | 7 |
| yelp | 93 | 90 | 88 | 84 |

### Query breakdown

Each review cell shows restored primary rows / newly admitted members of the first five. The last three columns count replacements against the existing platform policy. A dash denotes a single-source list. Seoul has no usable primary rows despite the nominal threshold in the CLI summary.

| Market | City | Cuisine | Effective count floor | Baseline rows | 50 | 20 | 0 | Step 3 | Step 1 | Step 0 |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| AU | Sydney | any | 100 | 30 | 0/0 | 0/0 | 0/0 | 0 | 1 | 1 |
| AU | Sydney | sushi | 100 | 20 | 3/1 | 4/1 | 4/1 | 0 | 1 | 1 |
| CA | Toronto | any | 100 | 10 | 0/0 | 0/0 | 0/0 | — | — | — |
| CA | Toronto | sushi | 100 | 7 | 1/0 | 2/1 | 2/1 | — | — | — |
| CN | Shanghai | any | 0 | 10 | 0/0 | 0/0 | 0/0 | — | — | — |
| CN | Shanghai | sushi | 0 | 10 | 0/0 | 0/0 | 0/0 | — | — | — |
| ES | Madrid | any | 100 | 10 | 0/0 | 0/0 | 0/0 | — | — | — |
| ES | Madrid | sushi | 100 | 6 | 0/0 | 0/0 | 1/1 | — | — | — |
| FR | Paris | any | 100 | 29 | 1/0 | 1/0 | 1/0 | 0 | 0 | 0 |
| FR | Paris | sushi | 100 | 28 | 0/0 | 0/0 | 0/0 | 0 | 0 | 0 |
| GB | London | any | 100 | 29 | 0/0 | 1/0 | 1/0 | 0 | 0 | 1 |
| GB | London | sushi | 100 | 23 | 1/0 | 1/0 | 1/0 | 0 | 1 | 1 |
| HK | Hong Kong | any | 100 | 36 | 2/0 | 3/0 | 3/0 | 0 | 0 | 0 |
| HK | Hong Kong | sushi | 100 | 23 | 2/0 | 6/0 | 8/0 | 0 | 0 | 0 |
| IT | Rome | any | 100 | 9 | 0/0 | 0/0 | 1/0 | — | — | — |
| IT | Rome | sushi | 100 | 7 | 1/1 | 1/1 | 1/1 | — | — | — |
| JP | Osaka | any | 100 | 84 | 0/0 | 0/0 | 0/0 | 1 | 1 | 1 |
| JP | Osaka | sushi | 100 | 67 | 3/0 | 3/0 | 3/0 | 1 | 2 | 2 |
| JP | Tokyo | any | 100 | 103 | 1/0 | 1/0 | 1/0 | 1 | 1 | 2 |
| JP | Tokyo | sushi | 100 | 81 | 1/0 | 1/0 | 1/0 | 0 | 1 | 1 |
| JP | Tokyo prefecture | sushi | 100 | 106 | 0/0 | 0/0 | 0/0 | 1 | 1 | 2 |
| KR | Seoul | any | 100 | 26 | 0/0 | 0/0 | 0/0 | 1 | 2 | 2 |
| SG | Singapore | any | 0 | 30 | 0/0 | 0/0 | 0/0 | 0 | 1 | 1 |
| SG | Singapore | sushi | 100 | 20 | 2/0 | 2/0 | 2/0 | 0 | 1 | 1 |
| TH | Bangkok | any | 20 | 25 | 0/0 | 0/0 | 15/0 | 0 | 1 | 2 |
| TH | Bangkok | sushi | 100 | 22 | 4/2 | 12/3 | 13/3 | 0 | 0 | 0 |
| TW | Taipei | any | 100 | 69 | 0/0 | 0/0 | 0/0 | 0 | 1 | 1 |
| TW | Taipei | sushi | 100 | 49 | 0/0 | 0/0 | 2/0 | 1 | 1 | 1 |
| US | Los Angeles | any | 0 | 95 | 0/0 | 0/0 | 0/0 | 0 | 0 | 0 |
| US | Los Angeles | sushi | 100 | 59 | 4/0 | 4/0 | 4/0 | 0 | 1 | 1 |
| US | New York | any | 100 | 85 | 0/0 | 0/0 | 0/0 | 1 | 1 | 3 |
| US | New York | sushi | 80 | 67 | 1/0 | 1/0 | 3/0 | 1 | 2 | 3 |

### Thailand follow-up, outside the main panel

Three additional searches tested whether the Bangkok sushi observation extended to another cuisine and city. Bangkok pizza admitted four more rows at 50 and changed two members of the first five. At 20 the same two new rows remained, and at zero no more newly admitted rows entered the first five. Varying the platform penalty alone kept all five. Chiang Mai had only Wongnai candidates. The broad query had already relaxed to 80 and restoring as many as 15 rows changed no membership. Sushi had already relaxed to zero, so lower caps were immaterial. None changed the leader.

A targeted Bangkok test at 50 is more defensible than lowering the floor for all of Thailand. Keep the current relaxation path for sparse searches. These follow-ups were selected after inspecting the panel, so report them separately.

## Paired detail-page checks

On 2026-12-29 UTC we followed up on f82318f with the local origin changes and pilot tools. Only `tools/market_pilot.py --detail-trials` expands the first detail batch. Normal recommendations retain the shipped policy. The pilot reads the union of the baseline and trial shortlists once, retaining backups. It then reconstructs the original five and each alternative five separately from the same detail observations. Use the `detail_trials` field for this comparison. The ordinary CLI cards and `final_trials` are from the expanded pool and do not represent either arm.

The step experiment changes only platform diversity from 6/18 to 3/9 at listing and final ordering. In Thailand an independent arm caps the primary review requirement at 50, retaining the original platform step. The review arm uses the expanded listing reputation for its five, while detail prices share the original reference. Measurements exclude replacements missing after filtering or marked as detail failures from the score comparison. Successful detail processing does not certify that every page supplied a price, menu or seats. A missing price field cannot establish affordability. No live booking checks or host UI tests were performed.

The base-score comparison uses the application's score after details, before diversity costs. A different source count is not evidence of a different dining experience. The changed cases were deliberately targeted from the earlier panel, so averages cannot be extrapolated to all queries. Each rerank is a sensitivity check against the current objective. No independent diner judgments were collected.

### Platform step after detail reads

The 20-query panel covers 11 broad searches (Tokyo, Osaka, New York, Los Angeles, Taipei, Singapore, Hong Kong, Bangkok, Sydney, London and Paris), five sushi searches (Bangkok, Taipei, Osaka, New York and Tokyo prefecture) and four pizza searches (Bangkok, Taipei, New York and London). Single-catalog routes cannot discriminate between step sizes. Seoul was left out after repeated Naver limits. Hot Pepper coverage was partial on both Japan sushi requests. Google Maps and OpenTable failed for New York pizza, where the other catalogs still produced five choices.

Every comparison retained five assessable rows per arm. Seven queries each replaced one place. Six others only reordered the same restaurants. Seven were unchanged. No final leader changed. All seven entrants and all seven displaced restaurants reached assessment in matching tiers. Six substitutions increased the base score. The Tokyo broad replacement lost 0.2 points, or 0.04 averaged across five. Across the 20 queries the median change was zero and the mean rose 0.333 points. Omitting the largest gain still left a 0.239-point mean increase. Summed distinct source counts per query fell from 61 to 54 and distinct first genre labels from 80 to 78. These are overlapping, non-random queries.

| Area | Query | Incoming minus outgoing points | Mean change over five |
|---|---|---:|---:|
| Taipei | sushi | +6.9 | +1.38 |
| Osaka | sushi | +10.6 | +2.12 |
| New York | sushi | +7.6 | +1.52 |
| Tokyo prefecture | sushi | +0.5 | +0.10 |
| Ginza | broad | −0.2 | −0.04 |
| Umeda | broad | +3.6 | +0.72 |
| New York | broad | +4.3 | +0.86 |

The 3/9 variant merits a limited preference trial. The data do not demonstrate a general improvement. Keep 6/18 as the default until the changed options have been judged independently of the score used for selection.

### Bangkok review cap after detail reads

Use the repeat sushi probe for the review experiment. The initial sushi probe recorded only whether the evidence tiers matched and did not rebase existing rows to the expanded review pool. The repeat recorded both sides of the comparison and recalculated the reputation term. It is the same scenario, not a second independent success. A newer remote food-name mapping was integrated after collection. No live reruns were made on that mapping.

| Area | Query | Shipped count floor | Changed members | New leader | Mean point change | Food evidence for replacements |
|---|---|---:|---:|---|---:|---|
| Bangkok | sushi | 100 | 2 | yes | +2.54 | Two menu/item matches left. One menu/item and one listing match entered |
| Bangkok | pizza | 100 | 2 | yes | +0.52 | Two listing matches left. One menu/item and one listing match entered |
| Bangkok | noodles | 100 | 0 | no | +0.38 | Same members, different reference distribution |
| Bangkok | broad | 20 | 0 | no | 0 | Already relaxed below 50 |
| Chiang Mai | sushi | 0 | 0 | no | 0 | Single-source control already relaxed to zero |

All four replacements reached assessment and both new leaders were entrants. The assessed price field was absent on all five Thai shortlists in both arms. No conclusion about value for money follows. A new primary candidate can displace a menu-confirmed option before the menu is read. Raising the average score alone is insufficient to justify this trade. Keep automatic relaxation and the current implicit starting floor. If testing further, use the lower floor to find a few extra candidates, compare their menu evidence against the protected baseline options and measure the additional reads and latency before any rollout.

## Protected five with lower-count detail reads

On 2026-12-29 UTC, the working tree based on 0f4b59f ran one broad search per pilot area and one sushi search per area except Seoul and Chiang Mai. The 34 searches covered 14 markets. Chiang Mai had two usable originals and one usable challenger from two attempts. Its 51.655 s wall time and two challenger requests are excluded from paired estimates. Six complete searches had no qualifying alternative (sushi in Paris, Madrid and Shanghai, broad in Rome, Madrid and Toronto).

Run `python3 tools/market_pilot.py --review-probes Bangkok Taipei 'Hong Kong'` and repeat with `--genre sushi` for a subset. Use `--probe-first tabelog` only for separate coverage checks. These options make live requests. The first exploratory run using ordinary shortlist enrichment was discarded. A successful shortlist operation can reuse list facts alone. The probe explicitly requests detail for challengers from ReviewList catalogs and uses the ranking reader for other providers. Baseline restaurants retain their normal enrichment. This asymmetry can favor challengers with newly visible menus.

The experiment protects the first five listing choices. Among remaining rows and primary rows restored at the observed star floor, select up to two distinct URLs with 20–99 reviews by tier and listing score. Restored rows use a recomputed reference pool while original reputation values stay fixed. This isolates additional reads approximately. It does not reproduce a global threshold change. Only assessed challengers with a traced request can compete. Replay the shipped greedy penalties on the same completed five with zero, one or two additions. The first addition is a prefix of the parallel batch. A separate one-addition CLI latency distribution remains unmeasured.

| Cap | Extra candidates | Attributed requests | Searches changing membership | Replacements | New leaders | Better priority tiers | Extra menu/item matches | Median / p90 / max tail (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | 27 | 64 | 6 | 6 | 1 | 3 | 2 | 0 / 2625 / 4267 |
| 2 | 49 | 111 | 6 | 8 | 1 | 3 | 2 | 0 / 3146 / 4267 |

Denominator here is 27 complete searches with options. All 49 options reached assessment with a traced request. Six searches waited over a second in each replay. Tail measures time from the last protected reader completing until all selected readers finish, floored at zero. The nearest-rank p90 is descriptive. Counts trace HTTPConnection.putrequest and Curl.perform in reader work including nested executor jobs. They can miss speculative work, redirects and later card calls. A request does not guarantee every detail field was returned.

Bangkok and Hong Kong sushi gained one menu/item match each, already with the first challenger. Toronto sushi improved its priority tuple without a new menu/item match. Sydney and Rome sushi and Shanghai broad changed membership without a tier gain. No assessed price count gain appeared. Of 11 complete searches restoring at least one primary row, five changed members. Only one of the other 16 changed. This is a post-hoc split confounded by market, cuisine and source. No preference, restaurant quality or booking outcome was observed.

| Discovery source | Extra candidates in 27 comparisons | Additional coverage |
|---|---:|---|
| Google Maps | 15 | Discovery source only. Supplementary Google lookup disabled |
| Ikyu | 11 | No changed set |
| Wongnai, OpenRice | 4 each | Separate pizza runs gained one menu/item match each with the first read, tails 801 and 0 ms. Bangkok noodles did not change |
| iFoodie, Resy, Tripadvisor | 4 each | Seoul relied on a Tripadvisor challenger |
| Yelp | 3 | No changed set |
| OpenTable, Tabelog, inline | 0 | Priority probes read two OpenTable in Tokyo prefecture, two Tabelog in Umeda and one inline alongside iFoodie in Taipei. No replacements. Batch requests 6, 5 and 9 respectively |
| TableCheck, Hot Pepper, OMAKASE | 0 | Remaining rows included 112, 101 and 20 zero or missing counts respectively. Hot Pepper coverage was partial |
| Kakao, Naver | 0 | No qualifying Kakao alternative in Seoul. Naver rate limited |

Catchtable was a partner only. No independent discovery timing is available. These counts are observations, potentially including repeated venues. A zero or missing count never qualified. The six supplemental runs are outside the main estimates.

### Independent CLI timing spot checks

Four sushi queries ran once per arm with whole-process request counters. Sydney and Bangkok ran the normal command first. Taipei and Hong Kong ran the expanded command first. Unit tests ran concurrently. No embedded photos or host generation. The actual CLI can publish a different set than the protected replay. Both network state and list contents can vary between runs.

| Area | Normal → two extras, HTTP attempts | Normal → expanded wall (s) | Wall difference (s) | Within-batch tail (s) |
|---|---|---|---:|---:|
| Sydney | 8 → 12 | 2.768 → 4.011 | +1.243 | 0.429 |
| Taipei | 16 → 26 | 3.395 → 7.227 | +3.832 | 3.305 |
| Bangkok | 9 → 11 | 8.988 → 11.215 | +2.227 | 0.919 |
| Hong Kong | 11 → 15 | 14.657 → 19.777 | +5.120 | 0 |

Zero tail can coincide with a slower search. These single pairs cannot isolate the causal cost. Keep production admission and ranking unchanged. If pursuing a narrower trial, select one previously filtered candidate when the query names a cuisine and original menu evidence is weak. Compare against an equally sized extra read from the ordinary pool, with blinded judgments and a fixed latency budget. A 500 ms cutoff on the first-read replay retains the Hong Kong sushi menu gain and loses the Bangkok one. Cancelling the wait cannot recover requests already sent.

## Conditional single read in Bangkok and Hong Kong

Direct CLI working tree based on 42579e3, 2026-12-29 UTC. Read only. The pilot starts after normal assessment and final ordering, so all of its read time is on the decision path. A protected top five with fewer than three regular menu/item matches qualifies. The threshold of three is exploratory. A disabled matcher, missing five or failed baseline page skips the trial. Keep the observed rating floor for restored primary rows, select one Wongnai or OpenRice listing with 20–99 reviews and retain the ordinary eligibility tiers, deduplication and penalties. No change to the production scoring or ranking path. The trial uses the current local assessor via the Python call frame in an isolated process. Recheck the hook when enrichment changes.

Run `python3 tools/market_pilot.py --conditional --genre sushi Bangkok 'Hong Kong'`. Append uncapped JSON lines to a separate file for each cuisine, then combine them and run `python3 tools/conditional_replay.py input.jsonl > results.csv`. For live checks add `--cap-ms 500`, substituting zero for no extra request. Do not mix capped data into the replay. Elapsed time starts at worker launch. A deadline returns the original ranking and does not cancel work already on the network. Replay assumes outstanding work runs to completion. Its request counts include attributed attempts, not a count of new restaurant pages. The full wall column is the observed uncapped command time, never a simulated end-to-end time.

### Scoring issues reproduced separately

These controlled examples describe possible failures. They do not estimate incidence in real usage.

* In `domain/market_food.py`, `menu_evidence(listing_matcher("sushi", market), {"menu": [{"name": "壽司醋"}]})` returns regular menu evidence in TH and HK. The same happens for steak sauce and pizza dipping sauce under their own queries. A condiment can promote an unrelated place or suppress a useful read. Consider side, option and condiment evidence separately. Preserve genuine dishes with sauces in the name.
* In `domain/discovery_rank.py`, a missing or zero count gets neutral volume, a small nonzero count gets less. Set every rating to the platform scale midpoint (4.30 Wongnai, 4.45 OpenRice), counts to [None, 0, 1, 20, 99, 100, 100, 100, 100, 100, 100, 100] and run reputation and _score with no other preferences. Missing and zero score 52.5, one scores 47.6, twenty scores 49.2 and a hundred scores 52.5. Unknown counts and verified zeros have different semantics.
* The same code takes the upper middle positive count. At the same rating, four rows with 20 and three with 1,000 give the first row 52.5. Adding a fourth 1,000 moves the reference from 20 to 1,000 and drops that row to 47.7. Confidence uses a clipped reference while volume uses the unbounded reference. A conventional median alone would still leave a large shift.
* In `domain/ranking.py`, prices are ranked by strictly cheaper observations. With eight reference prices of 1,000 and the 100-review row above, missing price scores 52.5, 1,000 scores 59.5 and 1,001 scores 45.5. This fixed-reference example exposes a 14-point cliff. Test midranks plus smoothing for tied price bands and sparse lists.
* Primary admission uses the automatic count ladder. Other catalogs only face an explicit user count floor. Hence the extra primary often competes with secondary rows already below 100. Replaying a challenger against frozen originals also uses different reference distributions for newly restored and existing rows. Compare both sides on a shared reference before claiming a scoring benefit.

### Live results

Both cities used sushi, pizza, noodles, ramen, steak, burger, soba and curry. Curry had no active listing matcher in either market. Every other baseline had fewer than three matches, so this trigger saved no work among the 14 evaluable searches. The sufficient-evidence branch has no live example in this sample. Full reads made seven additional HTTP attempts for Wongnai and fourteen for OpenRice. Mean wall time over all eight uncapped runs per city was 9.43 s in Bangkok and 14.93 s in Hong Kong.

| Decision deadline | Finished of 14 | Entered top five | Additional matches TH / HK | Mean decision wait across 14 (ms) | Attributed attempts |
|---|---:|---:|---:|---:|---:|
| No read | 0 | 0 | 0 / 0 | 0 | 0 |
| 500 ms | 0 | 0 | 0 / 0 | 500 | 21 |
| 1,000 ms | 0 | 0 | 0 / 0 | 1,000 | 21 |
| 1,250 ms | 5 | 2 | 1 / 0 | 1,182 | 21 |
| 1,500 ms | 9 | 5 | 2 / 1 | 1,313 | 21 |
| 2,000 ms | 10 | 6 | 2 / 2 | 1,473 | 21 |
| 3,000 ms | 13 | 7 | 2 / 3 | 1,655 | 21 |
| Full | 14 | 8 | 2 / 3 | 1,655 | 21 |

Uncapped regular menu matches rose from 11 to 16 across 70 slots. Both cities gained one each for sushi and pizza, Hong Kong also gained one for ramen. A separate recheck found a unique listing with the same rating and count in each corresponding query and confirmed plausible dish titles in all five cases. This indirect pairing cannot prove identity. No user judgments were collected. Both Bangkok sushi and pizza changed the leader. Bangkok steak and Hong Kong soba admitted listing-level matches without gaining a menu match, reducing total top-five internal points by 10.6 and 17.8 respectively. That alone does not establish poorer results.

Seven zero-match baselines consumed ten attempts for zero additional matches. Seven with one or two matches consumed eleven attempts for all five gains. The split is exploratory and confounded by cuisine. Do not deploy it from this sample. In the ten matcher-active runs with secondary diagnostics enabled (after the first four), 17 of 34 secondary slots had positive counts below 100 and four had unknown or zero counts. One of those ten queries used an 80-review primary floor.

### Separate live sushi commands

| Deadline | Bangkok wall (s) | Hong Kong wall (s) | Additional attempts TH / HK | Additional matches TH / HK |
|---|---:|---:|---:|---:|
| No read | 8.318 | 16.933 | 0 / 0 | 0 / 0 |
| 500 ms | 11.156 | 18.691 | 1 / 2 | 0 / 0 |
| 1,000 ms | 10.166 | 15.550 | 1 / 2 | 0 / 0 |
| 2,000 ms | 11.426 | 16.173 | 1 / 2 | 1 / 0 |

One command per cell, deadlines in opposite order between cities. The uncapped series, some tests and these runs overlapped. There was no host rendering or image embedding. A timeout stops waiting in the ranking function. At 500 ms, the CLI spent a further 1.003 s in Bangkok and 1.136 s in Hong Kong between main returning and the exit callback. This includes worker shutdown. Hong Kong sushi exceeded two seconds live despite an earlier 1.748 s read. Absolute wall differences are noisy and cannot be attributed solely to the worker. Retain the shipped ordering. Prioritize validating evidence, consistent admission and deadline handling before trying a narrower rule on new cities or queries.

## Isolated P0 experiments across markets

Measured 2026-12-29 UTC on the 42579e3 working tree. Use `python3 tools/market_pilot.py --p0 Taipei Bangkok 'Hong Kong'` with the relevant areas and repeat with a genre. This is a live diagnostic subprocess. It runs each intervention separately on one retrieved slate, checks the ordering of the first five against discovery, and sends up to ten distinct listing choices to ordinary ranking enrichment. This stage can reuse list information. A successful assessment does not prove a separate detail fetch. Prices and eligibility tiers use the original search context. The production order and the experiments use the same diversity penalties. No simultaneous change to the three knobs was evaluated.

The principal sample covers broad and sushi queries in Ginza, Umeda, Tokyo prefecture, New York, Los Angeles, Taipei, Bangkok, Hong Kong, London, Sydney, Paris, Singapore, Toronto, Shanghai, Rome and Madrid, broad Seoul, and ramen in the three Japanese areas, Taipei, Bangkok and Hong Kong. Each search is one page, five results, without backups or embedded photos. Overlap across cities, restaurant observations and cuisines is possible. Korea has one query. Catchtable supplied a partner rating in Seoul, outside discovery. It has no independent ranking arm. The sample cannot establish cuisine preferences or conversion.

### Variants

* **zero** sets the volume contribution to zero for explicit zero reviews. Missing counts retain 0.5. **unknown25** additionally assigns 0.25 for missing counts, a loss of 2.5 internal points. Neither changes rating confidence.
* **mid** counts half the equal prices in the cheaper fraction. **smooth** estimates the cheaper fraction at price p as (2 + sum of 1 / (1 + (x / p)^5) over reference prices x) / (4 + reference count). The four neutral pseudo-observations and exponent five are trial parameters. All price arms retain the existing unrated discount and the 14-point price component. No explicit budget was requested.
* **same** applies the observed primary floor to every source. **all50** and **all20** use the lower of that floor and 50 or 20. **known20** uses the same 20 cap but keeps unknown secondary counts and other unknowns already admitted. Zero and missing both pass a zero floor. None of these can recover unknown rows removed upstream. Primary candidates restored at a lower floor have to clear the observed star floor. Where admission changes, reputation is recalculated in the changed pool, while the original price reference stays fixed. This measures the effect of admission including its percentile feedback, without re-running retrieval or the automatic relaxation ladder.

An initial Japan control changed order even without explicit zero rows. An alternative copy had missed evidence learned from detail. The pilot now updates references across arms when a previously unrated place gains rating and count. All nine Japanese runs were replaced. No other market had a changed zero-only control. Rows with a price label were counted separately after the first part of collection, with their own denominator.

### Observed results

All 39 discovery orders reproduced the original five on the observed candidate lists. There were 31 mixed searches and 8 single-source searches across 14 markets and 16 discovery catalogs. The 1,580 admitted observations comprise 997 at 100+ reviews, 263 at 1–99, 314 missing counts and 6 explicit zeros. These are already filtered observations. The same restaurant may recur. Hot Pepper supplied partial results on six Japanese runs. TableCheck was late once in Tokyo prefecture and Resy once in Los Angeles. Empty or cuisine-ineligible catalogs did not contribute to those searches.

| Trial | Searches with replacements / 39 | Total replacements | New leaders / assessed pairs | Net change in sum of distinct catalogs per five | Menu gains / losses |
|---|---:|---:|---:|---:|---:|
| zero | 0 | 0 | 0 / 39 | 0 | 0 / 0 |
| unknown25 | 4 | 4 | 0 / 39 | −2 | 0 / 0 |
| mid | 2 | 2 | 2 / 39 | +1 | 0 / 0 |
| smooth | 2 | 2 | 1 / 39 | +1 | 0 / 0 |
| same | 16 | 28 | 6 / 39 | −7 | 1 / 1 |
| all50 | 15 | 21 | 4 / 38 | −8 | 0 / 1 |
| all20 | 13 | 20 | 2 / 39 | −7 | 0 / 2 |
| known20 | 9 | 14 | 2 / 39 | −2 | 0 / 2 |

Replacements describe the listing five. Leaders and source diversity use the five after assessment. Sixteen queries had an active final menu matcher, fifteen for all50 due to unavailable paired assessment in Bangkok ramen. The 23 others are unobserved on this metric. The common floor gained a menu match for Hong Kong ramen and lost one for Los Angeles sushi. Both 20 variants lost a match in Bangkok sushi and ramen. Japanese menu outcomes are unmeasured by this matcher. Each trial still filled its listing five. No user preference outcome was measured.

**Review volume.** Of 314 missing observations, 305 came from Hot Pepper (161), TableCheck (124) and OMAKASE (20). The remaining nine were Google Maps discovery rows in Shanghai and Singapore. The six explicit zeros all came from Tripadvisor in Taiwan and Thailand and none reached the baseline five. A missing-count deduction halved unknown-count listing slots from eight to four. TableCheck fell from four to one. Keep missing neutral pending validation, track confirmed zeros separately and avoid treating a silent catalog as low quality.

**Price.** Only Japan supplied numeric ranking prices, 533 of 668 admitted observations. Outside Japan none of 912 observations contributed, although 478 of the 732 inspected for separate price labels had a range or band. The scoring path currently reads meal budget fields. The parser handles yen text and numeric lunch lows. A band ID is not a cash amount. Validate each market's currency, per-person semantics, meal and range bounds before enabling new price comparisons.

For each Japanese observation with a price, raise that candidate's price by one yen against its unchanged live reference distribution. The following are unrounded internal component changes before final score rounding. No live prices were modified.

| Price rule | Mean point loss | Maximum | Loss above one point |
|---|---:|---:|---:|
| Shipped | 1.1913 | 4.8462 | 206 / 533 |
| Midrank | 0.7425 | 3.9038 | 92 / 533 |
| Smoothed | 0.0018 | 0.0109 | 0 / 533 |

Smoothing solves the local cliff in this sample. It could also weaken useful price distinctions. Validate that meaningful price differences still affect choices before adopting the parameters. Keep production unchanged.

**Admission.** In Japan the common floor increased Tabelog listing slots from 18 to 26 of 45 while eliminating all six TableCheck and Hot Pepper slots. Ikyu contributed 96 of its 106 rows below 100. This demonstrates how a common count threshold interacts with provider coverage. Do not roll out a uniform count floor. An explicitly requested minimum remains a separate user constraint.

## Local prices and relative price sensitivity

Read-only shadow trials on 2026-12-29 and 2026-12-30 UTC. The first collection used the working tree during global routing integration. The follow-up used e37f19a plus local tool changes. The intervening recommendation refactor means these are paired comparisons within each search, never before/after deployment comparisons. No production ranking change. Use `python3 tools/market_pilot.py --prices --genre sushi Taipei Tokyo` for a live subset. A trial compares the shipped discovery five with a reconstruction before changing prices. At most ten listing choices proceed to the normal assessment step. Some providers reuse listing facts.

### What counts as money

The experiment uses the directory's local currency for 156 markets and records source, market, currency, meal when known, original field, label, type and bounds. No conversion between currencies or countries. A bounded interval contributes its arithmetic midpoint as a proxy for spend. A point amount can represent an average. The observed labels do not establish that every source includes the same service fees, drinks, taxes or meal. Open upper and lower bounds, missing values and conflicting or ambiguous currencies are neutral. Neither an ordinal tier nor a menu item is an amount per guest.

| Provider | Treatment |
|---|---|
| Tabelog, TableCheck, Ikyu, Hot Pepper, OMAKASE | Prefer the requested meal's yen budget. Do not substitute dinner for lunch. General ranges retain unknown meal scope |
| OpenTable | Local per-person band. A lone boundary may have lost an open-ended qualifier and is excluded. An ambiguous dollar sign abroad is insufficient |
| inline, iFoodie | Local Taiwan bounds or average spend. Keep a single known bound open |
| Wongnai, OpenRice | Local restaurant price interval, without extrapolating an open top or bottom band |
| Google Maps | Guest spend text is separate and generally only available after selection. Never backfill the listing comparison with later evidence |
| Tripadvisor, Resy, Yelp | Ordinal labels and range IDs are retained without a cash conversion |
| Naver, Kakao, Catchtable | No comparable spend from menu prices. Catchtable is a partner and its joined text cannot establish a meal-specific listing budget |

### Sampling and controls

The initial 14 markets used 17 broad and 16 sushi searches plus six ramen searches. The sushi follow-up in Taipei, Ginza, Umeda, Tokyo prefecture, New York and Los Angeles superseded the earlier run of the same query. An additional OpenTable listing-only screen used the largest populated place by population from the GeoNamesCache 500-person dataset in each of the other 142 directory markets. One page, up to 20 nearby rows, no booking. Geographic proximity cannot guarantee national identity near borders. This returned 786 rows from 77 cities. Of the 142, 65 returned no rows, 44 had no usable bounded price, 25 had just one distinct eligible midpoint and eight had variation. The last eight were specifically selected for additional multi-source CLI testing. Do not treat them as a random country sample or add the screening rows to the CLI denominator.

The compared rules use **the same normalized reference prices**. Strict uses the share at or above the candidate price, midrank splits ties equally. The smooth advantage for candidate p is (2 + sum of 1 / (1 + (p / x)^k) over reference prices x) / (4 + reference count), for k = 2, 5 or 10. Each applies the original 14-point price weight, including the existing half-credit rule for unrated bargains. Score deltas are rounded to tenths. The shipped control still uses its original fields. A comparison with that control therefore includes the effect of changing which prices qualify.

For each candidate with a usable estimate, change just that estimate to 0.5, 0.8, 1.2 or 1.5 times the original, holding the observed reference distribution (including its original price), all other inputs and diversity penalties fixed. Recompute the initial selection. The same restaurant can contribute more than once and the four perturbations are correlated. A change in the five is an admission effect. A leader change under perturbation is measured at listing time. For the unperturbed formulas final order and leaders are also measured after assessment. Do not interpret either as a user choice.

### Results and decision

All 47 searches reproduced the original shortlist. In the extra eight markets, seven retained price variation on the actual multi-source search. Lima returned a single OpenTable boundary alongside ten missing Google listing prices. The CLI sample contained 2,051 listing observations across 22 markets from 16 discovery providers. Of these, 629 had usable proxies (354 in Japan, 275 elsewhere). The old reference lists contained 529 prices, all in Japan. Strict meal and closed-bound checks reduce Japanese coverage. There were 11 searches without a usable price and 12 with just one distinct price. The remaining 24 searches in 11 markets provided 576 candidates with usable prices. These form the primary sensitivity sample.

Each cell below gives mean internal point change and number of top-five membership changes per 576 single-candidate interventions. Rounding the baseline and revised scores to tenths can change a close tie.

| Rule | Half price | 20% cheaper | 20% more | 50% more |
|---|---:|---:|---:|---:|
| Strict | +2.18 / 29 | +0.65 / 9 | −3.49 / 40 | −3.95 / 41 |
| Midrank | +3.61 / 60 | +2.09 / 33 | −2.05 / 27 | −2.52 / 29 |
| Smooth 2 | +2.07 / 43 | +0.71 / 14 | −0.61 / 5 | −1.33 / 17 |
| Smooth 5 | +2.73 / 51 | +1.10 / 21 | −0.93 / 12 | −1.89 / 23 |
| Smooth 10 | +2.84 / 51 | +1.43 / 27 | −1.28 / 20 | −2.09 / 25 |

Strict gives maximum price credit to every known candidate on a flat distribution. At observed prices it changed the selected set in seven such searches where the other methods made no changes. Among the 24 variable queries, smooth 5 changed 12 sets and six post-assessment leaders relative to the shipped control. The total number of slots with a normalized price fell by six. No net difference appeared in distinct provider counts or menu evidence. Smooth 2 changed ten sets and six leaders. Smooth 10 changed thirteen sets and seven leaders. The strict and midrank versions gained two and one menu matches respectively. These differences include changes in price coverage and the use of listing prices instead of later course data.

Only five variable-price queries had an active menu matcher. The 107 smooth-5 replacements across the four perturbations allowed 81 complete tier comparisons and only 16 with an active menu matcher. All four positive menu deltas came from Hong Kong sushi. They are correlated observations of one query. Spare candidate assessment was added during the pilot and prioritized frequently displaced alternatives. Unassessed replacements do not count as ties. Some listings arrived late, and location selection, repeated venues, time of retrieval and source-specific price availability can bias this sample.

Retain current production behavior. Smooth 5 is a useful candidate for a preference test because the response to moderate differences is smaller than smooth 10 and less muted than smooth 2. No observed ground truth selects a winning exponent. First compare against the same eligible set with price disabled, check how often missing spend displaces a priced venue, and validate open-ended bands separately. A closed-only sample can drop the cheapest and most expensive bands together. Never use a sole price band as evidence of relative affordability.

## One-sided spend and missing price trials

Run `python3 tools/market_pilot.py --bounds Tokyo Singapore London` for a fresh subset.
The pilot checks the original listing order, holds other criteria fixed, and assesses
the union of selected groups (up to ten candidates). No budget was specified.
The control uses normalized smooth 5 with seven neutral points for unresolved amounts.
All arm deltas below use that control. The shipped listing differed from it in ten
searches (14 slots). These experiments do not change production scoring.

The directory check reused 142 archived OpenTable first pages alongside the 14
core markets. Of the 142, 77 returned rows, 25 had open bands and 20 had numeric references too.
For 94 ceilings and 95 floors the mean directional changes were +2.49 and −1.83
points respectively. This screen measures price effects only. Markets overlap
with the expanded live sample and must not be summed with it.

Live replay covered 49 searches in 24 markets with 2,038 candidate observations
from 15 sources. There were 441 ranges, 161 amounts, 126 ceilings, 127 floors,
601 absent prices, 521 ordinal labels and 61 ambiguous prices. OpenTable supplied
230 of 253 open bands. Google Maps supplied 298 of 601 absent prices. OpenRice
failed in all three Hong Kong searches. Prior aggregates cannot reconstruct its
ordering. Some providers returned late or partial results. Partner-only services
have no independent slate. This sample cannot establish effects for every provider.

For the deviation D from seven at the reported endpoint, use max(0,D) for ceilings
and min(0,D) for floors. Only complete amounts and range midpoints serve as references.
With no references all arms stay neutral. Fixed deductions apply only to absent prices.

| Change from control | Searches changing top five | Slots replaced | Assessed leader changes | Absent prices in 245 slots |
|---|---:|---:|---:|---:|
| Control | 0 | 0 | 0 | 101 |
| Disable price | 11 | 15 | 3 | 96 |
| Ceiling only | 2 | 2 | 1 | 100 |
| Floor only | 6 | 7 | 0 | 102 |
| Both directional | 7 | 9 | 2 | 101 |
| Half directional | 3 | 3 | 1 | 102 |
| Treat endpoint as exact | 9 | 11 | 2 | 101 |
| Absent −1 | 2 | 2 | 1 | 99 |
| Absent −2 | 9 | 11 | 1 | 92 |
| Scale known deviations by numeric coverage | 6 | 9 | 1 | 97 |

Only 15 searches had two or more distinct reference amounts, 20 had one and
14 had none. Restricting directional changes to the first group leaves one
replacement for full strength and zero for half strength. No arm changed the
sorted assessment tiers or menu match counts (16 active menu comparisons per arm).
Neither metric measures user preferences.

In 288 complete ranges with censoring diagnostics, hide either end and compare
the component to the full midpoint with the same other references. Mean absolute
errors for neutral, exact endpoint, directional and half directional were
1.65 / 1.45 / 1.29 / 1.47 with only a ceiling and 1.65 / 1.82 / 0.88 / 1.27
with only a floor. The midpoint is a proxy. True open bands can have different
distributions from censored closed ranges.

Separately hide one of 600 numeric prices, excluding it from both reference sets.
Neutral helped 253 observations by 2.74 points on average and hurt 235 by 1.79.
Top-five entries/exits for neutral, −1 and −2 were 17/7, 14/10 and 8/17.
Japan accounted for 382 masks, 15 neutral entries and all ten promotions to first place.
Taiwan had two entries and two exits in 79 masks. The other 139 masks produced
one exit and no entries.
Repeated restaurants and shared searches make these dependent observations.
Of 101 initially absent top-five prices, 38 became ranges after enrichment.
In the subset with reveal diagnostics and usable references, 21 of 24 resolved
prices earned a bonus and three incurred a penalty. Repricing individually cost
one London listing its slot and one Taipei ramen listing its lead. This selected
subset cannot estimate the distribution of all absent prices.

Keep production unchanged. Recover compatible restaurant spend before deciding
on deductions. Retain neutral for unresolved spend and test directional scoring
only with multiple distinct references in a future preference comparison.

## Price reference gates

Run `python3 tools/price_gate_trials.py OUTPUT BOUNDS_JSONL...` on read-only
`market_pilot.py --bounds` observations. The last valid run per market, area
and cuisine wins. Keep a single pool and a single gate decision for all candidates.
N counts eligible listing observations with a normalized amount or midpoint.
D counts distinct values of those amounts. Neither counts independent bills.
No budget was specified. Exclude ambiguous, ordinal and one-sided labels from
references. Count a priced candidate itself as in the original smooth-5 trial.

Each slate already has three exact replays. The control uses smooth 5 on known
prices and neutral open bands. The off arm gives everyone seven price points.
The direction arm also rewards cheap ceilings and penalizes expensive floors.
The numeric gate selects control or off, the bounds gate selects direction or
control, and the joint gate selects direction or off. These choices reproduce
whole-pool switches without additional network requests. They cannot reproduce
a different per-restaurant denominator. All changes are relative to the control.
Missing assessments are excluded from paired counts.

In the separate 142-market archive, only eight OpenTable pages had two distinct
amounts and none had three. Requiring two amounts with N at least 5, 10, 15 or
20 retained 8, 7, 4 or 0 pages. Removing one reference from Doha's 12/1 split
can disable a two-value gate even with N initially 13. Kuala Lumpur's 4/1 split
at N=5 loses eligibility on every deletion at the five-observation threshold.
The largest remaining price deviation erased there was 3.79 points. These are
component diagnostics on archived listings, separate from live ranking outcomes.

The expanded replay combined 49 earlier searches with 15 successful fresh runs
(three repeats) for 61 queries, 31 markets and 2,376 candidate observations.
Tokyo okinawa failed. All 16 direct sources were routed, 15 contributed candidates
and eight supplied numeric references. OpenRice failed again. The live and archive
market union covers 156 directory entries, including empty pages. Targeted sampling
favored two-value cities. Counts below are descriptive, not traffic estimates.

| Joint D / N minimum | Active | Changed sets | Changed listing orders including swaps | Assessed leader changes |
|---|---:|---:|---:|---:|
| 1 / 1 | 46 | 8 | 11 | 3 |
| 2 / 5 | 26 | 2 | 4 | 1 |
| 2 / 10 | 22 | 2 | 4 | 1 |
| 2 / 15 | 19 | 2 | 5 | 2 |
| 2 / 20 | 13 | 4 | 7 | 2 |
| 2 / 30 | 9 | 7 | 10 | 2 |
| 3 / 5 | 17 | 3 | 6 | 2 |
| 5 / 5 | 16 | 3 | 7 | 2 |

No sorted tier differences across 61 pairs or menu-count differences in 18
applicable comparisons. At 2/5 the numeric gate alone reproduces control.
The two replacements come from directional scoring in Taipei sushi and Osaka
tempura, with a leader change in Osaka. Moving to 2/10 disables four searches.
It removes a Kuala Lumpur order change but adds one in Chiang Mai. At 2/15
Prague loses price scoring and changes leader. At 3/5 Guatemala City changes
membership. Only Bangkok broad separates D=3 from D=5 at N=5. No slate had
four distinct values or two distinct values with fewer than five observations.

Keep production unchanged. Use 2/5 as a permissive shadow comparator, not an
estimated optimum. Compare near-threshold results with independent judgments
and measure reference concentration before adopting a hard gate. These results
do not establish user preference, affordability at a stated budget or the
effect of replacing the shipped price formula.

## Reference deletion and concentration

Run `python3 tools/market_pilot.py --stability Taipei Osaka --genre ramen`.
The instrument checks the baseline, keeps the real listing pool, tiers and diversity
logic, and changes only the normalized directional price contribution. For each
numeric donor remove exactly one copy of its value from the references. Freeze
its score in the ranking and measure every other candidate including unchanged
scores. Keep all other prices fixed. An order change includes a replacement.
The test isolates spillover. It does not simulate a restaurant disappearing.

Multiply the smooth-5 directional deviation from seven by each factor below.
N counts numeric observations, D counts distinct amounts and E is the reciprocal
of the sum of squared shares by amount. Set E to one for no observations.

| Arm | Factor |
|---|---|
| Hard | 1 if D ≥ 2 and N ≥ 5, otherwise 0 |
| Smooth | min(1, E − 1) × min(1, N / 10) |
| Concentration only | min(1, E − 1) |
| Simpson | min(1, 2 × (1 − 1/E)) |
| Raw | 1 |
| Off | 0 |

Scores are rounded to one decimal before differencing. More stability alone
cannot establish quality, since turning off the entire term yields zero drift.
The independent output files count deletion events, donor-peer pairs and
searches separately. Donors share a pool and observations are correlated.

On the 142 archived OpenTable pages, 228 deletions yielded 3,681 peer comparisons
using only the price component. Mean absolute changes for hard, smooth,
concentration only, Simpson and raw were 0.0964, 0.0710, 0.0731, 0.0726 and
0.1247. Peaks were 3.8, 0.9, 1.8, 2.4 and 1.4 points. No ranking was inferred
from these partial records. Some markets overlap with the new live trials.

The main live sample had 30 valid searches across 22 markets, 1,282 candidate
observations and 458 donors. Seven searches had no references, seven had one
distinct amount and 16 had more than one. The union with the archive spans all
156 market codes, including empty pages. Of 16 routed sources, 12 contributed
candidates and seven contributed usable numeric amounts. Naver and Wongnai
were limited, two Bangkok attempts skipped on cooldown, OpenRice failed and
Omakase supplied no admitted rows. Do not generalize to unobserved sources.

| Factor | Mean absolute drift across 28,739 pairs | Peak | Pairs ≥1 | Order changes / 458 | Set changes | Leader changes |
|---|---:|---:|---:|---:|---:|---:|
| Hard | 0.04513 | 3.8 | 24 | 15 | 3 | 0 |
| Smooth | 0.04148 | 0.9 | 0 | 11 | 3 | 0 |
| Concentration only | 0.04165 | 1.8 | 4 | 11 | 3 | 0 |
| Simpson | 0.04178 | 2.4 | 4 | 10 | 3 | 0 |
| Raw | 0.04446 | 0.9 | 0 | 11 | 3 | 0 |
| Off | 0 | 0 | 0 | 0 | 0 | 0 |

Kuala Lumpur contributed all 24 hard jumps of at least one point and five
order changes. Excluding it gives mean drift 0.04173 versus 0.04137 and
10 versus 11 order changes for hard versus smooth. Budapest gains one
change with smoothing. Prague's peak rises from 0.2 to 0.4. Only seven
two-value searches were observed and just one had exactly five references.

Before deletions, neither hard nor smooth changed assessed leaders relative to
the normalized control, and the sorted tiers matched across all 30 searches.
Only three had an active menu measure. A separate five-search follow-up
assessed replacement groups for the two arms within the ten-candidate cap.
Both arms produced the same three membership events, one for Taipei ramen
and two for Osaka ramen. Two per arm had paired tiers, both unchanged.
Only Taipei had paired menu evidence, unchanged. The third comparison was
unavailable. These correlated data cannot establish quality gains.

Leave production unchanged. Smooth limits one observed cliff but already
saturated weights do nothing on the rich Japanese and Taiwanese slates.
A useful next test targets independent two-value markets near N=5 and
compares against raw directional scoring as well as the hard gate. Check
both score stability and actual user preferences before changing the formula.

## Price ratios and integrated reliability

Run `python3 tools/market_pilot.py --confidence Taipei Osaka --genre ramen`.
All three arms use the directional treatment of open bands and the centered
smooth-5 price deviation. Raw retains the existing experimental N/(4+N)
shrinkage. Smooth further multiplies by min(1,N/10) × min(1,E−1). For the
integrated trial set G = 1 − sum of squared price shares and replace N/(4+N)
with NG/(4+NG). This heuristic treats repeated price bands as less informative.
The constant four is inherited from the original prior and has not been fitted.

The 33 live slates across 22 markets had 1,240 observations and 469 numeric
references. Of 17 configured sources, 13 contributed candidates and seven
contributed numeric references. Five single-source checks used Kakao in Seoul
and OpenTable and Eatigo in Hong Kong and Bangkok during primary cooldowns.
No Naver, OpenRice or Wongnai observations were obtained. Omakase had no
admitted rows. Eatigo supplied 59 candidates with no usable numeric prices.
Thirteen slates lacked numeric references, four had one distinct price, five
had two and eleven had more. The union with 142 archived pages spans 156
markets including empty results. The archive has price data only.

Within the live pools, naturally occurring ratios 1.2, 1.5 and 2 produced
32, 27 and 57 unordered pairs in 6, 8 and 7 queries respectively, all in
Japan and Taiwan. Standardizing both members as rated, average gaps in the
price term were 1.71, 1.98 and 3.18 points for both raw and smooth and 1.67,
1.95 and 3.14 for integrated. The archive had 63 exact doubles in one market
and no exact 1.2 or 1.5 ratios. Range midpoints are proxies for actual spend.

For each numeric observation multiply and divide by the ratio separately.
Recompute the entire reference pool, including the altered observation.
Hold non-price signals and the candidate pool fixed. No budget was requested.
Cells show mean absolute own score change / top-five membership changes /
listing leader changes in 938 perturbations per ratio per arm.

| Ratio | Raw | Smooth | Integrated |
|---|---|---|---|
| 1.2 | 0.79 / 20 / 14 | 0.69 / 36 / 12 | 0.70 / 36 / 10 |
| 1.5 | 1.61 / 45 / 18 | 1.44 / 58 / 13 | 1.44 / 55 / 12 |
| 2.0 | 2.46 / 77 / 28 | 2.25 / 89 / 23 | 2.24 / 83 / 25 |

There were no reversed own score changes. The 516 perturbations in one-
or two-price pools produced 21, 62 and 60 set changes. Singapore alone
accounts for 48 of each adjusted arm's changes. All eight full references
shared a price. Creating a second band activated previously neutral effects,
including open bands. In all 48 adjusted trials the changed venue retained
its membership while other venues swapped. Removing Singapore leaves 141,
135 and 126 set changes overall. Among slates with at least 80% of references
at one price, 246 shocks yielded 7, 48 and 51 changes. A separate donor
deletion check gave peak peer changes of 0.8, 0.9 and 2.0 points respectively.

For membership changes the pilot reused assessment tiers and menu counts
by unique set per arm, with a ten-candidate selection cap. It did not infer
final leaders from those reused sets. Of 142, 183 and 174 changes, 110, 151
and 143 had paired tiers. Only 38, 38 and 33 had paired menu counts.
All available comparisons were unchanged. Events are correlated, and these
proxies do not identify preferences. Keep production unchanged. Test a
reference distribution independent of the perturbed listing, especially when
only one band is available, before choosing a global concentration factor.

## Price reference policy replay

Run `python3 tools/market_pilot.py --references Singapore Madrid` for a fresh
subset. Hold admission, non-price scores, tiers and diversification constant.
For every eligible amount or midpoint, multiply and divide it by 1.2, 1.5
and 2 separately. Recompute the directional smooth-5 price term in six arms.

* Dynamic updates the reference list with the new amount, including the scored
  venue itself.
* Exclude updates the list, then removes one occurrence of each scored venue's
  own numeric value. A boundary-only venue never contributed a value.
* Fixed freezes the original numeric list including the previous amount for
  the changed venue. This only models a within-query snapshot. It cannot
  establish freshness, stability across searches or real customer utility.

Each has a second arm with integrated reliability NG/(4+NG) in place of
N/(4+N), with G equal to one minus the sum of squared price shares. Recompute
G on the exact references each venue sees. With only one distinct reference,
G is zero. Thus a newly different restaurant can get no price signal when
scored against its peers, even as its new value activates a signal for others.
With raw smooth-5, a self comparison contributes zero centered evidence but
increases the denominator by one. Removing it increases the magnitude for
numeric candidates with nonzero deviations and leaves open bands unchanged.

Report listing changes relative to each arm's own original slate. An indirect
swap is a changed top-five set with unchanged membership for the adjusted venue.
The venue may still change rank. Detail tiers and menu counts are compared by
unique replacement set within each query and arm. Missing groups beyond the
selection cap or unavailable details are unpaired. Never treat them as ties.

The separate archive spans 142 OpenTable pages with 786 observations and 228
numeric references. At least two equal references and no other numeric amount
allowed 642 second-band shocks. Mean absolute peer component shifts for raw
dynamic, exclude and fixed were 0.3895, 0.4055 and 0. With integrated
reliability they were 0.7267, 0.7336 and 0. No ranks were inferred here.
On eight pages with exactly two observed bands, mask one entire band and
restore one real observation from it in each direction. Across 16 scenarios
and 165 peer comparisons, raw mean shifts were 0.381, 0.415 and 0 points.
These are simulated arrivals using observed amounts. No actual time sequence
is available. A frozen distribution ignores the restored reference by design.

The new live sample covered 31 searches in 22 markets, 1,453 admitted rows
and 516 numeric observations. All 17 direct sources were routed, 16 contributed
rows and nine contributed numeric amounts. Omakase had no admitted rows. Some
sources were late or partial. Seven slates lacked references. The union with
the archive covers all 156 directory codes, including empty pages.

Each arm has 3,096 shocks. The five single-band searches (Singapore, Madrid,
London, Paris and Rome) had 36 numeric observations and 216 shocks that created
a second band. Drift is the mean absolute change across all other scores.
Leader and swap counts describe listing orders before detail assessment.

| Arm | Peer drift | Swaps | Indirect | Leader changes | Single-band own absolute change | Single-band peer drift | Single-band swaps | Single-band indirect |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Dynamic | .0365 | 169 | 28 | 52 | 2.785 | .1645 | 12 | 8 |
| Exclude | .0382 | 157 | 12 | 53 | 3.042 | .1721 | 12 | 8 |
| Fixed | 0 | 144 | 0 | 24 | 3.216 | 0 | 3 | 0 |
| Dynamic integrated | .0447 | 244 | 117 | 41 | 1.279 | .3298 | 86 | 84 |
| Exclude integrated | .0467 | 263 | 138 | 51 | 0 | .3322 | 84 | 84 |
| Fixed integrated | 0 | 124 | 0 | 17 | 0 | 0 | 0 | 0 |

Singapore and London account for all 84 indirect single-band swaps under both
dynamic and excluded integrated scoring. Rome accounts for all eight under the
two corresponding raw arms. Zero fixed peer drift follows from the definition.
Freezing a prior amount can compare a restaurant to its own obsolete price.

Across the three raw arms, 49/64, 50/65 and 45/60 distinct replacement groups
had paired tiers. Only 9, 9 and 7 had comparable menu counts. None changed.
Single-band changes had no comparable menu counts. Repeated shocks are
dependent and the observed quality proxies do not establish preference.

Keep production unchanged. Prefer raw fixed references for a within-query
detail-enrichment experiment. Test against genuine later prices, including
missing-to-known transitions and stale observations, before deploying. A
snapshot at listing time cannot prevent changes between independent searches.

## Detail-page spend and display price audit

Run `python3 tools/market_pilot.py --detail-prices Tokyo Taipei Singapore`.
The pilot requests up to ten initial assessments unless the normal plan already
requests more. The comparison keeps only successful, identified items in the
original pool. It replays the same priority and diversity functions against
the same assessed items. The control uses directional smooth-5 listing prices.
The experiment substitutes only numeric detail evidence using the same source,
market and meal normalization. A missing or ambiguous detail field never
clears a usable listing price. Real detail prices are still estimates of spend.

* Fixed holds all listing references, including the old amount.
* Exclude removes one occurrence of the candidate's own old amount for every
  assessed candidate. This also changes the baseline for unchanged numeric rows.
* Rebuild substitutes all available numeric details once and keeps original
  references for the rest of the pool. This can overrepresent selected venues.
* The legacy diagnostic uses the runtime score after the fallback dish fix.
  It is not a before/after estimate for the fix.

The replay includes 39 searches in 28 markets, 1,501 admitted observations and
380 successful assessments. All 18 configured discovery sources were routed.
Omakase had no admitted observations. Hungry Hub was also checked separately
in Singapore and Bangkok. Package and starting prices were not interpreted
as typical spend. Tokyo ramen and Dubai succeeded on retry. There are no
independent detail measurements for every market in the 156-market directory.

There were 101 missing-to-numeric transitions (93 Google Maps, six Tabelog,
two Ikyu), five changed numeric estimates, one open band resolved, 73 unchanged
numeric estimates and 200 details without a usable numeric estimate. The last
group includes listings with existing prices. All arms had 39 paired groups.

| Policy | Searches with score changes | Order changes | Leader changes | Top-five set changes | Peak change on an unchanged price |
|---|---:|---:|---:|---:|---:|
| Fixed | 25 | 19 | 4 | 0 | 0 |
| Exclude | 26 | 19 | 4 | 0 | 0.3 |
| Rebuild | 32 | 26 | 7 | 0 | 2.3 |

For zero, one and two listing references there were 12, three and two queries.
Rebuild changed order in four, two and two respectively. Fixed and exclude
changed order only once in the two-reference group. Rebuild also changed the
leader in Lima and Oslo in these sparse groups. Across all queries the third
additional leader change was Doha. No sorted tier or menu-count change was
observed. Membership did not change and only three queries had an active menu
comparison, so this does not establish improved recommendation quality.
Keep these reference policies experimental.

In production, _assessment_price now prevents a display-only fallback menu
item from supplying the score price when the meal budget is absent. Standard
listing fallback still applies and the displayed dish price remains intact.
Two Tokyo OpenTable observations had previously gained an estimated 6.26 and
2.14 price points under the old fallback. These are reconstructed component
differences before final rounding, not measured rank changes. No coefficients,
eligibility thresholds, diversity penalties or booking behavior were changed.

## Sparse price references and selection bias

Run `python3 tools/market_pilot.py --hybrid Singapore London`. This is an
isolated, read-only pilot. It does not change runtime ranking. Retain the
first ten admitted candidates and draw up to five more without replacement
from the remainder using seed 1763. Request the union for assessment and keep
only successful items. Never let the extra sample compete for a slot. Prices
are numeric, meal-normalized amounts or range midpoints from the same source.
No currency conversion or Google star ratings enter the trial.

All arms rank the same successful initial candidates with the same non-price
evidence, tiers and diversity function. The control uses fixed listing references
with each venue's own price updated from its detail. Full rebuild replaces
observed listing values and adds new amounts. Hybrid freezes the initial pool
at three or more numeric amounts. Below three, keep existing references and
append only newly available numeric amounts. The cutoff is exploratory.

* Cap keeps an added Google reference at unit weight or less so that Google
  cannot exceed half the resulting mass when listings have no Google amounts.
  With no other reference source the new Google weight must be zero.
* No-ref removes Google additions from the reference pool while retaining
  the individual venue's new price. No-Google also discards its own update.
  Compare those arms separately to identify indirect and direct effects.
* First and tail use the same number of successfully assessed venues up to
  five, from the beginning and the random sample respectively. Balanced uses
  both. All three retain the same individual prices for the competing venues.
  Skip empty pairs when estimating sampling bias. These are selected listing
  pools, not random samples of all restaurants. One draw cannot identify a
  market price distribution.

For weighted observations, the deviation from seven is
`14 × sum(w × (1/(1+(p/x)^5) − 0.5))/(4 + sum(w))`. Apply the existing
open-band direction restriction and halve positive deviations for unrated
candidates. Multiplying both the evidence and the effective sample mass by
the weight preserves the original prior. Results compare each eligible
query once per policy pair. No extra detail requests are made per policy.

The live run yielded 47 valid slates in 35 markets (1,676 listing observations,
441 successful head assessments and 150 tail assessments). Three slates recheck
Singapore, Bangkok and Jakarta after Chope was added during collection. They
are repeats, not independent markets. Excluding them leaves the same three
sparse leader changes. All 19 configured discovery sources were attempted,
17 supplied candidates. Chope and Omakase supplied none. Monaco failed and
an extra Chope-only search was empty. The union with the earlier 142-market
inventory spans 156 codes. That archive cannot replay detail selection.

| Listing N | Queries | Successful head | New amounts | From Google | Hybrid order changes vs fixed | Leader changes | Peak absolute delta |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | 23 | 205 | 65 | 65 | 10 | 3 | 4.5 |
| 1 | 4 | 40 | 7 | 7 | 3 | 0 | 2.0 |
| 2 | 1 | 7 | 3 | 3 | 1 | 0 | 2.3 |
| 3 or more | 19 | 189 | 35 | 26 | 0 | 0 | 0 |

Of the 28 sparse queries, 17 had a late OpenTable result and supplied 56
of the 75 additions. Even the other 11 supplied only Google additions (19).
In 16 zero-reference queries Google became the sole reference source. The
50% cap removed all additions in those cases. Relative to uncapped hybrid,
the cap changed 12 orders and reversed all three leader changes (Madrid,
Lima and Oslo). With no new Google references, additionally suppressing its
own venue updates changed one sparse order and no sparse leader. Across all
47 queries that last comparison changed 11 orders and one leader.

Only 14 sparse queries supported equal-size early versus tail comparisons.
The first 55 venues yielded 11 new amounts (18 Google candidates), compared
with three from 55 tail venues (14 Google candidates). Switching donor groups
changed five orders and one leader. Lima had only one donor candidate per
group. Only Singapore and London had new amounts on both sides, and their
median differences had opposite signs. Combining both groups changed two
orders and no leader versus early alone. There is evidence of unequal
availability, insufficient evidence for a consistent price-level bias.

Full rebuild versus fixed changed 19 orders and five leaders across all queries.
Hybrid changed 14 and three respectively. None of the tested comparisons
changed top-five membership or sorted tiers. Only three non-sparse queries
had active menu counts. Keep runtime scoring unchanged. The cutoff, source
cap and superiority of either leader are unvalidated. Retain missing-source
status for late lists and distinguish a venue's own price from a reference
that can move peers. Collect paired complete-source repeats before deployment.

## Absolute Google reference mass and budget audit

Archived coverage check (47 usable searches in 35 markets). Apply each cap
to the total weight of newly available Google prices per query, spreading
weight evenly. Keep original references and freeze the pool at three or more
listing prices. Counts below are summed across searches, including repeats.

| Initial prices | Queries | With new Google prices | Raw additions | Limit 1 | Limit 2 | Limit 3 | Limit 5 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | 23 | 16 | 65 | 16 | 31 | 42 | 54 |
| 1 | 4 | 3 | 7 | 3 | 6 | 7 | 7 |
| 2 | 1 | 1 | 3 | 1 | 2 | 3 | 3 |

All 75 sparse additions came from Google. In the 16 zero-start searches
with additions, every positive absolute cap leaves 100% of observed reference
weight with Google. A relative 50% ceiling admits none there. The archive
supports exposure calculations only for these new caps.

A separate serial refresh covered 12 cities. OpenTable returned in all 12.
Grab Dine Out failed in Singapore, Kuala Lumpur, Jakarta and Bangkok. Five
queries had frozen pools. The other seven started with 0/1/2 listing prices
in 1/3/3 cases and gained 25 prices, all Google. Hold candidates and their
own detail prices fixed and compare each reference pool to listing-only
references in the same shadow scoring model. Google stars are excluded.

| Pool | Largest absolute score change | Top five order changed | Winner changed | New entrants |
|---|---:|---:|---:|---:|
| Unrestricted sparse additions | 3.7 | 4/7 | 2/7 | 0 |
| Relative 50% | 1.7 | 2/7 | 1/7 | 0 |
| Limit 1 | 1.2 | 3/7 | 2/7 | 0 |
| Limit 2 | 1.9 | 4/7 | 2/7 | 0 |
| Limit 3 | 2.5 | 4/7 | 2/7 | 0 |
| Limit 5 | 3.2 | 4/7 | 2/7 | 0 |

Oslo and Lima changed winners even at limit 1. Priority tiers stayed equal.
No usable menu comparison or human preference labels establish a better
winner. Only Dubai, Mexico City, Lima and Jakarta supported equal-size sparse
head/tail draws (16 venues per side, 3 vs 1 new prices). Dubai alone changed
order, with no winner change. Oslo, Nicosia and Mumbai lack tail observations.
Exclude empty draws from paired statistics. The sample cannot separate
selection effects from provider mix or support a global scoring change.

Keep production weights and ranking rules. Budget eligibility can change
independently. Inline preserves unknown endpoints, and Tabelog and TableCheck
retain overlapping yen ranges. TableCheck shows one-sided prices explicitly
and avoids synthesizing a range from an average and a maximum. The refresh
tests reference sensitivity only and predates these eligibility fixes.
