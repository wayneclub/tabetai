# Muse acceptance after the shared refactor (maintainers only)

> Maintainer verification procedure — **not** the install path. Users and
> their agents install by plain file copying per [INSTALL.md](../../INSTALL.md);
> never run bundle builders or tests as an install step.

## Install the complete skill

Start from the tested main commit. Build a staged bundle, then run it from
outside the repository before replacing any installed skill. The bundle uses
`bin/tabelog.py` and `lib/tabetai/`. Muse handles personal calendars independently.
Do not replace individual files or overwrite favorites, waitlists or bookings.

```sh
python3 -m unittest discover -s tests -v
python3 tools/build_muse_bundle.py /tmp/tabetai-muse-acceptance
python3 /tmp/tabetai-muse-acceptance/bin/tabelog.py --help
```

The builder refuses existing paths. Pick a new directory for each run.
Python 3.12+. Core providers use the standard library only; Ikyu and the
other browser-backed providers need `curl_cffi` from `requirements.txt`
(see INSTALL.md, Dependencies).

## Verify in Muse (no live reservation writes)

1. Start a new conversation using the installed build. Ask “Recommend good
   sushi in Ginza.” Confirm recommendation starts without
   assuming a date, party or budget. If resolving a landmark to a provider
   district, report what was searched; distinguish walk time from the nearest
   station from walk time from the castle. Do not treat a citywide match as
   a nearby restaurant or fill five places using the wrong cuisine.
2. Use the existing Muse native HTML card and option mechanisms. Compare the
   old and new visuals: original photos, order, favorite state, menu/review
   expanders and slot selection when applicable. When available, show ranks
   1–5, comparison, then choices; do not pad a short result. Comparing or
   opening existing ranks 6–10 should reuse the original run artifacts.
3. Use a synthetic dated/party-sized scenario to verify the selection and
   confirmation messages. Distinguish a listed slot from unavailable or
   unknown. Confirm that “Pick for me” does not submit anything. Verify
   success, failure, and uncertain outcomes with simulated events; do not
   submit a real booking, change, or cancellation for acceptance.
4. Capture the final commit and record what was tested, not merely what the
   tool generated. The local snapshot tests verify card HTML for four card
   types in four languages. They do not validate the iPhone host bridge or
   favorite state persistence.

## Measure like for like

Use the same provider, district codes, cuisine filter, locale, date, party
size, preview days, result count, and cold/warm state on both builds.
Run one undated discovery case and a separate dated availability case; do
not compare one against the other. Record first complete tappable card,
all primary cards plus comparison, request counts by phase, and actual host
render time, with no real reservation writes. Record the 2-day availability default and
opt-in `--availability-days 7` separately; keep unknown status explicit.

The provider transport uses a 0.08-second start gate with at most 12
concurrent requests (0.03s for the official vacancy JSON API) through one shared client. The one-second measurements previously recorded
apply only to local directory snapshots, not cold lookup, full card output,
or seats. See [performance notes](../operations/performance.md).

The Dot-only release experiments (interactive adapter, synthetic picker
flows, server demo and landmark preset) are not part of this integration.
TableCheck supports read-only checks. Complete bookings on the seller’s own site.
