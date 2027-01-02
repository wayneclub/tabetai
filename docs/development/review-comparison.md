# Review and comparable-price evidence

Recommendation and comparison cards share the same source-labeled evidence.
Publication computes the pure review domain observations once and publishes
only observed signals (an empty list means abstention). The card merely
localizes these observations. Missing, incomplete, stale or mismatched
evidence is not evidence of a defect, fraud, or poor quality. Do not expose
raw cohorts, individual vote IDs, or credential/contract references in a card
or recommendation summary. None of these observations changes the ranking,
booking decision, or score by default.

| Observation | Required input | Display contract |
| --- | --- | --- |
| Distribution shape | Complete source-native buckets whose total matches a reported vote count | Show source and denominator with low/high/top proportions; no claim about authenticity. |
| Relative source difference | Independently matched branches, verified comparable cohort and representative calibration set | Show relative standing, peer/sample counts and date. Raw ratings from separate rating systems never establish disagreement. |
| Recent trend | Two adjacent completed 90-day windows of full native published-at votes, same source/branch/method, no known discontinuity | Show high-rating fractions with dates; no prediction or cause. Language-prioritized snippets, relative timestamps, and dining dates are not complete published-date populations. |
| Native aspect | Authorized source-native subrating, stable review IDs and at least five valid distinct observations for that aspect | Show source, observed scale, n and total retrieved unique sample; do not extrapolate to all guests. |
| Text sample opinions | Existing eligible source-local deduplicated review-topic evidence | Independent positive and negative counts, not converted to subrating scores. |
| Comparable prices | Same explicit local currency, market, provider/model, meal, per-person meal/course portion, tax, fees and observation day, bounded ranges from the source | Three or more distinct branches; a unique lowest mark only when its upper bound is strictly below every other lower bound. No arbitrary CP number, ordinal price tier conversion, menu-item conversion, currency guessing, or average-rating price formula. |

## Provider eligibility

OpenTable already supplies food, service, ambience and value in its existing
review response. The optional trusted operator `AspectRights` argument to
`OpenTableCatalog` must attest that the relevant agreement permits deriving
and displaying the sample aggregate. A public webpage, internal
`mine_reviews` flag, or adapter availability is not permission. No entitlement
is enabled by default, so the normal unverified route abstains. Its existing
language-prioritized page of at most ten reviews is not a full population.
Native drink scores are not available there; no score is imputed. Other
providers have no verified native-aspect path in this change. Existing eligible
text-review counts remain separate and may express food, service, ambience
and value observations without inventing a numeric aspect score.

The price comparison accepts explicit source metadata through the existing
`normalize_price`/ `listing_spend` contract: `price_currency`, `price_meal`,
`price_basis="person"`, `price_portion`, `price_tax_basis`,
`price_fee_basis`, and ISO `price_observed_on`. Keep qualifiers only when
confirmed in the existing source observation. Existing listing budgets and
packages do not establish all these qualifiers by default. A source lacking
any keeps its ordinary price display but no comparative-price mark.
Subjective value remains independently supported by permitted review
evidence; a low price alone is not proof of good value.

Do not fetch more reviews, dates, ratings or prices for these analyses, create
a cohort from unrelated listings, add a persistent raw data store, or bypass
a source's access rules. A future licensed source can supply validated
evidence through the domain contract without changing the card template.
The current verification is offline and synthetic/fixture-based, not a claim
that providers expose the missing data or that their contracts permit it.

## Regression checks

Run `tools/run_tests.py test_review_comparison.py test_review_evidence_cards.py
test_card_ratings.py test_provider_cards.py test_opentable.py
test_render_snapshots.py`. Check all six locales, two native render paths,
one existing review fetch, rights and branch failures, rating denominators,
date windows, rank invariance and missing price qualifiers. The five
one-venue comparison hashes intentionally change because the unsupported CP
pill is removed; recommendation, favorites, and receipt hashes are unchanged.
