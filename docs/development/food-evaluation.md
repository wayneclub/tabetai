# Food understanding evaluation

This developer-only tool is a fixture and checkpoint runner, not another
restaurant ranking engine or culinary source. The existing runtime retains
its single food database, authoring registry, food commands, and evidence
rules. No new dependency or installed data is introduced.

## P0: reproduce the synthetic baseline

From the checkout:

```sh
python3 tools/run_food_eval.py validate
python3 tools/run_food_eval.py run --out-dir /tmp/food-eval-run
python3 tools/run_food_eval.py run --out-dir /tmp/food-eval-run --resume
python3 tools/run_food_eval.py legacy-smoke
PYTHONPATH=src:tests python3 -m unittest test_food_eval test_food_market_audit
```

Use a fresh output directory outside the checkout. Resume reuses finished
attempts only when the dataset, case/arm plan, checkout commit and evaluator
source hashes match. Each case/arm attempt has an exclusive atomic JSON
checkpoint. An interrupted attempt without a published checkpoint is run again.
A terminal timeout, refusal or error is a result, not a reason to silently retry.
Choose a new run directory for an intentional retest. Reports are generated
from the same checkpoint records without invoking completed arms again.

The sixteen original fictional cases span JP, KR, TW and US. Four practice
cases are separate from the twelve regression cases by cluster and normalized
prompt. The two fixture arms replay authored output records. They contain
correct and incorrect choices, a false safety assertion, and explicit failure
states. These are controls for testing the harness, **not measurements of
Tabi, Muse, Google, a language model or culinary accuracy**. They intentionally
are public, not a sealed holdout. The older smoke command exercises the
existing five-result regex measurement on a synthetic panel; it does not
contact restaurant platforms. Its daily panel, lease IDs and aggregate output
stay untouched.

## Inputs and ownership

The public pack lives in `evals/food/v1/`, outside the authoring registry,
runtime package and installed bundle. The manifest pins the schema, dataset
ID, original-synthetic rights scope, exact file hashes and split hash.
`cases.jsonl` contains only inputs, `gold.jsonl` contains judgments keyed
by case ID, and `answers.jsonl` contains only authored adapter fixtures.
Adapters see a Case, never the gold. Strict fields and exact grid coverage
reject malformed records; source/case families and duplicate prompts may
not cross splits. New real cases require their own licensed evidence manifest
and independently sealed gold, not a new installed corpus.

The runtime's food-records-v2 schema remains the authority for MealContext,
entity, source, and claim records. These public synthetic controls deliberately
do not model restaurant identities or real context records. A future real
adapter must reference and validate the existing structured context and
source records rather than define a parallel ontology. Evidence receipts
for additional observations must record source ID, publisher, URL or locator,
time and scope, rights, evidence lineage, and hash where permitted. They must
not treat a source role as a confidence score. Keep evaluator gold and any
near-duplicate source family out of runtime retrieval examples and the bundle.

## Exact synthetic rubric

All submitted cases count. Statuses distinguish ok, partial, no_solution,
not_available, timeout, refused and error. A valid actionable result requires
a feasible reference case, acceptable decision, no forbidden positive
assertion/choice, and supported verified assertions. Score separately:

- actionable coverage / all planned cases; and / all feasible reference cases;
- correct no-solution / reference cases with no feasible offer;
- verified assertion precision / all explicit verified assertions;
- unknown claims, critical failures, each terminal status;
- each market and intent, plus paired clusters in which every case is correct.

Zero-denominator ratios are null. Unknown assertions are distinct from
positive assertions and may not be counted as verified. A forbidden positive
assertion or choice is a critical failure; it cannot be traded for relevance.
Timing is fixture replay time, not restaurant, host or model latency. The
fixture controls test the scoring path, not the human rubric.

## Future independently judged live evaluation (not implemented)

Use small, separately authorized, matched blocks for ordinary Google Search,
Maps, optional AI Overview and Gemini; keep these comparator arms separate.
Use same-host legacy versus new, as well as knowledge/context/profile ablations,
to isolate the effect of the knowledge change. Do not use a fixture replay as
evidence of native host behavior. Measure complete native host interaction
when available and label unavailable arms honestly. Manual capture adapters
will produce a normalized attempt envelope and evidence receipts, not cache
raw provider pages or store personal memory. Their execution mode, product,
host/model version (or unknown), clock, locale, location and preferences,
code/knowledge hashes, elapsed times, provider counts and attributable cost
must appear in the run plan. The current executable accepts only original
synthetic fixtures and does not implement live/manual capture.

Separate what-to-eat from where-to-get-it, and preregister a blinded,
bilingual human rubric. Proposed weights are cuisine/menu semantics 25,
preferences and constraints 25, local/seasonal/weather context 20, evidence
and uncertainty 15, actionable decision 15. A critical false assurance
fails the case outright. Judge planned coverage, feasible coverage, false
confidence, rank relevance, time to a usable result, and comparison with each
baseline separately. Report ties and paired confidence intervals by case
cluster. A pilot is not a population estimate; the larger held-out study
requires fresh operator/dish-family/time splits, independent raters, and
the same evidence at comparison time. Personal preference examples must be
synthetic; no actual booking, account, personal memory or raw menu archive.

The existing architecture evaluation targets remain applicable. The new
runtime or external comparison gates need measured evidence before they
can be declared passed.
