# Quality scorecard data contract (schema 1)

This directory describes the public aggregate contract. It contains **no**
approved dataset or publication receipt. The scorecard is intentionally absent
from published site navigation, sitemap, `llms.txt`, and the Pages workflow.

## Local preview

```sh
python3 tools/quality_scorecard.py --output /tmp/tabetai-quality-preview
python3 -m unittest discover -s tests -p test_quality_scorecard.py
# Optional development check: installed Playwright and Chromium required
python3 tools/check_quality_preview_browser.py
```

The default creates six static methodology pages in a new/empty staging
directory, using the shared document chrome, design tokens, and locale
contract. Paths follow About: `/quality/` (Traditional Chinese),
`/quality/zh-cn/`, `/quality/en/`, `/quality/ja/`, `/quality/ko/`,
`/quality/es/`. These pages have no public canonical/alternate metadata,
carry `noindex,nofollow`, add no analytics or preference storage, and
contain no new external scripts. For a local browser preview, the optional
browser check serves those routes plus existing static assets on loopback.

`--aggregate` without `--approval` accepts only `run_kind: synthetic`; sample
counts must be conspicuously labeled synthetic. Test fixtures live in tests,
not under `site/` or in a data file that could be mistaken for results. Do
not use development or test figures in product announcements.

## Aggregate

Use exactly the fields below; unrecognized fields fail validation. JSON
strings that identify a run, model, dataset, profile, or rubric are short
ASCII identifiers, not free-text answers or prompts. The aggregate holds
only approved statistics and public technical metadata. Do not include
individual prompts, answers, account/session identifiers, restaurant IDs,
booking records, payment details, tokens, logs, reviewer identities, private
URLs, or evidence screenshots. Keep raw captures and independent review
receipts outside the repository and web output.

| Field | Type / meaning |
| --- | --- |
| `schema_version` | Integer `1`. |
| `kind` | `public_quality_aggregate`. |
| `run_id` | Unique nonpersonal identifier. |
| `run_kind` | `synthetic` or `observed`. No fixture lane in observed data. |
| `release` | Object: `version` (semver), `sha` (40 lowercase hex commit SHA). |
| `benchmark` | Object: `dataset`, `rubric` (versioned identities); `started_at_utc`, `ended_at_utc`, `expires_at_utc` (ISO UTC timestamps with seconds; start ≤ end < expiry). |
| `sections` | 1–200 unique cohorts, described below. No overlapping aggregate totals. |

Each section has:

- `id`: unique nonpersonal identifier.
- `lane`: `live` (captured field evaluation), `comparator` (same-host paired
  benchmark), `fixture` (offline test), or `knowledge_inventory` (bounded
  source/catalog rows; not correctness or population coverage).
- `arm`: `tabi_skill` or `assistant_native` for comparator; otherwise
  `not_comparison`. Both comparator arms must use a shared report, market,
  request locale, task, unit, budget profile, planned denominator, and
  comparison status. Report both groups without an inferred winner.
- `market`: two uppercase country-code letters, or `MULTI` for the
  explicitly registered multi-market workload; `locale`: one of the six
  supported request languages (`en`, `zh-TW`, `zh-CN`, `ja`, `ko`, `es`),
  or `MULTI` when the registered report measures several request languages.
  Presentation language is independent of the measured request locale.
- `task`: `recommendation`, `exact_dish`, `availability`, `food_knowledge`, or
  `mixed`. `unit`: `queries`, `cases`, or `rows` (inventory only).
- `platform`: actual host/build identifier; `model`: identified model
  identifier or JSON `null` if undisclosed. Do not infer a model from a brand.
- `conditions`: `session` (`fresh`, `personalized`, or `unknown`),
  `tool_profile` and `budget_profile` (versioned condition identifiers or
  `null` when unknown). The source registration defines the profiles and
  actual tool, time, cost, and token budgets.
- `source`: `kind` and `schema_version` pinned by lane, plus
  `report_sha256` and `artifact_sha256` (64 lowercase hexadecimal characters).
  Source pairs: live = `live_evaluation`/1; comparator =
  `same_host_skill_comparator`/2; fixture = `test_fixture`/1; inventory =
  `knowledge_inventory_not_accuracy`/1. The artifact digest is the
  registered workload/capture or catalog DB digest; report digest refers
  to the actual audited machine report. A digest identifies evidence, not
  an endorsement.
