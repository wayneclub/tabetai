# Google Maps favorites handoff

Status on 2026-12-27, for the next implementer (Claude). This records what
is done and verified; it grants no account access by itself. Saving into a
user's Google Maps list always needs that user's explicit request for the
named list.

## Done and pushed

- Favorites commands in `d8377ef`: `favorite profile` (taste counts from
  saved places, only with user consent), `favorite nearby --lat --lng`
  (device coordinates used once, then discarded), `favorite share`,
  `favorite maps` (per-place Maps links plus a deterministic save plan), and
  `favorite export-kml` for Google My Maps import.
- `tabetai.domain.favorites.createitem_url` mutates a fresh, session-bound
  Maps `entitylist/createitem` template for one place: only coordinates,
  feature-id decimal pair and name change; list id and session tail stay
  untouched. The full recipe is in
  `integrations/muse/references/booking.md` (Favorites).

## Verified on a real account (2026-12-27)

- BAR Hoshi (Ginza) was saved through the UI into the user's existing
  Want-to-go list and verified in that list afterwards (0 -> 1 places).
  Name, Ginza 6-3-7 address and coordinates matched; no branch was saved
  by mistake and no new list was created.
- Maps mobile web "Save" defaults to the starred list with no list picker.
  The Google Search place panel's Save UI did show the existing-list picker
  and worked. A temporary starred save during the test was removed; the
  starred list ended back at 0.

## Not yet verified

- Multi-place batch saving through `createitem` has not been run end to end
  on a real account. The mutation code is unit-checked against a synthetic
  template only. First real batch: confirm list name and places, harvest one
  fresh template from a UI save in the signed-in tab, fetch serially with
  credentials included (~60-100 ms apart), re-harvest once on HTTP 400, then
  verify names/count in the list before reporting success.

## Hard rules

- Never extract, log, persist or reuse Google cookies or the createitem
  session tail/template outside the signed-in browser tab. No external
  pure-HTTP client with exported session material.
- Favorites and taste data stay local to the user; never upload them.
  Share/KML export only on request.
