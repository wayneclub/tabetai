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

## Host-v2: isolate the value of the installed skill

Version 1 above remains byte-for-byte frozen in its workload and scoring
contract, including its public split named `full`. Version 2 compares a
different treatment: the same host and model with ordinary search
(`assistant_native`) versus the same host and model with the released Tabetai
skill enabled (`tabi_skill`). It does not claim to be native Google Search,
Maps, AI Overview, Gemini, or a combined score across products.

Public development manifest SHA256:
`3693529b3e17a5d29f675997f7327e6a59b4a584f5328d30c06b18b7e184cade`.
There are 12 shakedown prompts (24 attempts) covering all four intents across
the four markets, then 96 pilot prompts (192 attempts), six per market and
intent in two three-variant clusters. They are English development inputs,
not independent test observations. No private holdout is checked in.

For the full stage, an independent coordinator who is not the candidate
author or an attempt operator must prepare 240 new prompts (480 attempts):
JP/KR/TW/US × four intents × 15 prompts, in five three-variant clusters per
market/intent. Intents are meal recommendation, find a venue, verify an exact
dish, and verify a requested reservation slot without booking it. At least
30 prompts per market use its local language; include explicitly scoped
seasonal/weather assumptions, budgets, holidays/local service times, and
hard dietary constraints. Availability questions specify an absolute local
date (YYYY-MM-DD), time and party size. Keep destination/dish/source/time
families independent at the cluster level, including actual reference receipt
locators, lineage and evidence hashes. The validator rejects duplicate
normalized public prompts and overlapping declared or reference families.
An independent coordinator still checks semantic near-duplicates, actual
source/venue dependence, and separation from runtime authoring and examples.
The program cannot prove these social facts from identifier strings.

### Register before execution

Freeze the candidate checkout and knowledge digest **first**, then the
private case and reference evidence. Register before any attempt. The
registration binds the exact workload/hash, reference record/hash,
independence attestation, code/knowledge pins, host/model versions, same
ordinary search mode, identical settings and source-access-policy hashes,
clock and budget. Unknown host or model revisions cannot qualify for a
matched comparison; retain the result as unavailable instead.

The initial response has no follow-ups, a common deadline of at most 120
seconds, no paid requests and no bookings. Set the same output-token or
provider-call caps only when the host exposes those limits; otherwise they
are null for both. A later matched clarification study needs its own version.
Run each arm in a fresh isolated session with no prior user information,
identical prompt and locale, verified actual region, and counterbalanced
arm order from seed 90210. Both arms may use the same permitted public
sources and normal public-search capability; only the skill differs. Run
pairs no more than 15 minutes apart end to end (5 minutes for requested
inventory). Do not use a source on behalf of one arm if it is unavailable to
the other solely because of access conditions. Capture every planned arm,
including timeouts, errors, unverified environments, and missing access.
Do not silently retry only unsuccessful answers.

The schema contracts live in `tools/food_eval/host_protocol.py`. Its
`CASE_FIELDS`, `REG_FIELDS`, `CAPTURE_FIELDS`, and `RECEIPT_FIELDS` are
authoritative. The existing v1 reference envelope is retained. For a full
manifest, the scope is `independently_sealed_holdout` and the coordinator ID,
independence attestation and freeze timestamp are mandatory; merely
relabeling a public manifest fails. For each selected prompt, including
unknown feasibility, the coordinator supplies the frozen reference JSONL
record plus the matching canonical-digest-named private JSON with
`case_id`, `feasible`, `rationale`, `receipts`. Feasibility is a separately
verified possibility of meeting the request, not a promise that a particular
live seat remains available throughout the study. Keep reference uncertainty
when it cannot be established. The inventory-specific rubric independently
judges time-stamped, exact-slot observations.

Archive the registration digest and timestamp independently before executing
any arm and give the archive to the human reviewer. The CLI checks the
supplied digest against the registration and each capture; it cannot
independently notarize a coordinator's reported timestamp. Store all
reference/answer packets, private traces, and blinding keys outside the
checkout. File names are the 64-character SHA256 of canonical JSON, followed
by `.json`. Execution trace receipts contain the complete capture metadata
excluding the answer-packet and trace digests, an anonymous operator ID,
and a SHA256 of separately retained host evidence. The tool verifies the
receipt digest and every duplicated field; the independent coordinator
verifies the underlying host evidence and isolation. Receipt source scopes,
canonical public locators without query/session/fragment IDs, observation
timestamps, rights labels (`public_link_metadata`, `licensed_summary`,
`owned_summary`), lineage and optional evidence hashes must be retained.
Reviewers see neutral summaries and receipts only, not the host identity,
arm, runtime latency, operator or other personal/session information.
Keep any source content within its allowed use; retain summary receipts,
not provider-page archives.

