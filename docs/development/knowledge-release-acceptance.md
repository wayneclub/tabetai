# Knowledge release acceptance

Use this checklist for a consumer release that changes the food knowledge
bundle, its labels, or its use in recommendations. An authorised publication
decision is separate from evidence quality, source reuse permission, and
independent benchmark approval.

## 1. Freeze the exact candidate

- Record repository, candidate commit, tree SHA, bundled knowledge DB SHA-256,
  semantic digest, manifest version/channel, and compiler input hashes. Record
  separately the current public release tag, target commit, and asset digest.
- Use a clean isolated checkout. Run the release authoring/projection check
  (`python3 tools/food_knowledge.py check`), the bundle trust/inventory tests,
  and `python3 tools/run_tests.py`. Require the official GitHub Tests run
  for the candidate commit to be green. Describe any local environment
  limitation separately; a fixture or a skipped test is not production proof.
- Check that only intended, Git-tracked install paths and the compiler's
  verified SQLite projection enter the bundle. No draft authoring ledgers,
  private reviewer documents, raw provider payloads, login material, or
  booking/profile/feedback files belong in the install artifact.
- Verify that source-rights, identity, dates, scope and reviewer provenance
  are evaluated independently. A source-attributed **provisional** example
  is not a reviewed/verified claim. Reference-only or unlicensed content never
  becomes redistributed text merely because it is marked provisional.
  Provisional evidence cannot bypass the reviewed lookup, ranking, allergy,
  dietary, booking, availability, or venue-identity gates. Missing or
  conflicting evidence must produce an explicit unknown/abstention, not an
  inferred ingredient, fabricated dish, restaurant fact, or assurance.

## 2. Test the actual installed entry point

Build the candidate with the existing release builder:

```sh
python3 tools/build_skill_bundle.py --host muse "$QA/bundle"
tar -czf "$QA/tabetai-muse-v$NEXT.tar.gz" -C "$QA/bundle" .
```

Use a separate temporary HOME and skill directory; never modify an installed
user skill, history, preferences or bookings for QA. Disable anonymous stats
(`TABETAI_STATS=0`), do not log into any service, and do not query paid APIs
or submit bookings. Record Python/host versions, exact bundle SHA-256,
inventory and manifest hash check, installed VERSION, installed food DB digest,
and the installed launcher result (`bin/tabelog.py --help`). Confirm the
pinned catalogue can open from the installed path, without the source
checkout or authoring files.

Test the documented `INSTALL.md` entry point with the current **actual
published** release, then use its unmodified staging/verification block
against the local candidate tarball with the correct upcoming tag. This is a
pre-release update transport fixture, not proof of public availability. Check:

- fresh install, upgrade from the previous release, and repeat verified
  same-version install;
- preservation of synthetic unowned local files, manifest and runtime
  verification after switching, and an existing version left unchanged after
  an invalid archive or trust failure;
- all six localized update-reader summaries and hidden raw-body metadata
  parse exactly, not only English text;
- installed read-only food commands for four actual market scenario prompts
  (JP, KR, TW, US), using the exact normal CLI/host path. Record the actual
  observed status, provenance and allowed display label; a correct abstention
  for unsupported scope or missing permission is not a coverage success.
  Include an unknown menu item/unknown identity and a mismatched source/branch
  or explicit anomaly fixture. Inspect the output for fabricated facts,
  unsupported ranking changes, unsafe certainty and accidental personal data;
  do not substitute a synthetic candidate ranking for a real provider result.
- run the existing context-bridge, source gate, anomaly, install trust and
  card regression tests from the selected candidate. For any discovery repair,
  a controlled provider fixture must actually distinguish the query it receives:
  return the corresponding fictional dish/venue only for a matching resolved
  query and market, rather than returning the expected menu independently of
  the requested query. Compare generic discovery with an eligible contextual
  direction, preserve explicitly named contrary cuisine, and exercise missing or
  conflicting locale, occasion, menu and exact-branch evidence. Trace the
  locale-specific query, normal serialized adapter mapping, provider selection,
  candidate identity, recommendation summary, comparison and card output.
  Count normal provider calls; an extra bounded query must be reported separately,
  not hidden in a fixture that already contains the correct menu.
