# Shared menu translation eligibility replay

**Status:** offline developer experiment only. No shared translation endpoint,
D1 table, binding, production client, telemetry or grant change. The measured
inputs are fictional authored fixtures; the replay estimates an optimistic
ceiling conditional on separately approved translations, not actual usage,
model tokens, cost, or server/network performance.

## Run the replay

```sh
python3 tools/benchmark_menu_shared_eligibility.py
python3 tools/run_tests.py test_menu_shared_eligibility.py
```

There is no external input option. The script uses invented `.invalid` branch
URLs and independent temporary local cache profiles. It blocks network access,
uses a fixed clock, and reports only aggregate counts. No provider page, user
cache, production D1 data or model service is read; no original source text,
branch or grant identifier, digest, key or translated result appears in the
report. Temporary data is not retained.

## What is compared

Each cohort contains 80 selected-menu requests: 20 initial requests, 20
same-profile price-only warm repeats and 40 requests from two independent
synthetic cache profiles. The fixture covers JP/US/KR/TW and the five exact
requested locales en, ja, ko, zh-TW and zh-CN. The 0%, 25% and 60% overlap
parameters select respectively 0, 5 or 12 of the 20 synthetic market-language
branch contexts for repetition by both independent profiles. They are design
parameters, not observed residual overlap or customer behavior. Four of the
20 contexts have no synthetic sharing grant. In all contexts, the actual
Food-first, explicit official translation, locale identity, local cache and
per-pass duplicate handling run before any shadow lookup.

Use the existing `_translation_slots`, `_translate_items`, `MenuMuseCache`
and `_translation_answers` contracts. The original text, context and expected
translations are authored fixture values except for a fixed generic known-label
control pinned independently of the current bundled resolver. Explicit official
labels pass through the existing native normalization. A deterministic label
becoming a model-pending item fails the test. The local baseline first collects
all actual pending batches, resolving them against the independent synthetic
oracle. L1 cache writes of those validated local answers are deferred until the
paired projection finishes. The shadow projection then fills only residual
slots at the same initial local state and runs the actual bounded batching code
again. Every localized slot and original field/price must agree between baseline,
projection and the authored oracle. Subsequent local profiles receive only their
own baseline oracle answers, not a persisted shared copy. This keeps local warm
history constant and measures incremental opportunity after L1 rather than
claiming a particular future L2 persistence or request strategy.

A shadow candidate is considered only after a synthetic grant approves the
exact source branch/provider/scope, source and target locales, field and
cross-profile derivative use, with an active time window. The lookup key comes
from the existing `_translation_path` identity (restaurant, provider, exact
original text, field, locales, policy and context), not the run-local response
ID, and is partitioned by the synthetic grant. No denied item reaches the
shadow key builder. The shadow retains candidates only in memory with a bounded
simulated TTL, and a revoked/expired grant identity cannot reactivate. Missing,
unknown, bare source echoes, unresolved or explicitly preserved values are not
shadow candidates. A synthetic same-key semantic conflict is blocked by the
independent oracle, not counted as a hit, and quarantined. This oracle is an
optimistic quality gate; a future production system cannot substitute hash
identity for independent semantic and source-rights review.

The replay includes separate adversarial controls for price-only changes,
branch, market, source scope, service schedule, channel, category, description,
option group, source language and target script, distinct grant partitions,
missing, not-yet-active, expired or revoked grants, wrong provider or scope,
field limits, local/shadow expiry, unresolved and bare-echo answers, and
multi-batch continuation. Controls are not part of the cohort totals. Counts
for denied or unresolved candidates are included in the all-residual denominator
but excluded from the eligible-residual denominator. Percentages with a zero
denominator are null (not applicable).

## Measured local result

In the current isolated offline replay, each cohort
contained 1,280 field occurrences, 720 distinct per-request translation fields,
80 explicit official prefills, 128 same-locale fields, 64 exact known-name
fields, 112 L1 hits, and 336 residual pending IDs. Of those residual IDs, 252
were eligible under the abstract synthetic grants, and 84 were denied before
key construction. All same-profile price-only warm requests had zero residual
work. The synthetic overlap experiment returned:

| Design overlap | All residual hits | Eligible residual hits | Baseline → projected batches | Serialized prompt UTF-8 bytes saved | Original pending text characters saved |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0% | 0/336 (0%) | 0/252 (0%) | 48 → 48 | 0 | 0 |
| 25% | 42/336 (12.50%) | 42/252 (16.67%) | 48 → 42 | 20,606 | 332 |
| 60% | 112/336 (33.33%) | 112/252 (44.44%) | 48 → 32 | 55,002 | 1,306 |

The baseline serialized pending JSON across each cohort is 165,456 UTF-8
bytes (previously 161,232). The extra 4,224 bytes are the nested option locale
policy discriminator: 44 bytes on two option fields in each of 48 batches.
It separates keys previously eligible for an incorrect inherited source
language; the number of fields and batches is unchanged. The projected batch counts include the actual existing field, character
and UTF-8 byte limits, not a deduction from a nominal number of fields. Byte
counts are not model tokens or traffic measurements. Under these particular
fictional cohorts, 0%, 7.5% and 20% of all selected requests avoided at least one
translation batch. The multi-batch control covered 112 eligible fields and
avoided two batches; the semantic-conflict control blocked the single
conflicting identity. These are controlled scenarios, not production rates.

## Authorization and decision gate

The repository's [storage review](../../infra/pool/rights.md) records no
verified cross-user marketplace menu/derived-text rights. Its reviewed
first-party directory scope explicitly excludes menus, prices, photos and
reviews; directory rows in `infra/pool/sources.json` are not menu grants. The
`knowledge/examples/source.json` rights record is explicitly a fictional test
fixture. These records demonstrate no real input approved for the proposed
shared menu-translation use. They are not a legal review of current live terms.
Repository software licensing and a public source URL or digest do not grant
cross-user use of source-derived content. The benchmark does not perform any
actual license review, identify customers, inspect usage logs, or establish real
eligibility. Synthetic grants are an abstract controlled input, not a permission
system or production rights record.

Any later trial requires explicit owner-authorized, field-specific source and
derivative cross-user rights for each verified source, exact locale/scope,
retention/expiry, withdrawal, attribution and approved answer provenance. Deny
before any outgoing lookup, text, source-derived key/hash, HMAC or telemetry
when there is no such grant. A current Food Knowledge lexical identity or a
local model translation is not itself permission or independently approved
translation evidence. Keep private preference, restaurant price, availability
and uncertain safety/dietary statements outside the shared candidates.

A proposed pilot decision threshold is zero wrong or unapproved reuse, at
least 30 distinct real authorized contexts across at least three independently
controlled cache profiles, and either at least 20% reduction among **all**
residual model text IDs or at least 25% of all selected requests saving a
whole model batch, with lookup overhead shown lower than the saved work. A
representative authorized workload is required; copying a fixture into extra
profiles does not establish real prevalence. Compare a bounded, batched local
or network lookup only after approval and actual cost/latency evidence. If the
benefit is confined to common generic terms, maintain the smaller existing
reviewed lexicon instead.

**Decision: hold shared storage.** The high-overlap synthetic ceiling is not a
production justification. No shared D1 schema, deployment, new network request
or real rights approval follows from this experiment.
