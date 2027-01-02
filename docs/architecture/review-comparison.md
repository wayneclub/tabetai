# Review comparison evidence

`domain.review_comparison.review_signals(row, info, *, as_of)` describes one
branch, not the trustworthiness of reviewers. Inputs are previously obtained
in-memory evidence. It does not fetch, store, score, train or submit anything.
`as_of` is an exact local calendar date (date object or YYYY-MM-DD). Missing
comparators are explicit, not evidence that a restaurant's reviews are reliable.

## What a caller can show

Each record has `kind`, `basis`, `status`, `reason`, `label`, `sources` and `n`.
Only render a label if status is `observed`. `neutral` means an eligible
comparison did not meet its threshold. `insufficient` means the comparison
cannot be made. Do not paraphrase either as normal, false, manipulated or
certain. Never turn one raw-star difference into an accusation or a penalty.

- `distribution`: reuse the existing [native bucket checks](ranking.md#rating-distribution-evidence).
  Only full buckets; reject a known vote-total mismatch of **any** size for
  this interface. Preserve source, basis, count, low/high/top shares and
  same-bucket probability. Selected excerpts are not a histogram. The labels
  are `distribution_split` and `distribution_concentrated`; describing where
  votes fall is different from inferring why. A one-sided low distribution
  does not trigger the two-tailed rule.
- `platform_difference`: two original feeds for the *same verified branch*;
  matched relative standings, not raw star differences. `sources` and `n`
  are aligned in deterministic source order. Report matched/calibration venue
  counts separately from native vote counts.
- `trend_90d`: `recent_higher`/`recent_lower` compares the share at or above
  80% of the native scale. Counts `n` and `high` are ordered **prior, recent**.
  Show both date ranges and keep comparisons descriptive. A trend is not
  proof of a change in quality; diners or seasons can change.

## Verified input boundary

The anchor is `provider:native_id` from the current listing, not a name, chain,
or nearby coordinate. Reject conflicting detail IDs, markets or branches.
Adapters may supply optional `info["review_comparison"]` evidence **only**
when their actual data establishes each required field. Booleans below are
upstream assertions, not a way to create missing facts. Do not accept them
directly from user input. No provider makes new requests for this contract.

`platforms` has the following shape; executable fixtures are in
[`tests/test_review_comparison.py`](../../tests/test_review_comparison.py).

| Field | Required evidence |
| --- | --- |
| `cohort` | Named market, city, food category, chain stratum (e.g. independent), calendar period YYYY-MM, all known. Same keys/values on each branch observation, including the candidate. |
| `independent_origins_verified`, `representative_matched_sample` | Both true. Preselect a source pair and comparison population before observing candidate scores. Native feeds, not mirrored, syndicated or duplicated versions; no convenience sample presented as a representative cohort. |
| `candidate`, `peers` | Each has a unique canonical `branch`, `verified_branch: true`, `cohort` and exactly two `ratings`. Anchor excluded from peers. Each peer must itself be the same verified branch on both feeds. |
| Each rating | `source` (registered native provider), independent `origin`, native score `method`, registered `maximum`, numerical `rating`, native vote count `n` ≥30, `step` (documented rounding increment; 0 only if exact), and exact `as_of` in the same period, no later than the cutoff. Both method/origin schemas stable throughout. |

At least 200 distinct matched peer venues remain after excluding the target.
A deterministic split by a digest of branch identity fits an empirical rating
distribution per source on one half, keeping the rest for calibration. Ties
take midrank. Source percentiles shrink toward 0.5 with vote count, reusing
the reputation policy's 20–100 bounds on the reference median count. Center
the percentile difference on the training set's paired median. Both the
candidate and all reference ratings span their documented rounding ranges.
Compare the smallest plausible absolute candidate residual against the
largest plausible residuals in the held-out cohort. The finite-sample rank
p-value is (1 + the number of equally/more extreme holdouts)/(1 + holdout
size). Require it to be ≤0.05 **and** the conservative difference to reach
0.20 percentile units. This concerns observed published scores, not the
sampling error of an unknown proprietary estimator. Statistical calibration
is conditional on exchangeability; it is not an observed false-positive
rate, evidence of authenticity or a license to select the most extreme
provider pair afterwards.

`windows` holds `prior` and `recent`, `comparable: true` and
`known_seasonal_or_method_break: false`; absent comparability is unknown.
Use venue-local calendar dates and the 180 **completed** days before
`as_of`, two adjacent non-overlapping 90-day periods, both endpoints inclusive.
Each window declares `branch`, `verified_branch`, `market`, `source`,
`origin`, `maximum`, `method: "all_published_ratings"`, `date_basis:
"published"`, `start`, `end`, `complete: true`, independent
`population_n` and exactly that many `votes` with native `review_id`,
exact `published_at` and `rating`. Without a source-backed complete
denominator do not use recent, translated, featured or truncated snippets
as a census. Require ≥30/window, one method/scale/feed, unique votes and no
cross-window duplicates. Do not use records from sources excluded by the
existing review-mining capability. The change in high-rating share must
reach 15 percentage points and a conservative difference interval must
exclude zero (two 97.5% Wilson intervals with Bonferroni combination,
nominal joint 95% under the independent-vote binomial model). This does
not correct unknown seasonal selection or establish causality. Preserve
only aggregate counts, bounds and date ranges in output; no review IDs or
text escape.

## Default five-mechanism analysis and posting frequency

Publication calls `review_analysis(args, row, info)` once for each completed
card. It returns observed statistical DTOs plus an explicit coverage status
for platform comparison, histogram, aspects, posting frequency and 90-day
trend. Source-local sampled opinions and authorized source-native aspect
ratings retain their existing rendering lanes; availability of either is
recorded as aspect evidence. Only a valid observed signal becomes a chip.
Neutral and insufficient are distinct diagnostic values, never negative
score inputs or an assertion of trustworthy reviews.

A `frequency` input under the same comparison specification is a complete
source-backed population for the **35 completed calendar days** before
`as_of`: exact `start` / `end`, same verified branch and market, registered
native `source` and `origin`, `method: "all_published_ratings"`,
`date_basis: "published"`, `complete: true`, `comparable: true`, and
`known_seasonal_or_method_break: false`. `population_n` must equal the
number of `votes` with distinct native review IDs and exact publication
days. The source's existing review-mining capability must allow derivation.
Alternatively reuse the verified recent 90-day population when the two
90-day windows passed all checks; no second request is needed.

The 28-day and 7-day counts use the shared review-integrity calendar
counting routine, excluding the unfinished current day. Require at
least 30 total and 8 prior posts. A frequency change needs a rate ratio
of at least 2 (or at most 0.5) and a Wilson 95% interval for the recent
share that excludes 7/35, as an approximate conditional constant-rate
comparison. An increase also requires 8 recent posts. This describes
posting activity only, not a cause, deceptive activity, guest identity or
restaurant quality. No additional review retention, source calls or
permissions are introduced.

The normal Tabelog visit-month list, the language-prioritized OpenTable
review sample and the map-provider sample do not establish complete
publication windows. The existing aggregate audit/cache's diagnostic
burst alone is not a verified publication population. Missing peer
cohorts or coverage abstain rather than extrapolating. The only visible
frequency data is the source, two period counts and date ranges. Stored
summary labels are checked against the original statistical thresholds.

## Capture coverage and visible uncertainty

The existing source detail readers reuse allowed verified native text samples
before selecting display excerpts: the original OpenTable language-prioritized
list, iFoodie checkins for the exact returned restaurant ID, and untranslated
Tripadvisor records for the exact returned location. The ordinary paged
review-list path preserves a valid source aggregate rather than summing
overlapping captures. These changes add no source request or persisted raw
text, and do not enable the separately attested native aspect-score capability.
A text topic needs its existing sample and confidence thresholds, not a
population-size or quality claim. A provider's published text review or visit
count is not a native vote total; OpenTable and iFoodie histograms therefore
require the explicit native vote-total field in addition to complete buckets.

The default five-way coverage records a controlled reason and independent
source statuses for each emitted candidate. Missing or incomplete native
vectors, missing/mismatched native totals, small samples, unverified source
branches, incomplete publication date coverage, unavailable reference cohorts,
and derivation restrictions are distinguishable. The previously stored
short-lived anonymous integrity counters are not a posting-date population.
No ordinary capture in this version attests a representative 200-peer matched
cohort or a complete 35-/180-day population. An existing language-prioritized
or bounded visit/checkin sample can support source-local opinions where
eligible, but never a frequency or trend assertion. No new entitlement,
review-fetching option, peer history store, or synthetic cohort is introduced.

The summary retains the combined coverage counters for compatibility and
separately reports the emitted and backup groups. Each group has actual
card counts, counts per status, reasons and source/status/reason counts.
Eligible is observed plus neutral; eligible-per-card and observed-per-eligible
are null when their respective denominators are absent. Source counts are
card observations, not pooled guest denominators. Review output contains
only source labels, counts, declared bases and allowed reason codes; no raw
review text, reviewer IDs or source permission reference leaves the aggregation.

### Native observation and diagnostic contract

A native histogram producer emits an internal `_native_histogram` observation
with the source's explicit bins, independent vote total, basis and capture state.
This keeps the count paired with its own bins, not the count displayed beside a
different listing snapshot. Only one complete exact-total observation per
verified branch/source qualifies; a partial newer response cannot erase an
already received full observation. Conflicting full snapshots with different
shape decisions abstain. Invalid response metadata is kept for diagnosis, not
rendered as a statistical finding. The internal observation is not a new public
raw-data field or a historical review store.

| Existing read | Native population / sample boundary |
| --- | --- |
| Google Maps place and metadata | The place record's rating-vote total and explicit five buckets, same feature and consistent returned place ID. Listing, shortlist and branch-match metadata retain the native pair. A prior union cache or a separately merged display count supplies no denominator. Native aggregate only, not review-text/temporal derivation. |
| OpenTable profile | Exact returned restaurant ID, SSR `statistics.reviews.ratings.count` plus `overallRatingsDistribution`. Partial or mismatching native bins are recorded as such. `allTimeTextReviewCount` is not the denominator. The existing language-prioritized review sample can support local opinions, not time windows. |
| Tabelog rating page | Existing selected-card read of the nine published half-point bands, checked against the independent same-branch native total. Missing link, late detail, not-started, pending, cancelled, failed or empty/invalid parse are distinct capture states. Do not start a new late read or extend the existing deadline. Visit-month review samples do not establish publication dates. |
| Existing matched counterpart | Only the exact source record accepted by the current venue identity checks, retaining its native aggregate and independent count, never another provider's count. |
| Other existing aggregate readers | Explicit complete buckets and independent native vote total only. iFoodie's visit count cannot establish a vote denominator. Provider eligibility is not broadened. |

The split and concentration triggers deliberately have different eligible
denominators. Split requires at least 30 votes, Wilson 95% lower bounds of
at least 15% in both the low and high tails, and their combined share at
least 80%. Concentration requires at least 100 votes and the Wilson 95%
lower bound for the maximum bucket at least 90%. A complete population
can be neutral for split while observed for concentration; a 40-vote
population can qualify for split but is insufficient for concentration.
Do not treat absence of either shape as a failed operation.

The additive `review_recommendation.groups.{emitted,backup}.distribution_labels`
object reports both labels separately with `coverage`, `eligible`,
`eligible_per_card`, `observed_per_eligible`, `reason_counts`,
`source_counts` and `source_reason_counts`. Eligibility is observed plus
neutral for each label; rates are null for absent denominators. Each
card's distribution diagnostic also has a `labels` object with the two
independent decisions. The existing five-way coverage remains compatible.

Source diagnostics may expose a controlled capture state, basis, number of
buckets supplied, native vote total, histogram total, bounded sample size,
number of records received, count of exact publication-date records (the
existing internal `exact_publication_days` field), and count of distinct
exact days. These are counts, not publication date strings, review IDs,
text, reviewer details or exception content. A sampled list does not
become a census because it has exact dates. Source-derivation restrictions
produce only the eligibility reason, not mined sample counts. Explicit
native aspect ratings still need the independently attested source
capability; a source-local text opinion uses at least 10 distinct texts,
three same-direction mentions and the existing Wilson lower-bound gate.

No normal recommendation producer currently attests a representative
200-peer population or a complete 35-/180-day publication population.
The existing same-branch source rating cells stay as separately attributed
observations; they are not the calibrated platform-difference signal.
All five observation modes remain enabled while default ranking remains
neutral. No mandatory new request, extra cache/history, provider expansion
or new score is introduced by the diagnostic path.

The offline `tests/test_native_review_capture.py` fixtures drive the Maps
list/shortlist/branch metadata parsers, exact-rid OpenTable profile parser,
existing Tabelog graph/future states and an eight-search aggregate control.
The fixture distributions test explicit mismatch, partial and conflicting
populations, both shape denominators and privacy-safe sample counts. These
are sanitized controls, not eight measured real searches.

Every explicitly requested allergy or dietary restriction requires a visible
restaurant-confirmation cue even when the searched menu does not mention
the ingredient. Recommendation and comparison cards use the same localized
confirmation helper and the host delivery carries the structured
`dietary_confirmation` status. Existing direct or category risks remain
separate from the always-unverified confirmation status. The cue does not
assert an ingredient is absent, that the kitchen prevents cross-contact, or
that a booking satisfies a restriction.

## Validation and limits

The fixture tests include a large raw-star gap with matched percentiles, a
smaller raw gap with mismatched percentiles, rounding uncertainty, noisy
reference pairs, branch/market/category/chain/month mismatches, an inadequate
cohort, incomplete and overlapping dated windows, and symmetric up/down
trends. Fixtures are synthetic controls, **not measured false-positive
or recommendation-improvement rates**. The checked-in sanitized Catchtable
detail fixture has 88 reviews and a score of 4.6; its existing adapter does
not produce a matched peer cohort or complete dated windows, so both new
comparisons abstain. Maintained adapter capability for native histograms
is documented in [Catchtable](../integrations/catchtable.md) and
[Tripadvisor](../integrations/tripadvisor.md); this module did not perform
a live audit. Existing 7-/28-day burst diagnostics and seven-day aggregate
caches remain separate; neither establishes 180 days of complete data.

Normal ranking is unchanged. `shadow_tiebreak` is an offline, opt-in
tie-break replay utility, not called by the live ranker. It emits zero
without an independent blinded holdout study ID and positive lower 95%
bound for paired preference gain; even then, the requested replay movement
is capped at ±2 points and is *not* applied to live scores. No qualifying
outcome study is asserted. Running synthetic controls alone cannot enable it. The separate
[review rank shadow proposal](review-rank-shadow.md) defines the stronger
eligibility, feature isolation and reviewed receipt gate for offline ordering.
