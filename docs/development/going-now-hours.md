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
4. Compare the discovery, enrichment, and host timings independently. A host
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
