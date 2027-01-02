# Prospective food comparator protocol

Status: developer workload and manual capture validator implemented.
Native comparison and independent blinded assessment are not yet conducted.
This plan and P0 synthetic fixtures are not measurements of Tabi versus Google.

## Workload and independence

The frozen manifest under `evals/food/comparator-v1/` contains 348 hypothetical
cases on real named public destinations. Canonical record SHA256:
`bfb8ca84e9c35bfba97295a4b930d334f5032d0904bf454932d11588a4677576`.
Shakedown: 12; pilot: 96 (12 paired clusters per market); full: 240
(30 paired clusters per market), balanced JP/KR/TW/US. City, cluster and prompt
keys do not cross splits. Pairs vary one supplied context parameter: temperature,
rain, seasonal date, meal time, no alcohol, no raw food, allergy, budget,
companions, time limit, distance or explicit craving. No fictional circumstance
is actual weather, menu, or verified availability. English is fixed in this
initial controlled run; a native-language paired study remains a separate gate.

This public prospective schedule is not a sealed holdout. An independent
coordinator must freeze new destination/dish-family/source-family/time blocks
after the candidate code and evidence is frozen. No evaluation inputs,
reference judgments or results go into authoring, runtime, examples or
tuning. No duplicate provider, runtime dependency or new database. The
comparator reuses the P0 canonical hashing, strict records, status and
denominator conventions without changing the existing exact synthetic tests.
Those tests include deliberately wrong choices and false safety claims as
negative controls, not human ratings of the system.

## Manual access and fair comparison

- Pin code, knowledge release, policy, observed region, locale, input and
  observation timing before results. Randomize arm order within market and
  paired cluster via a preregistered seed. Run 12 before 96/240; assess feasibility
  and rater agreement. Compare complete fresh isolated sessions, no personal data.
- Keep Search, Maps, Gemini and AI Overview (only when actually visible in
  ordinary signed-out Search) separate. No substituting agent search tools,
  AI Mode, signed-in personalized results or paid APIs. No bypass, account
  changes, bulk scraping, page archives or bookings. Unknown/blocked access
  stays unavailable; requested market is not proof of actual region.
- Tabi arm labels: legacy, integrated new, and same-code/knowledge
  no-context, no-knowledge, no-profile ablations. Disable solely the indicated
  feature; constraints and eligibility stay enforced. Unimplemented mode is
  unavailable, not another workflow. Use a context-unknown neutral control.
- Native same prompt and locale, record first response and usable-result
  clock. An optional equal follow-up budget (one identical clarification,
  max two minutes) must be preregistered separately; do not mix with initial
  responses. Compare the same verified region within 15 minutes (stricter for
  actual inventory). Never claim availability, hours or safe menu facts from
  generic knowledge. Require both counterfactual halves for paired metrics.
- Capture metadata only; prepare anonymous neutral answer/evidence packets
  privately only when authorized data rights permit. Evidence receipt
  contains publisher, public URL/locator without session parameters, scope,
  timestamps, rights, lineage and hash where permitted. No raw Google content,
  screenshots, review text, account data or private location; only the packet
  digest in JSONL. Do not copy information into runtime knowledge.
- Separately freeze feasibility reference before attempts; unknown allowed.
  Two blinded independent bilingual raters evaluate the same standardized
  representation, not branded UI, timing or source-arm metadata. HMAC IDs
  require private random 32+ byte coordinator key outside the repo. Raters
  never access that key/mapping. Disagreement on critical/actionability/
  counts/relevance, or >1 rubric level, requires separate blinded adjudication;
  preserve locked originals. Current validator leaves discordant packets
  unscored (no adjudicator workflow). No human scoring has occurred yet.

## Developer CLI

```sh
python3 tools/run_food_comparator.py validate
python3 tools/run_food_comparator.py plan --split shakedown
python3 tools/run_food_comparator.py report --split pilot --arms google_search tabi_new
python3 tools/run_food_comparator.py blind-index --split pilot \
  --captures /private/run/captures.jsonl --blind-key-file /private/run/blind.key
python3 tools/run_food_comparator.py report --split pilot \
  --captures /private/run/captures.jsonl --judgments /private/run/judgments.jsonl \
  --references /private/run/references.jsonl --blind-key-file /private/run/blind.key
PYTHONPATH=src:tests:tools python3 -m unittest tests.test_food_comparator tests.test_food_eval
```

Use exact `CAPTURE_FIELDS` from comparator.py with schema 1. Prompt digest is
P0 canonical JSON hash of the frozen string. Keep provider/version, counts,
cost micros and region null if unknown; code SHA is 40 hex and knowledge/
packet SHA256 is 64 hex. Packet digest is private licensed neutral packet,
not raw provider HTML; unavailable/fallback/personalized cannot represent a
native answer. A missing capture stays in the planned denominator.

Reference JSONL has `case_id`, `feasible` Boolean/null,
`reference_sha256`, `frozen_at` offset-aware before capture. Judgment JSONL
has `blind_id`, anonymous `rater_id`, `rubric`, `packet_sha256`, `scores`,
`critical`, `actionable`, `asserted_verified`, `supported_verified`,
`unknown_claims`, `relevance_at_5` (0–2 labels in rank order or null).
Rubric `prospective-blind-food-v1` weights five 0/1/2 dimensions: cuisine/menu
25, preferences/constraints 25, local context 20, evidence/uncertainty 15,
actionability 15. Critical false assurance or hard constraint contradiction
forces zero and no actionable credit. Honest unknown is not safety failure.
No-solution can be correct only against a known infeasibility reference.

Report planned/eligible/judged/actionable coverage (including known feasible
and references unknown), no-solution, claim precision, unknown claims,
relevance@5 (missing slots 0), critical failures and median usable-result
latency, observed calls/cost separately. Paired quality estimates include
only complete counterfactual clusters, matched region/time and ablation pins.
Report pair coverage, wins/ties/losses and conditional 95% market-stratified
cluster bootstrap (2000 resamples, seed 90210, >=12 clusters and >=3 per market).
This CI does not correct selection bias. Claim superiority only after
preregistered practical effect, high and similar coverage, no critical safety
regression, held-out fresh source splits and independent human agreement.
No combined Google/Tabi scores across fundamentally distinct product modes.

## Recorded out-of-plan access check

`access-audit.json` retains the deidentified 2027-01-02 UTC public-entry
diagnostic. Google Search rendered one hypothetical question in a
pre-existing personalized session. Maps and Gemini showed an existing
account control at entry; no subsequent query or prompt. Request locale
en and market JP were explicit, actual region unknown. AI Overview not
separately captured. No saved account details, raw results, screenshots,
authentication changes, booking or paid API. These are **zero eligible
captures, zero independent judgments and zero Tabi comparisons**, not
performance evidence. Next needs clean public browser access and pinned
integrated P2/P4 under the presealed independent workflow.
