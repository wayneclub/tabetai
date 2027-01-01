# Verifying a going-now result

Booking inventory and opening hours answer different questions. A map listing can
confirm a branch is open for walk-ins without selling any tables. In the
discovery report, `matching_slots` counts rows offering the requested time; it
does not count matched identities or branches with known opening hours.

In a holiday search, use these checks in order:

1. Confirm the visit's **local** date and rounded time. A current search is not
   proof that a particular restaurant opened on an earlier holiday.
2. Check the branch identity and the evidence for that date. A similarly named
   branch, normal weekly hours, an unverified counterpart, a paused source, or no
   response does not establish holiday opening. Conflicting dated reports
   should not be presented as confirmation.
3. Count actual exact-time seats separately from walk-in hours. Preserve honest
   short or zero results; do not ask the host to invent replacement cards.
4. When fewer confirmed results are available, offer at most three positive-evidence
   leads in a separate section. Ordinary hours do not confirm opening on a holiday.
   Explicit closure, contradicted hours, unproven identity and no positive signal
   never become leads. Near-closing margins and local-date context affect the
   assessment, not the food quality ranking. The same policy runs before
   enrichment admits a card and again before publication.
5. Compare the discovery, enrichment, and host timings independently. A host
   translation/review pass for a nonempty list is not provider latency. A known
   pause skips **new** lookups; it does not erase a previously confirmed result.

## Offline regression

Run `python tools/run_tests.py test_holiday_now.py test_google_places.py
test_going_now.py test_closed_refill.py` from the repository root. The fixed
clock is January 1, 2027, 06:30 in Los Angeles; the real CLI must resolve the
requested time to 07:00. Fifteen fictional branches include one exact seat and
ordinary weekly hours. Adding four verified branches with affirmative
date-specific schedules must produce five cards, not five booking slots; adding
only one must produce two cards, not five. A separate test covers no confirmed
candidates and no host call. The synthetic inputs are not a recording of any
provider's historical response or an estimate of live latency.

Fast-food and chain classification is independent of holiday hours:
OpenStreetMap accepts fast-food venues, and discovery spreads repeated branches
within a quality tier. Neither rule requires five results or proves availability.


## Delivery contract

`restaurants`, `more_restaurants`, comparison, and pick retain confirmed cards only
for `--now`. `alternatives` is a lightweight list of name, URL, provider, and
`visit_assessment` with its localized label. It has no rank or reservation
inventory. Its cap is the lesser of three or the shortfall from five (and never
above the requested limit). `--confirmed-only` omits leads when requested. `visit_actions` offers verification, a changed
time, or wider area on explicit choice. These changes are additive to the
existing `open_then` evidence and `delivery_metrics` schema.

The initial decision margins are 00:00–07:59 and 22:00–23:59, the applicable
holiday calendar, and thirty minutes to a known closing or last order.
Positive ordinary-week evidence without confirmation may give `likely` in
ordinary context or `check_first` in an elevated-risk context. These are
categories, not calibrated probabilities. A timestamp is null when its
source does not supply one. No additional network request is needed to build
the section, and no additional menu or review fetch is made for leads.

Track `visit_metrics` separately from booking-slot coverage. Evaluate
false-open rates only against independently adjudicated ground truth, record
label coverage and unknowns, and compare the same local instant against a
sanitized replay. The timing and counts of fictional fixtures do not measure
live availability.
