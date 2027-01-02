# Reviewed context in ordinary recommendations

The normal recommend path remains the owner of discovery, shortlist,
availability, selected offers, ranking, cards and delivery. Reviewed meal
context is a request-scoped evidence adapter, not a second recommender.

## Invocation

The normal CLI now constructs a validated v2 meal context from the already
known destination, explicit party and meal period, and validated venue-local
visit instant. A default party or missing date is not a fact. No additional
provider or weather calls occur. Reviewed context runs in apply mode by
default. It contributes only under the existing trusted release and
case-specific evidence gates; fallback status means the ordinary score was
retained. --context-mode shadow records evidence without changing
scores; --context-mode off returns the exact ordinary scoring policy.

recommend --meal-context context.json optionally supplies the same
validated v2 context, including proven weather or an explicit occasion,
without changing the directory query. Repeatable --occasion-id takes exact
typed identifiers from explicit user intent; it neither establishes a dated
event occurrence nor invents one from a generic holiday flag. No alternate database, raw claim file
or host-generated source attestation can confer trust.

Date/time, party size, market and time zone must match the ordinary command;
the adapter never fills missing query fields. A destination scope comes from
the existing exact locality resolver, e.g. `place:au:nsw:sydney`. Weather
requires the original observation/forecast provenance, matching target time,
and explicit `--context-weather-area` for the same city. Optional
`--context-precipitation-mm` is an amount, never a rain probability.

Restrictions, hard preferences and constraints that cannot be represented in
the ordinary query are refused rather than silently treated as hints. Ordinary
explicit food, dietary and preference arguments retain precedence. User
context does not enter provider calls, analytics or host prompts.

## One application pipeline

`recommend()` receives one optional `ContextRanking` per run. Pinned claim
retrieval and pure meal-context inference happen before constructing providers.
Exact source category or same-branch selected offer and actual menu labels resolve through the
existing lexical repository. Exact aliases are resolved and ambiguity-checked
before providers start, so a failed knowledge read falls back atomically and
no SQLite failure can partially apply a context boost mid-slate. An ambiguous identity, conflicting locality,
branch, explicit closure, or unsupported timed visit abstains. Weather and
regional signals require the candidate's own locality rather than the
requested search area.

The score component reuses the existing context cap: reviewed affinity can
raise the existing context component toward two points, by at most two points,
unless the legacy component already reaches two. The existing four-point cap
remains; reviewed and legacy points do not stack, nor do multiple claims.
It does not modify the quality, value, diet, booking or slot rules. Access
signals are not points. Shadow preserves the ordinary rank and cards; it
records only redacted proposal provenance in the private recommendation
summary. Apply can expose that provenance to the ordinary host
selection and delivery, labeled as general affinity rather than a restaurant
fact. No raw meal context, source weather ID, personal preference record,
review text or additional provider request is introduced.

## Provisional directions and review comparison

A separate admitted provisional projection can supply general, explicitly
unreviewed food directions with source, scope and caveats. It never enters
the reviewed score or the host candidate-choice prompt. Final card matches
use the same actual branch/category/menu evidence gates. They remain
advisory, not confirmation of an offer, opening hours, inventory or safety.
An unavailable, unadmitted or ambiguous knowledge release cannot change
ranking. The private summary and final host delivery distinguish
context_recommendation, context_fit and provisional_context.

The existing publication pass runs descriptive review analysis on the
already-read candidate details: platform difference, distribution, aspects,
review frequency and 90-day trend. Each feature reports observed, neutral
or insufficient coverage. A neutral review_recommendation rank mode means
no independent blinded outcome study has passed the production gate.
Do not promote, demote or accuse a venue from anomalies or missing evidence.
--review-mode off disables this comparison analysis and its comparative
signals; ordinary provider opinions, ratings, booking and card contracts
remain. No second provider pass, new raw-review retention, or additional
rating score is introduced.

## Legacy compatibility

`food evaluate` remains an explicit developer/compatibility operation for
the full validated JSON corpus and versioned offer plan. It has offer-level
conditions, restrictions, identity, trace, fees and bounded slot semantics.
The reviewed SQLite repository is a bounded projection, not a substitute for
that full corpus. Passing the SQLite file as a legacy corpus fails with
`corpus_missing` and the ordinary context recommendation path as a fallback.
Replacing the legacy evaluator requires end-to-end parity for those offer and
constraint contracts, not a second ranking formula.