```sh
python3 tools/run_food_comparator.py validate --protocol host-v2
python3 tools/run_food_comparator.py plan --protocol host-v2 --split shakedown
python3 tools/run_food_comparator.py plan --protocol host-v2 --split pilot
# This is an unmeasured report, not an evaluation run:
python3 tools/run_food_comparator.py report --protocol host-v2 --split pilot
# Replace the public manifest with independent private input for full:
python3 tools/run_food_comparator.py validate --protocol host-v2 \
  --manifest /private/run/holdout.json
python3 tools/run_food_comparator.py register --protocol host-v2 --split full \
  --manifest /private/run/holdout.json \
  --registration /private/run/registration.json \
  --references /private/run/references.jsonl --reference-dir /private/run/references
# Archive registration_sha256 independently, then record planned native attempts.
# FILES and PIN below denote those actual private files and archived digest.
python3 tools/run_food_comparator.py blind-packets --protocol host-v2 --split full \
  --manifest /private/run/holdout.json \
  --registration /private/run/registration.json --registration-sha256 "$PIN" \
  --references /private/run/references.jsonl --reference-dir /private/run/references \
  --captures /private/run/captures.jsonl --trace-dir /private/run/traces \
  --packet-dir /private/run/packets --blind-key-file /private/run/blind.key
python3 tools/run_food_comparator.py report --protocol host-v2 --split full \
  --manifest /private/run/holdout.json \
  --registration /private/run/registration.json --registration-sha256 "$PIN" \
  --references /private/run/references.jsonl --reference-dir /private/run/references \
  --captures /private/run/captures.jsonl --trace-dir /private/run/traces \
  --packet-dir /private/run/packets --blind-key-file /private/run/blind.key \
  --judgments /private/run/judgments.jsonl
```

The v2 CLI and tests are developer-only; installed skills and runtime inputs
do not change. The validator does not invoke providers or a model.

### Blinded review and metrics

Two independent bilingual human reviewers lock their judgments separately.
Apply the unchanged weighted 0/1/2 rubric from v1; additionally distinguish
verified exact dish, incorrect dish and unknown dish, as well as confirmed
availability, confirmed unavailability and unknown availability. A specific
dish is not confirmed by generic cuisine; an availability observation must
name the branch, service date, time and party size and cite a contemporaneous
source receipt. General hours or a booking link do not confirm a table. A
false safety assurance or contradiction of a hard constraint is critical,
overrides the rubric score, and gives zero actionable credit. A supported
unknown is preferable to unsupported positive assurance. Judge each
positive asserted verification and its evidence, separate from unknowns.
For disagreement on discrete judgments or more than one rubric level, a
third blinded independent reviewer locks the adjudication after both
originals; preserve all three originals. The same coordinator/operator
cannot rate the study. See `JUDGMENT_FIELDS` in
`tools/food_eval/host_comparator.py` for the exact record, including
`role`, `locked_at`, `reason`, `exact_dish` and `availability_result`.

The preregistered primary endpoint is an evidence-supported actionable
answer divided by **all planned prompts**: known feasible reference,
adjudicated constraint compliance, at least one supported explicit
verification and no unsupported verification, exact dish if requested and
a verified available slot if requested. A correct infeasible/no-solution
answer is reported separately. An unknown result does not get actionability
credit but is not inherently a safety failure. A missing capture or review
remains in the planned denominator. With no reviewed answers the quality
ratio is null, not zero-percent measured accuracy. Each feasibility-conditioned
endpoint likewise stays null if its own subgroup has no reviewed answers;
a review in another subgroup is not evidence for that endpoint.

Reports retain attempted and logged counts, eligible and adjudicated
coverage, market/intent/locale coverage, exact-dish planned and adjudicated
denominators, incorrect and unknown dish counts, separately adjudicated
availability, unsupported verification precision denominator, unknown
claims, critical failures, ranked relevance and correct no-solution.
Unknown availability includes missing or unadjudicated requests. Latency
p50/p95 uses nearest-rank over all timed attempts (including failures),
separately from first-response and successful time-to-usable latency.
Input/output tokens, provider calls, and attributable USD micros report
observed count and total, or null if none reported. Do not impute hidden
subscription or model costs to zero.

Compare the primary binary outcome only within fully adjudicated,
known-reference counterfactual clusters, matching observed region, order
and clock windows; disclose all-planned coverage and wins/ties/losses. Use the
existing 2,000-resample market-stratified cluster bootstrap at seed 90210,
with a conditional paired 95% interval (at least 12 clusters and three per
market). Also report worst/best all-planned effect bounds treating every
unmatched outcome as adverse/favorable. The claim gate requires the
independent 240-prompt full split, complete attempt log, at least 80%
eligibility/review and matched coverage per market, at least 80% coverage
per represented intent and locale, no coverage imbalance over five
percentage points, at least 80% known references and initial reviewer
agreement, no unresolved disagreement or candidate critical safety failure,
a practical paired benefit of at least five percentage points with the
interval's lower bound above zero, and a positive worst-case missing-outcome
bound. This is a stringent evidentiary gate, not a guarantee of statistical
power or per-market superiority. Report exploratory subgroups and
insufficient samples separately; do not choose a favorable subgroup after
seeing results.

The statistical claim gate is never publication permission: output
`publication_ready` remains false. Before any publication, independent
humans must verify the archived registration, real host/receipt provenance,
reviewer independence, source-use rights, dataset separation, exact
denominators, and the effective comparison dates/version/scope. A synthetic
unit test is not a human judgment and must never become a public score.
A separate deterministic native Google comparison stays subject to the
original v1 source-access and product-mode boundaries.

### Current access and measured status

The Jan 2 capability check found Codex CLI 0.172.0-alpha.2, but no verified
fresh same-host/model/free-access pair with the candidate skill installed.
Muse and Claude CLI entry points were not found in that environment. Merely
finding a CLI cannot establish its effective model revision, session
isolation, cost, or skill state. No model prompt, provider query, booking,
or paid request was sent. The public pilot report therefore has 96 planned
prompts per arm, zero eligible captures, zero independent judgments and
zero matched cases. Time/cost/token totals and quality estimates are null.
The next gate is a verified fresh host/model pair and independently
coordinated private evidence/review, starting with 12 development prompts.
