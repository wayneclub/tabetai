# TableCheck integration plan

## Start with the official handoff

Support a known TableCheck restaurant URL first, including a link legitimately
provided by the restaurant or by the user. Preserve the TableCheck shop slug
and official booking URL; show live dates, party size, course, fees, deposit and
cancellation terms on TableCheck's site before confirmation. A link is not an
availability observation. Without authorized API access the app should say
`unsupported` for direct lookup, and offer the official page, not claim it
searched TableCheck inventory. Do not reverse engineer internal booking calls.

This version fits the existing distribution model: the host opens an official
page, no credentials in the skill ZIP, no custom server, no automated booking
writes. On its own it does **not** offer cross-restaurant discovery.

## Add live discovery only with approval

- [Directory v1](https://tablecheck.atlassian.net/wiki/spaces/API/pages/44860200)
  exposes shop directory data to approved integrations. Use it for metadata
  when needed.
- [Availability v1](https://tablecheck.atlassian.net/wiki/spaces/API/pages/46301274)
  can look up shops and slots using provider-side filters. Prefer a provider
  shop search over issuing one call per restaurant when the authorized API
  supports it. It uses a near-real-time cache. Retain time of lookup, treat
  results as preliminary, and reconfirm on the official page.
- [Web Booking v1](https://tablecheck.atlassian.net/wiki/spaces/API/pages/48595292)
  is a read-only integration that hands the diner off to the booking website.
  Prefer it rather than a reservation-writing API for Tabetai.
- [Requesting API access](https://tablecheck.atlassian.net/wiki/spaces/API/pages/44729064)
  explains approval, use-case review, and test credentials. Confirm terms,
  limits, costs, and whether a locally run installation can use individually
  authorized credentials. Do not ship a shared secret in GitHub, a release
  asset, or the skill, or assume a consumer login is an API key. If TableCheck
  requires centrally managed credentials, keep the link-only flow rather
  than adding a server against the current product requirement.

## Where it fits

Add `providers/tablecheck.py` after the generic discovery/availability
contract can express provider-specific capabilities. Today `availability.py`
still relies on Tabelog's numeric URL ID, while the catalog shares legacy
dicts. Move URL-to-identity and slot snapshots behind the provider boundary
first. Use a provider-qualified reference, for example
`(tablecheck, shop_slug)`; retain any separately verified Tabelog listing
and do not merge similar names automatically. Treat missing ratings and
review data as missing, not zero or copied from another listing. Initially
show results by provider instead of mixing different score scales.

Build fixtures for a known official link, unsupported lookup without
credentials, no matching shop, stale/partial data, exact and nearby slots,
and explicit throttling. Then verify one approved sandbox/test account
against the same adapter contract. Test the official browser handoff
separately and never submit a real booking as a test. No credentials,
provider request, or reservation was made in this integration review.
