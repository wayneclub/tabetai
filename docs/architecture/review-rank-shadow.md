# Review rank shadow evaluation

`domain.review_rank_shadow.propose_shadow_order` is an offline proposal,
not a component of production ranking. No live caller, feature flag,
persistent score change, provider request, or storage is introduced.
Unqualified, missing, or unreviewed evidence returns the original
index order and zero absolute offsets. The existing numerical clamp
`review_comparison.shadow_tiebreak` is not an independently sufficient
approval gate; the stronger contract here must precede its use.

## Inputs and outcome gate

Supply an immutable score-ordered baseline slate, an exact venue-local
`as_of` date, `feature`, `enabled=True`, and a reviewed study receipt.
A separate reviewer must inspect the study, confirm independent and
blinded preference adjudication on a held-out dataset, and pin its
SHA-256 digest as `approved_receipt_sha256`. The caller must obtain that
digest from the independent approval, **never** recompute a digest from
untrusted submitted metadata and treat it as approval. The digest
guarantees receipt integrity, not independence.

The receipt schema is exercised in
[`tests/test_review_rank_shadow.py`](../../tests/test_review_rank_shadow.py).
It specifies the exact policy version, feature, frozen baseline revision,
benchmark SHA-256, study ID, reviewed and completed dates, original
review source, market and SHA-256 of the applicability scope (the agreed
market, category and comparison context). The pre-registered policy,
independent blind assessment and actual adjudicated paired preference
outcomes must be documented. At least 30 held-out pairs are required.
Count ties as non-wins: the reported lower 95% gain must be positive and
cannot exceed the Wilson lower endpoint of the win share minus 0.5.
This intentionally excludes detector labels, synthetic controls and
inconclusive improvement. There is no checked-in approved digest or
actual qualifying outcome study.

The evaluated slate has row/detail evidence already in memory, explicit
eligibility and verification, the complete eligibility tier, original
score, feature names from the frozen baseline, baseline revision, study
scope digest and opaque request digest. Its branch keys must be distinct,
its request, feature set and policy revision identical, and it must be
ordered by the existing tier and scalar score. This API rejects slates
with an unverified member rather than guessing the dietary, price,
booking or other eligibility tier. A diversifier that produces a
non-score-ordered slate must be evaluated by a separate replay protocol;
this does not replace its greedy selection or claim equivalent results.

## Proposal

Only one evidence family is eligible per studied policy:

- `trend_90d`: the adjacent incumbent has an observed lower and the
  challenger an observed higher high-rating share on the same verified
  source. Both comparisons use the same complete date windows and all
  existing statistical gates in Review comparison evidence (verified-input boundary).
  A baseline already using a recent-review term does not receive another
  trend contribution. This excludes the current ordinary live baseline.
- `aspect:<topic>`: a single explicit user preference, currently noise,
  service, speed, waiting (`wait`), or portions (`portion`). The existing branch-bound,
  source-local, rights-gated opinion aggregate must be verified by its
  caller. At least 30 sampled texts per venue, existing strong-topic
  evidence, opposite unambiguous directions, matching native source,
  and no duplicate aggregate or contradictory qualifying polarity.
  A baseline already using aspect/opinion/topic scores cannot stack
  the same observation. An opinion of freshness or cleanliness never
  becomes a food-safety fact or a rank proposal.

The two adjacent venues must be eligible in the same **complete** tier
and separated by fewer than two original score points. The challenger may
receive an absolute +2-point offset only in that pair's comparison.
A successful swap consumes both indices, so no venue accumulates
multiple offsets; the output is the explicit shadow index order and
the original slate's parallel absolute offsets. Do not sum offsets,
repeat with an adjusted slate, globally re-sort original scores using
the offsets, or compare across tiers. The only intended output is the
shadow order for a frozen adjacent-pair benchmark.

Rating distributions and calibrated platform disagreement remain
descriptive: neither implies direction of quality, reviewer motive,
authenticity, or a tie-break. One-star votes are not a penalty.

The unit fixtures demonstrate the gate and pure ordering only. They do
not estimate recommendation improvement. To enable any future live
policy would still require a completed independent preference
benchmark, approved applicability scope and separate human review of
a narrowly scoped production change. No such approval or study result
is asserted by these tests.
