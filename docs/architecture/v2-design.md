# V2 discovery and reservation design

Historical foundation. The V2.1 routing document in the documentation index supersedes earlier market and pool assumptions.

The proposed public Muse install needs no local restaurant database, manual sync or embedded service key. Muse runs Python in the host environment. A shared Worker backed by D1 can serve permitted public facts during an upstream outage. An offline phone cannot reach Muse. Keep the existing runtime intact until safe cutover.

## Ownership and contracts

- The host resolves explicit destination first. Use device location only for a permitted nearby request. Resolve market, area boundary version, language, task, platform selection and deadline before any prewarm or network operation. Unknown or disabled markets stop. Intersect market policy, channel capabilities, consent and cooldown. Explicit single-provider and forced-live searches bypass shared snapshots. Broad discovery can reuse approved snapshots for every eligible source.
- The [schema](../development/v2-examples/design/schema.sql) separates markets, areas, terms and policy versions from grants and evidence. One venue denotes one physical branch. Provider listings link through identity proofs. Aliases and individual facts carry provenance. Pool versions and members reference eligible branches. [Reads](../development/v2-examples/design/reads.sql), [guards](../development/v2-examples/design/publication.sql) and [publication](../development/v2-examples/design/publish.sql) are experiments for disposable databases.
- Use the [shared API](v2-api.md) and [OpenAPI specimen](../development/v2-examples/design/openapi.json) for public reads. Private preferences, dietary constraints, favorites, spending, points, receipts, wait monitors, precise coordinates and account state stay in the personal workspace. Keep provider sessions and payment or hold tokens out of model inputs.

## Single restaurant

1. Extract a public name privately from text or a photo. For URLs validate original market, host, path and redirects. Prefer a verified provider ID. Resolve geography and cuisine separately. Ginza, 銀座 and 긴자 can denote one area while the station has a distinct ID. Map 寿司, 壽司, sushi, 스시 and 초밥 to one category. Keep subtype constraints.
2. Preserve original spelling. For n1 apply NFKC, casefold, NFC, whitespace collapse and trim. Reject controls, blank and oversized inputs. Generate at most eight distinct variants. Pin Unicode and dictionary versions. Dual-read during upgrades, backfill and review collisions before retirement.
3. Support ja, zh-TW, zh-CN, en and ko independently of destination. Preserve existing th support. Keep branch names, numbers, floors and Korean 본점 or 지점. Use composed Hangul, spacing, initials, kana, romanization, Chinese conversion and OCR as retrieval hints. Keep unverified forms request-local. Prefer an evidenced translation next to the original, otherwise answer in the requested language with the original name.
4. Apply area before truncation. Check independent branch evidence. A matching phone cannot override conflicting geography, mall, floor or branch. Ask for clarification on ambiguity. Keep unmatched restaurants eligible without transferring another listing's facts. On missing evidence request permitted live details or state uncertainty.
5. Keep licensed former names after renames. Treat moves as uncertain, mark closures and reverify reopenings. For false merges revoke the proof, separate aliases and facts and rebuild affected pools. Membership cannot prove identity.

## Candidate discovery

Key the reusable set by market, area and boundary, cuisine, meal and strategy version. Only trusted publishers populate it from approved sources. The first user's budget or personal filters must never shape the shared population. Sample across price bands, missing prices, unrated venues, sources and geography after branch deduplication. Track source gaps. Never require a persistent Muse background process.

Read one projected page. Recheck actual boundaries after broader-area fallback. Apply private exclusions, taste and ranking in the host. Preserve hard constraints on every fallback. Treat missing allergen evidence as unknown and avoid safety assurances. Verify finalists against permitted live sources within a common deadline. Fill rejected positions from the next candidates. Keep comparison and pagination on the same branch IDs with per-session seen tracking. If incomplete, supplement narrowly or return fewer results with uncertainty. Disable reuse independently of live discovery.

## Live offers and personal records

Bind one request to expected listing, plan, party, local time, IANA zone, offset and UTC instant. Reject nonexistent times and disambiguate repeated times. Compare instants. Require valid checked_at and expires_at, matching provider ID and fresh evidence. Separate exact, nearby, request, waitlist, full, late and unknown. Compare integer minor units with currency, tax, fees, tips and per-person or party basis. Do not promise budget compliance with incomplete totals.

Use an immutable record_id and version. Deduplicate only within a provider and known account using a nonempty confirmation number. Preserve ambiguous records. Require confirmed linkage for replacement numbers. Lock and atomically replace private state, check selection version and target reminders by ID. Reconcile uncertain outcomes via original receipts before any retry. Route changes and cancellations to the original channel. Monitoring requires separate permission, expiry, rate limits and a stop control. Notifications confer no booking authority.
