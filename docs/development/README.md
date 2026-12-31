# Development workflow

## Before a change

Identify the owning directory in `docs/architecture/README.md`.
Read [code standards](code-standards.md) for what to reuse and how to split it.
Keep provider evidence, domain policy, renderer behavior, and host wiring
separate. Use a sanitized fixture to reproduce a bug; do not test by booking
a restaurant. A CLI or output-schema change must specify its compatibility
impact and migration, including how any old consumer still works.

## Naming rules

| Item | Rule | Example |
| --- | --- | --- |
| Python modules and functions | `snake_case`; name by purpose, not platform popularity | `classify_slot` |
| Python types and protocols | `PascalCase`; name the capability and keep contracts provider-neutral | `VenueCatalog` |
| Provider modules | Provider name within `providers/adapters/`, and `providers/clients/` for its network client; never at the `providers/` root | `providers/adapters/tabelog.py` |
| Host adapters | Host name under `integrations/` and its matching renderer namespace | `integrations/muse/` |
| Unit tests | `test_<subject>.py`; describe observable behavior in test names | `test_dependency_boundaries.py` |
| Documentation filenames | Lowercase kebab-case; `README.md` is an index only | `muse-acceptance.md` |
| Architecture decisions | `NNNN-decision-title.md`, one durable choice per document | `0001-provider-neutral-source-layout.md` |

Name new files for their owner and behavior. Avoid `misc`, `common`, or
`utils` as a dumping ground and avoid abbreviations that are not already part
of a public contract. Existing compatibility names may remain unchanged.
User-facing translations belong in locale resources. Developer prose,
source comments, and new documentation are written in English; localized
examples and cuisine names can remain in their original language.

## Document classification

- `docs/architecture/`: structural boundaries and extension contracts.
- `docs/development/`: reproducible developer setup, conventions, and testing.
- `docs/integrations/`: a provider or host's capabilities, setup, and acceptance.
- `docs/operations/`: troubleshooting, performance budgets, and measured evidence.
- `docs/decisions/`: context, decision, alternatives, and consequences for durable choices.

Every new document starts with one H1, belongs to one category, and is linked
from the documentation index, `docs/README.md`. Keep one source of truth:
link to the owning document rather than duplicating it. Links point one way, from
an index or overview to its details, never back (`tests/test_doc_structure.py`). Mark proposals,
known limitations, and what was actually measured. Update existing docs in
the same change as a behavior or package-path change.

## Verification

```sh
python3 tools/run_tests.py  # what CI runs: parallel, and no test may use the network
python3 tools/tabetai_cli.py --help
python3 tools/build_muse_bundle.py /tmp/tabetai-muse-dev-check
(cd / && python3 /tmp/tabetai-muse-dev-check/bin/tabelog.py --help)
```

`tools/hooks/pre-push` runs the same tests on the commit being pushed to `main`,
not on the working folder, and stops the push when they fail. Link it into the
folder that `git rev-parse --git-path hooks` names.

`python3 tools/audit_cards.py` searches live in several situations and lists what is wrong or empty on
the cards. Run it for a new platform and after a change to card fields. It is not part of CI.

`python3 tools/check_platform_apis.py [platform ...]` asks each platform for one live search and
one restaurant and fails when a reply changed. `.github/workflows/platform-apis.yml` runs it every
day. `blocked` means the platform refused that machine, so check it from your own. A new platform
needs a line in `PROBES`.

The bundle command refuses existing paths; use a fresh directory. Regression
tests use fixtures and temporary folders. Host UI and live providers require
separate, explicit verification. Use `git diff --check` before committing.

## Updating a checkout or bundle

Rebuild the entire Muse bundle after moving modules. Keep the CLI entry point.
Internal Python imports have changed. Import `recommend` from
`tabetai.application.recommendation` and catalog protocols from `tabetai.ports.catalog`.
Move provider imports to `providers.adapters`, `providers.clients`, `providers.accounts`,
`providers.transport` or `providers.geography` according to responsibility.
Search, integration, workspace and host workflows now have their own application packages.
Use the dependency boundary and registry tests to check a new adapter before the full suite.

Combined JSON consumers can read `venue.facts` and iterate `venue.offers` by seller.
Existing booking records need no migration. Legacy calendar fields are omitted from
display and Muse handles calendar requests. Reminders remain available.

### Destination calendars

Use the restaurant's local service date and resolved destination, including its
subdivision. A dated branch schedule takes precedence over a public holiday.
Ordinary hours alone cannot confirm holiday service. A missing market calendar
or year leaves the visit unconfirmed. An unknown subdivision uses
national dates and those that at least half of the subdivisions keep. Calendar
uncertainty never retires a Pool entry. Customary periods and city-to-region
defaults live in `knowledge/calendar-policy.json` under
`src/tabetai`. Neither the user's language nor the booking provider selects a
calendar.

Regenerate the calendar at least once a year; no workflow does it.
In a build environment install `holidays>=0.111,<1` and run
`python3 tools/build_holiday_calendar.py`. It covers every market. Review changed
dates before committing the bundle, which has one line for each market; Google
Calendar's public holiday feeds are a second source to compare with, but they
list some holidays of single states for a whole country. The bundle
contains the previous two years, the current year and seven future years, including observed days. A subdivision entry replaces the whole
national year when different. Future dates are estimates subject to local
announcements. The runtime needs no calendar library or network call.
