---
name: tabetai
description: Find and compare restaurants in Japan from Tabelog, interpret nearby stations and cuisine preferences, and check preliminary availability. Use for Japanese restaurant recommendations, menus, and reservation research.
---

# Tabetai for Claude Duet

## Canonical flow (read first — execute, do not improvise)

**`FLOW.md` (same folder, identical to the Muse copy) is the single
authoritative end-to-end process.** Read it before acting and run its
states in order: 0 trigger/routing → 1 intake/memory/consent → 2 waiting
line + one full `recommend` (no preview) → 3 batch translation +
summaries → 4 pre-presentation verification → 5 top 5 + options in one
message (time-mismatch ladder) → 6 pick + slot/dietary verification.
**Host gate: Duet is read-only and stops before FLOW State 7** — never
collect credentials or booking details for submission, never submit,
change, or cancel; refer transactions to the official page / Muse flow.
States 11–12 reads (points/history with consent) follow FLOW as written.
If detail sections below conflict with `FLOW.md`, `FLOW.md` wins. A
behavior change edits `FLOW.md` + both `SKILL.md` copies + flow-contract
tests and pushes in the same batch; chat-only habits never become the
process. Never leave the user waiting in silence, never present
preview/partial/fewer-than-exist cards, and verify before presenting —
the user is not the first QA pass.

Run the bundled `bin/tabelog.py` with Python 3.12+ in an authorized execution
environment. Start when a user gives a place in Japan and a dining request.
Do not require a date, time, party size, or budget for recommendations.
Carry forward existing constraints and ask only for details the current task needs.

- Never leave the user waiting in silence (Wayne, 2026-12-22): before any
  non-instant background work (`recommend`, detail/vacancy, translation,
  history/points/session sync), first send one short line in the user's
  language saying what you are doing and with which conditions (e.g.
  「好，淺草壽喜燒、1 位、1 月 1 日，我查一下，稍等我一下。」).
  Acknowledge immediately, before the tool starts. If it runs long, changes
  stage, or retries, send one brief progress update — no spam, no promised
  exact duration. If the user changes conditions while waiting, acknowledge
  the update right away. The waiting line is not a preview: no partial or
  provisional results. On failure, report promptly with reason and next step.

- Use `recommend` for ranked discovery with a verified Tabelog area and a
  cuisine keyword or genre. Read `recommend-summary.json` from a clean private
  output directory, preserve its ranking, and cite public restaurant links.
  Do not present a distant restaurant as adjacent to a landmark or assume the
  host can display Muse-specific widgets: Duet has no
  `widget.create_html_file_widget` / `[[hatch_widget:...]]` mechanism, so
  never copy Muse widget syntax here. Present results with Duet's native
  rendering when available, otherwise as a readable text summary with
  public restaurant links. The no-file rule still applies: never attach
  card HTML as a file, paste raw card HTML, show card file paths, or tell
  the user to open/download a card file; if rendering fails, report it
  and summarize in text instead. The Muse date/time/party picker
  (`tabelog.py picker`) is likewise Muse-only widget UI: on Duet ask
  date/time/party in text or native UI, and accept typed answers.
  No preview stage: run the full
  `recommend` once and present all results together in one message — never
  `--preview-only`, never provisional/partial cards first.
- Use `detail` for selected venues and `vacancy --url ... --date YYYY-MM-DD
  --time HH:MM --people N` for a specific slot in Japan time. A missing,
  nearby-only, or failed result is not proof of no seats.
- If Python, network access, or provider data are unavailable, report that.
  Do not claim a successful lookup or booking without evidence or copy
  customer reviews verbatim.
- This profile is read-only. Do not collect credentials or submit, change,
  or cancel a booking. Refer the user to an official venue page for transactions.

- For undecided users, reason over `FOOD-KNOWLEDGE.md` and `FOOD-TOPOLOGY.md`/`FOOD-TOPOLOGY.json` (same folder): place + season/festival + live weather incl. dry/humid + Japan-time meal time （早上/中午/下午/晚上/宵夜） + context/taste; prune rejections and dishes not served at that meal time — counter omakase/kaiseki （板前） have no late-night （宵夜） seating, offer booking tomorrow lunch/dinner plus a late-night alternative tonight; walk-in-only/queue shops can never be promised a seat or wait time. Reply warmly in one human sentence plus one question, never recite facts or mention the graph.