- `comparison_status`: `withheld` or `matched_reviewed` for a comparator;
  `not_comparison` otherwise. A failed, empty, personalized, or missing
  comparator gate belongs in the withheld state.
- `counts`: nonnegative integer fields:
  `planned`, `captured`, `eligible`, `judged`, `excluded`, `abstained`,
  `insufficient`, `checked_claims`, `unknown_claims`,
  `exact_dish_planned`, and `exact_dish_judged`.
  Judged ≤ eligible ≤ captured ≤ planned; excluded = captured − eligible.
  Abstained and insufficient count distinct adjudicated outcomes and cannot
  sum above judged. The v2 same-host comparator does not classify these
  query-level outcomes, so source-bound comparator candidates must use JSON
  `null` for both; they render as not measured, never a guessed zero. Exact-dish counts are subsets of the corresponding
  workload counts. Claims are separate units, never substituted for query
  counts. Inventory rows are parsed/categorized rather than judged for
  correctness; use the row count for planned/captured/eligible and do not
  invent adjudication.
- `metrics`: unique objects with `id`, `numerator`, `denominator`, and
  `reason`. Allowed IDs and their denominator count field:

| Metric | Denominator (unit) |
| --- | --- |
| `evidence_actionable_all` | planned (queries) |
| `exact_dish_all` | exact_dish_planned (queries) |
| `verified_claim_precision` | checked_claims (claims; checked assertions include false/unsupported ones) |
| `availability_confirmed` | planned (queries specifically requesting availability) |
| `critical_failures` | planned (queries) |
| `unique_typed`, `ambiguous_typed`, `no_typed_match`, `search_only_without_typed` | planned (bounded source rows) |

A measured integer numerator (including zero) requires a **positive**
matching denominator, relevant judged evidence for quality measures, and
`reason: null`. A missing observation is `numerator: null` and a reason
(`not_measured`, `insufficient_evidence`, `not_applicable`, `withheld`);
its denominator may be the known count (including zero) or `null`. Never
turn a report's placeholder numerator of zero with a null score into a
measured zero. The renderer shows exact fractions and labels, no percentage
of a population, no derived ranking or comparative effect. Expiry is always
shown, including without JavaScript; a dated snapshot cannot be presented
as current after its expiry or for another tested version.

## Existing report sources

The review operator maps **only** an eligible, independently reviewed
bounded summary, never an entire raw report or a draft candidate packet:

- `tools/food_culture_audit.py --learning-report --as-of <UTC>` is a catalog
  inventory. Its `scope: knowledge_inventory_not_accuracy`,
  `runtime.catalog_db_sha256`, and bounded source-row groups
  `runtime.kfpi_exact_typed` / `runtime.curated_exact_typed` describe matching
  to that source, with rows, unique/ambiguous/no typed matches and
  search-only rows. The latter are a subset of no typed matches. They cannot
  be reinterpreted as food culture or nationwide accuracy, sales, demand or
  population coverage. Provisional, candidate, reference-only, reviewed
  claims and search-interest snapshots are separate inventories, not a
  single percentage. Do not copy the private learning section.
- `tools/run_food_comparator.py report --protocol host-v2 --split pilot`
  produces the v2 same-host comparator report. Use the report's registered
  cohort and its two arms, not a hypothetical search, fixture, or unrelated
  platform. `evidence_actionable_all` uses all planned prompts and
  `exact_dish_all` the planned dish-specific subset. `verified_claim_precision`
  uses checked assertion count (not unknown claims). A null ratio in the
  source is a null numerator here. Derive no comparator result from a closed
  `claim_gate`, absent registration, missing independent reviewer or
  unknown resource conditions. Review the paired effect, intervals, evaded
  or incomplete cases, and actual latency/cost/token counts in the
  comparator's own registered method; the public schema does not yet display
  an inferential effect, latency or cost metric. Add a units-aware schema
  revision before introducing those fields. No public superiority claim is
  generated even when the comparison gate passes. A candidate must bind the
  report's exact bytes. The current source validator accepts only the sealed
  full workload and its actual passed machine gate, registered capture/report
  digests, actual measured dates, both arms' counts, and all four currently
  supported comparator quality metrics. Use `MULTI` for multi-market/locale
  overall arms (`task: mixed`), `platform` = host plus host-version, `model`
  = model plus model-version (joined by `+`, nonidentifier characters replaced
  by `-`), `tool_profile` = registered settings SHA-256, and `budget_profile`
  = registration SHA-256. Keep the report's `publication_ready: false`;
  the separate approval still applies.