- for review or safety-output repairs, feed the actual adapter parser or producer
  a small synthetic or authorised redacted payload (not a pre-filled final
  observation). Test eligible evidence and genuine missing, ineligible, stale
  or conflicting coverage; verify the public source/sample labels and explicit
  abstention. Review observations remain non-ranking unless their independent
  qualification gate is met. Where an allergy cannot be verified, the user must
  see the need to confirm with the restaurant in both recommendation and
  comparison, in every supported locale. No unverified claim is allergy-safe.
- record which end-to-end cases were replayed from a redacted host report and
  which were deliberately constructed controls. Include time/place and intended
  user input only; do not ship private identity, booking identifiers, review
  text, authentication material or captured provider payloads in the fixture.
  The offline knowledge smoke proves the installed path, not live restaurant
  inventory, booking success, weather service reachability or actual Muse
  device rendering. Treat an untested host screen or missing field as such.

For all four scenarios, freeze prompt, resolved market/place, input-local date
and language, supplied or unavailable context facts, selected release, and
the actual output category before comparison. Do not invent weather or
inventory. If no independent, authorised comparator responses and blinded
adjudications are available for the same workload, report *not evaluated*.
Do not claim an improvement over Google or publish a win rate.

## 3. Prepare the next release without publishing

A feature release increments the minor version; a corrective fix increments
only the patch version. Inspect the current
`VERSION`, latest public GitHub Release, tags and any running Release job
immediately before dispatch. There must be one authoritative six-language
`[Unreleased]` entry. In a disposable copy, run the existing release
formatter with the selected kind and inspect the candidate output:

```sh
# Use feature for an approved feature or fix for a corrective patch.
python3 tools/release.py "$KIND" --notes "$QA/release-notes.md" \
  --recovery-target "$QA/recovery-target"
```

The prepared `VERSION` and versioned CHANGELOG must match the next tag.
The visible release body is English; the raw body keeps all six locale
metadata values in its hidden comment. Verify round-trip summaries and
highlights with the installed update parser. Regenerate the website
changelog in an isolated copy using only **actual published** tags; the
unpublished version must not already appear. A prospective preview may
use the candidate tag only in the isolated verification copy.

## 4. Publish once, after approval and green checks

The repository Release workflow owns version commit, tag and asset creation.
Do not create a second manual tag/Release, edit an existing published version,
or publish directly from a local test artifact.

- Check current main still equals the approved candidate and the official
  Tests workflow succeeded. Check no overlapping Release job or existing
  next tag/release (including draft or prerelease). A manual dispatch is
  appropriate for an explicitly approved feature release ahead of the
  scheduled Tuesday release, or for an explicitly approved corrective patch;
  use `kind=feature` or `kind=fix` as appropriate, `dry_run=false`,
  `scheduled=false`, `attempt=1` on `main`, once.
- The workflow prepares VERSION/CHANGELOG, verifies the intended package,
  runs the complete offline suite, commits the version and publishes the
  exact tested target. The live platform comparison runs only under
  `kind=auto`; an explicitly scoped manual dispatch does not
  claim that the platform comparison passed. Wait for actual results.
- If main moves during checks, do not force push. The workflow bounds its
  retry; inspect the newly selected commit and do not approve a different
  candidate without the same gate. If a release commit exists but publishing
  failed, inspect the tag/release and exact prepared commit before using
  `kind=current` or the automatic recovery path. Never bump a second
  version to repair a merely interrupted publication.
- Once the version is published, independently verify latest release tag,
  resolved tag commit, parent approved candidate, asset inventory and digest,
  repo VERSION/CHANGELOG consistency, and the completed Release job.
  Inspect the actual public release-body locale parser round-trip and website
  Pages deployment (all six changelog locales show the new **published**
  version; privacy and footer links remain valid). If only site deploy fails,
  rerun Pages, not Release.
- Re-run the production installer from the public new asset in an isolated
  home and perform the same read-only scenario smoke; separate command-line
  success from host/device UX not verified. For a published regression, make
  a new fix release instead of replacing an existing tag.

A release receipt must state exact candidate and public release SHAs, tag and
asset digest, workflow URLs and test counts, actual scenario statuses,
unverified parts, and whether publication and Pages really finished.