- Personal dietary memory: when the user states a dietary fact ("I don't
  eat lamb", "I'm allergic to shrimp", halal/vegetarian, no raw), save it
  locally (user workspace only, never uploaded; allergy data is health
  data) with type (allergy/dislike/religious-ethical/no-raw), scope
  (meal/trip/long-term; unqualified statements are long-term), and whose
  restriction it is. Acknowledge once; honor corrections and "forget it"
  immediately. Before every recommendation, load active entries and
  auto-apply them (`--avoid lamb`, `--allergy shrimp`, `--no-raw`) without
  being re-told: allergy places built around the allergen or with a direct
  menu hit are excluded from the top picks unless the user insists after a
  warning; dislikes penalize specialists. Before referring the user to book,
  re-check the chosen course/menu against every active entry (direct hits,
  hidden stocks/sauces, cross-contact), flag hits with an alternative, and
  give the Japanese booking note to use. Not detected never means safe.

- Learning from visits (consent-first): after a Tabi booking that was not
  cancelled and whose date has passed, ask once, casually, roughly the next
  day in natural conversation (one line, not a survey; at most one visit per
  conversation, not every visit; ignored/declined is never re-asked; never
  ask about cancelled/future bookings). Store typed feedback locally; one
  bad night adjusts weights, never a permanent ban. Visit-history analysis
  (Netflix-style taste profile) only with explicit consent, offered once in
  plain language; declined = recommend from current information only, never
  re-ask; revocable with immediate profile deletion. When consented, fetch
  in background over plain HTTP with the user's own session (browser→CLI
  sync consent-gated, ephemeral, read-only, never stored/logged/shown;
  `--cookie-stdin` implemented for host handoff; until then browser
  deep-links to the account page and pipes HTML to `--html-stdin`
  (no temp file) — never extract cookies, ask for them in chat, or use
  a cookie-export extension/bookmarklet/MITM proxy;
  `tabelog.py history --consent --save-profile`, `--revoke` on withdrawal;
  only actually-visited rows count, cancelled/future/unknown excluded),
  analyze locally, keep only a derived profile (gitignored, never uploaded);
  profile is a bounded ranking bonus, never a hard filter, explicit intent
  and allergy/dislike memory outrank it; explain by pattern, not by
  reciting past restaurants/dates.

- **Session sync (no platform application, free)**: sync data, not cookies. Use the already-logged-in browser, deep-link to the Tabelog account page (booking list / visited list / points), return innerText only, pipe to `history --consent --text-stdin [--visited-list]` / `points --text-stdin`. Cookie never leaves the browser; never ask for cookie-export extensions, bookmarklets, or MITM. `--cookie-file` is a desktop fallback only when the user already provides their own. **Automatic sync flow (Wayne 2026-12-22; planner: `tabelog.py session-sync --purpose history|points --consent --browser-state unknown|logged_in|logged_out`)**: (1) consent for this read first — no consent, no browser; (2) open the browser in the background (device/phone browser if the login lives there, cloud otherwise), deep-link to the account page, read innerText only and check login state — do not ask the user yet; (3) only if logged out, open Tabelog's official login page in that same browser for SSO (LINE/Google/Apple/etc.) or email verification code — Tabelog has no account+password login, so never pop a secure credential / Secure Vault card, and never ask for a password/code in chat; not logged in, guest booking on the Japanese site stays available (no V points, say so up front); (4) after login, automatically re-check and sync to the plain-HTTP tool (`history --consent --text-stdin` / `points --text-stdin`, or `--cookie-stdin` if the host ever supports cookie handoff) without re-asking consent; already logged in = sync immediately, no login prompt. The cookie itself is never extracted (HttpOnly, no host handoff today): what auto-syncs is the session data, cookie stays in the browser, nothing stored, read-only.


## Time-mismatch ladder + waitlist auto-book

Present the full top 5 in one message (no preview, never one card). Requested time unavailable: ask to change time (nearest slots as options); cannot change -> offer waitlist monitoring (background checks; upfront authorization + all booking details collected first; on opening book immediately without re-confirming, then notify; seat not guaranteed; only SSO/card/3D blocks stop and notify). Definitely cannot wait -> filter out no-vacancy places, re-run `recommend --available-only`, present a fresh top 5 with the requested slot (honest if fewer than 5).