- CI, parser fixtures, and offline replay are regression evidence, not live
  recommendation/booking success. Their counts are not public quality rates.

The renderer consumes the one reviewed aggregate format; it intentionally
does not import evaluator modules, query a service, run a capture, or
auto-create the aggregate from raw data. For review, supply each exact
machine report as a separate file. Source digests must match all cited
report bytes, with no missing or extra report. The inventory projection
uses `platform: kfpi` (KR) or `platform: curated` plus the market and
requires every typed-match partition. A live evaluation's reviewed
summary must expose `scope: live_evaluation`, `schema_version: 1`,
`release_sha`, `dataset`, `artifact_sha256`, and `sections` keyed by
section ID. Each section must contain the exact projected counts, metrics,
market, locale, task, unit, platform, model, and conditions. Adapt an
existing measured report into that sanitized, independently reviewed
summary; do not invent a report from a candidate packet or a simulation.

## Prepare a publication candidate (explicit release review only)

No public deployment is wired. Do not prepare a candidate until a separate
human independently reviewed the actual captures and confirmed public
aggregate sharing rights. Review the registered population/cohort, sample
accounting, capture fidelity, matched arms, limitations, expiry, and the
private evidence receipts. The review operator creates a separate approval
record binding the exact aggregate bytes and reviewed evidence:

- `schema_version: 1`, `kind: independent_aggregate_review`,
  `scope: public_quality_candidate`,
  `status: reviewed_real_capture_and_public_rights`.
- `aggregate_sha256`: digest of exact aggregate bytes;
  `release_sha`: those results' commit; `dataset`: dataset identifier;
  `report_sha256s`: exact unique list of all cited report digests.
- `evidence_receipt_sha256`, `human_review_receipt_sha256`: two distinct
  digests of privately stored evidence and independent human adjudication
  receipts that the operator actually checked.
- `reviewed_at_utc`: UTC timestamp after capture ends, not future-dated
  or expired; `locales`: all six exact language keys.

This approval record is an operator attestation, **not cryptographic proof
of the reviewer’s identity or correctness**. The validator verifies schema,
byte binding to both receipt files, scope, and timestamps. It cannot verify
that an arbitrary person who authored an approval is authorized, which is
why no automatic publication exists. Do not manufacture approval records or
reuse a receipt for different bytes.

```sh
python3 tools/quality_scorecard.py --output /tmp/tabetai-quality-candidate \
    --aggregate /private/reviewed-aggregate.json \
    --approval /private/approved-quality.json \
    --evidence-receipt /private/capture-receipt \
    --human-review-receipt /private/independent-review-receipt \
    --source-report /private/first-reviewed-machine-report.json
```

Required gates: real observed sample, nonzero judged measurement, separate
evidence and human-review receipt byte matches, valid reviewed date, and
reviewed comparison status plus known fresh session, model, tools, and
resource profile if comparison is included. Repeat `--source-report` for
each additional cited report. Exact report bytes and their supported
aggregate projections must match, and the comparator’s actual machine
claim gate must pass; a manually filled status alone is insufficient. A current dataset with zero
eligible work cannot pass by declaring an approval. A closed comparison
gate cannot be turned into an approved comparison by the renderer.

The command writes only staged localized HTML and a sitemap fragment; no
receipt, raw data, or aggregate source is copied to the public tree. It
rejects the public `site/` tree, its parents or descendants, and nonempty
output directories. After explicit release review, integrate the approved
pages into the existing About/navigation/SEO/sitemap workflow with the
standard site check. Until real eligible measurements exist, keep the page
unlinked and unpublished. Never index the local preview or synthetic data.
