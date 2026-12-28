# Destination markets and public venue indexes

## What ships today

Japan is the only active destination. The CLI still validates Japan dates and
yen budgets. A US plan is available to offline tests via
`route("US", task, preview=True)` only. `require_market` reads the country from
`--market` or from the place name (`domain/destination.py`) and stops an
unsupported destination before any connection opens, with the reason
`unsupported_destination`. An unknown name counts as Japan, because any
Japanese station can be typed. A user's language, location and login country
are independent of the restaurant's destination.

| Destination | Discovery and named lookup | Seat comparison | After selection |
| --- | --- | --- | --- |
| JP | Tabelog by default, TableCheck, Ikyu and Hot Pepper as additional catalogs. Existing OMAKASE eligibility still applies. | Direct readers with booking checks, preserving alert-only results | Muse OpenTable connector as fallback |
| US pilot | OpenTable via host proposed first | Host availability for verified listings | Host handoff subject to confirmation |
| Other markets | Disabled until individually evaluated | Disabled | Disabled |

The US preference is a hypothesis to test by city. Do not apply it to every
English-speaking market. See the [Japan OpenTable assessment](../integrations/opentable.md).

## Ownership

- `providers/markets.py` selects eligible direct and host sources per destination
  and task. The first direct discovery source supplies Japan's default.
  A host-only route never creates a local catalog. Only the direct lists are
  executed by the registry today. The JP after-pick action remains host driven.
- Profiles describe adapter capabilities. The registry intersects eligibility
  with implemented operations, refusal state and cooldowns. Preconnection
  uses the discovery policy. A user-supplied URL identifies an adapter, never
  grants permission to submit. An explicit provider cannot enable a new market.
  One profiled as `worldwide` (Yelp, Google Maps) can be searched there by its own name with
  `search --provider`, never through `recommend`.
- The host owns connector availability and consent. A disconnected host source
  means unavailable coverage. A directory entry cannot prove live inventory.
- Keep identity, discovery, availability, and transactions separate. Feed
  normalized evidence to the existing venue matcher and domain ranking.
  Match provider listing IDs within market and provider. Preserve conflicting
  branches as candidates. Never transfer a booking across providers.

## Before activating a second market

1. Thread an explicit destination through CLI, host handoff, warmup and follow-up
   commands. Resolve city and subdivision before interpreting local dates.
   Ambiguous cities require clarification. Persist the destination with the run.
2. Replace Japan-only validation with venue IANA time zones, handling ambiguous
   and nonexistent local times. Represent money in integer minor units with
   ISO currency and explicit tax, tip and service-charge assumptions. Distinguish
   per-person, per-table and deposit amounts. Never compare raw JPY and USD.
3. Add host discovery results as an input to the same ranking pipeline. Test
   connector absence, delisted venues, duplicate branches, conflicting evidence
   and unavailable inventory. Keep raw scores and counts with their source.
   Calibrate ranking per market using judged queries before blending scores.
4. Run a read-only pilot by city for names, cuisines and dated availability.
   Compare verified matches, top-five relevance, usable slots, request counts,
   first result and final delivery P50/P95 against the local baseline. Report
   sample size, failures and cold versus warm separately. Enable a task only
   after reviewing its results. Keep transactions disabled until separately
   authorized and verified. Roll back by disabling that market's route.
5. For later expansion add city overrides only where measured coverage differs.
   Keep admission per task. A strong name lookup need not imply good discovery.
   Avoid a global fallback to the JP default or to OpenTable.

## Read-only distribution

The public Worker uses D1 and caches positive lookups for one hour.
See the privacy guide for the client contract. Publish only reviewed identities
using `infra/index/seed.py`. Review the SQL before applying it to D1. A renamed
or withdrawn listing requires deleting its previous key and expiring the cache.
