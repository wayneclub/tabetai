# Reviewed context in ordinary recommendations

The normal recommend path remains the owner of discovery, shortlist,
availability, selected offers, ranking, cards and delivery. Optional reviewed
meal context is a request-scoped evidence adapter, not a second recommender.

## Invocation

`recommend --meal-context context.json` accepts a validated v2 meal-context
file, defaults to shadow, and reads the installed, pinned food repository.
`--context-mode apply` explicitly activates a capped soft score contribution
when reviewed evidence and this candidate's source facts match. No alternate
database, raw claim file or model output can confer trust. The currently
bundled names-only release returns neutral reviewed context.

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
existing lexical repository. An ambiguous identity, conflicting locality,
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
summary. Explicit apply can expose that provenance to the ordinary host
selection and delivery, labeled as general affinity rather than a restaurant
fact. No raw meal context, source weather ID, personal preference record,
review text or additional provider request is introduced.

## Legacy compatibility

`food evaluate` remains an explicit developer/compatibility operation for
the full validated JSON corpus and versioned offer plan. It has offer-level
conditions, restrictions, identity, trace, fees and bounded slot semantics.
The reviewed SQLite repository is a bounded projection, not a substitute for
that full corpus. Passing the SQLite file as a legacy corpus fails with
`corpus_missing` and the ordinary context recommendation path as a fallback.
Replacing the legacy evaluator requires end-to-end parity for those offer and
constraint contracts, not a second ranking formula.
