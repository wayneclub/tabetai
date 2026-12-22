# Tabi food-understanding system: requirements for the engine builder

Status: requirements from the host side (Karina / Tabi conversation), 2026-12-22.
Audience: the engineer building the food-understanding engine (GPT).
Companion: `food-understanding.md` (design, currently on Wayne's machine; it
must be committed to this repo before implementation starts).

## Why this document exists

The design was extrapolated from Wayne's concept. This document states what
the host actually needs, based on live conversation failures, so the engine
fits the host instead of the host adapting to the engine.

Observed failures that motivate every requirement below:

1. User said "no yakiniku, too greasy"; Tabi suggested sukiyaki, which is
   also greasy. The host reasoned from memory with no knowledge lookup and
   no pruning of rejected attributes.
2. User asked what is good in Tokyo in January; Tabi answered like a report
   ("1-10°C, suitable for: ...") instead of a person. Facts were present,
   human framing was not.
3. Tabi listed only four light options and the user had to ask "any others?"
   Knowledge breadth was the bottleneck, not ranking.
4. Recommendation ignored opening hours and last-order times until Wayne
   pointed it out.

Conclusion: the host must stop improvising food knowledge. It needs a query
system that returns evidence it can reason over and speak from.

## Division of labor

| Area | Host (Karina) | Engine builder (GPT) |
| --- | --- | --- |
| Knowledge content | Authors and reviews: dish variants, ingredients, techniques, regional culture, seasonal/festival facts, sensory attributes | Defines the schema the content must fit |
| Conversation | Tabi persona, question phrasing, rejection handling, human framing, five languages, cards | Nothing; engine never writes user-facing prose |
| Evaluation | Writes cases, blind review, live-store checks | Scoring harness |
| Engine code | Supplies expected behavior and examples | Schema + validator, retrieval, scoring, preference state, pipeline refactor, tests |
| Freshness operations | Seasonal update checklist, source verification | TTL / expiry / downgrade logic in code |

The single critical interface is the knowledge schema. Ship the schema first
(F0-F1) so content authoring and engine work proceed in parallel.

## How the host will use the engine

Conversation flow the engine must support, in order:

1. **Understand**: host parses the user's words into structured intent
   (place, date/time in Japan time, party, craving, rejections, constraints,
   occasion, budget if volunteered). Host sends this to the engine; the
   engine does not parse free text.
2. **Retrieve**: engine returns relevant knowledge with evidence (see output
   contract below).
3. **Propose direction**: host offers 2-4 dish directions in human language,
   with one question. No restaurant search yet unless the user already named
   a dish/place/date.
4. **Search real venues**: existing `recommend` pipeline, constrained by the
   chosen direction and hard limits.
5. **Validate**: engine checks candidates against hard constraints (hours,
   last order, booking rule, allergens, party size, distance/time budget).
6. **Compare and present**: host presents cards; engine supplies scores and
   reasons, host supplies words.
7. **Correct on feedback**: rejection updates preference state at the right
   layer (this meal / this trip / long-term) and re-runs from step 2 or 5,
   never re-suggesting the rejected attribute.

Latency budget: retrieval + planning must not break the existing experience
(preview cards ~1.35 s, full ~4.95 s cold). Knowledge queries are local;
target < 200 ms. If a step needs network (weather, hours, vacancy), it runs
in parallel with search, never serially blocking first paint.

## Interface requirements (what Karina needs)

CLI, JSON in / JSON out, deterministic, offline for knowledge queries:

- `food retrieve` — input: structured intent. Output: ranked knowledge
  items, each with: id, type, label (five languages where available),
  sensory attributes, why-it-fits reasons tied to the intent fields,
  evidence (source, verified date, scope, exceptions, confidence),
  hard-constraint flags, and suggested alternatives if pruned.
- `food plan` — input: intent + chosen direction. Output: search plan
  (provider queries, area codes, time window, filters, budget of requests),
  plus warnings (walk-in only, book early, last order risk, festival crowds).
- `food evaluate` — input: candidate venues/dishes + intent + preference
  state. Output: per-candidate eligibility (pass/fail with reasons),
  scores with component breakdown, and which evidence supports each claim.
- `food preference` — record / read / correct preference state at three
  layers (meal, trip, long-term), local file only, never uploaded.
  Dietary facts stated in conversation ("I don't eat lamb", "I'm allergic
  to shrimp", halal/vegetarian, no raw) are saved immediately as typed
  entries (`allergy` hard-safety / `dislike` / `religious_ethical` /
  `no_raw`, with scope, person — user vs. companion — severity, stated/
  confirmed dates, active/removed status) in
  `~/workspace/tabetai-preferences.json`. Unqualified statements are
  long-term; a single dish rejection stays meal-level with its reason and
  is never promoted to a permanent ban. The host acknowledges once,
  honors "what do you remember / correct / forget it" immediately, and
  auto-applies active entries to every later recommendation and booking
  (`--avoid` / `--allergy` / `--no-raw`) without being re-told. A current
  explicit request overrides a dislike for that meal only; it never
  silently overrides an allergy. Allergy = hard prune (allergen-centered
  places and direct menu/course hits excluded from top picks unless the
  user insists after a warning); dislike = ranking penalty. Before the
  final booking confirmation the chosen course/menu (seat-only included)
  is re-checked against every active entry — direct hits, hidden sources
  (stocks, dashi, pastes, batter/sauces), cross-contact — hits are
  surfaced with an alternative before submitting, and the Japanese
  booking note is shown verbatim. Allergy data is health data: local
  only, never in the repo/cards/demos; only the ingredient in the booking
  note leaves the device.

Output rules the host depends on:

- Every factual claim carries evidence or is marked `unverified`. The host
  must be able to say "usually..., let me confirm" for unverified claims
  instead of stating them as fact.
- Reasons must reference intent fields ("cold + January + Ginza + solo ->
  oden") so the host can phrase one warm sentence from the path, not list
  facts.
- Pruned items are returned with the pruning reason (too greasy, closed at
  that hour, walk-in only) so the host can acknowledge and redirect.
- Unknown is a first-class value. Never fabricate temperature, hours,
  prices, dates, or availability to fill a field.
- Stable IDs and five-language aliases for every entity
  (oden = おでん = 關東煮), so retrieval works in the user's language.

## Knowledge the host needs (content requirements)

Existing assets to migrate, not discard: `FOOD-KNOWLEDGE.md` and
`FOOD-TOPOLOGY.md/.json` (202 nodes, 756 edges) in both host folders.
They have relations but no source/date/confidence fields; migration must
add those fields or downgrade the claim.

P0 — without these, recommendations stay wrong:

1. **Sensory dimensions**, finer than light/medium/greasy: broth body vs
   fat/oiliness (rich != greasy), sweet/salty/sour/spicy/bitter/umami,
   texture, serving temperature, portion, satiety.
2. **Dish decomposition**: broth, sauce, technique, main ingredient as
   separate nodes, so rejecting "sweet sauce" prunes sukiyaki's sauce layer,
   not all beef, and rejecting "greasy" prunes yakiniku and sukiyaki both.
3. **Hard dietary knowledge**: allergens (shellfish, buckwheat, peanut),
   halal certification vs merely no-pork, vegetarian levels (dashi contains
   fish, five pungent spices), pregnancy/children and raw food. Safety
   facts are never inferred.
4. **Service reality parameters**: booking window (how far ahead), seating
   duration, queue type, minimum spend, children policy, accessibility,
   last-order offset, midday break, regular closing day.
5. **Price structure**: lunch vs dinner gap, set-menu inclusions, service
   charge/seat fee/otoshi, seasonal ingredient premiums (matsuba crab,
   matsutake).

P1 — needed for human-feeling recommendations:

6. Regional micro-differences of the same dish (Kanto clear oden broth vs
   Nagoya miso oden; east/west zoni).
7. Pairings: sake/shochu/beer and non-alcoholic options, dessert, fruit
   souvenirs with storage/carrying limits.
8. Trip logistics: last train, station/airport distance, theme-park closing
   and crowd dispersal (Disney, USJ and 8 other parks already in topology),
   luggage storage.
9. Modern/popular layer: new shop formats, SNS-popular items, depachika
   and convenience-store food. Traditional sources do not cover this.
10. Context appetite: weather (hot/cold, dry/humid), season, meal time
    (morning/lunch/afternoon/evening/late-night snack/after midnight) —
    already modeled in the topology; keep and extend with evidence.

P2 — depth: why-it-works technique explanations, history, chef lineages.
Affects persuasion, not correctness.

Coverage: nine regions and their specialties, ramen schools, crab species
by season/origin, seasonal ingredients month by month, fruit varieties,
festivals (New Year, fireworks, cherry blossom, autumn leaves, Golden
Week, Obon, snow festival), theme parks. First pilot (60 variants /
40 ingredients-broths-sauces / 20 techniques / 20 explanations) is depth
first and must be labeled as partial coverage, not full Japan coverage.

## Freshness requirements (not outdated)

Three layers, each with its own update rhythm. Mixing them is how knowledge
goes stale.

| Layer | Contents | Source | Freshness rule |
| --- | --- | --- | --- |
| Static | Dish families, techniques, regional culture, sensory attributes | MAFF regional-cuisine data, MEXT food-composition database, professional publications, reviewed | Annual review; every claim carries source + review date |
| Slow-changing | Seasonal ingredient availability, festival dates, blossom/leaf forecasts, park events, fishing bans | Official announcements (municipalities, JMA forecasts, park sites) | Reviewed each season; festival dates checked for the current year, never reused; blossom/leaf weekly in season; seasonality stored as month + regional offset, not month alone |
| Real-time | Weather temperature/humidity, hours/last order/closing day, vacancy, price, menu | Queried at decision time: weather tool, Tabelog booking pages, venue sites | Weather for the meal date, not today; beyond forecast range (~10 days) use climate averages and label them as averages; vacancy cache 90 s, search 5 min, detail 12 h (existing); hours and price re-checked before booking confirmation |

Every claim must carry six fields: source (official / venue / publication /
inference, four credibility levels), verified date, scope (region, season,
conditions), exceptions, expiry or next-review date, confidence. A claim
missing these is reference-only; the engine must not let the host state it
as fact.

Anti-staleness mechanics the engine must implement:

- Knowledge-base version number + changelog; old versions retained.
- Expired claims auto-downgrade in output (flag for hedged phrasing),
  never silently stay assertive.
- Source conflicts: venue/booking page wins over aggregators; conflict is
  flagged in output, not hidden.
- User feedback never writes back into global knowledge. One rejection is
  personal preference; repeated independent reports of the same factual
  error trigger human review.
- Hard constraints prune before scoring (allergen, closed, no vacancy,
  walk-in-only when a reservation was promised).

## Query behavior requirements

- Prune first, then rank: rejected attributes, allergens, closed-at-that-
  hour, and impossible booking rules remove candidates before scoring.
  Example: omakase counter has no late-night seating; at 23:30 the engine
  returns it pruned with `reserve_next_day` alternative (next-day lunch is
  usually cheaper) plus real late-night options.
- Walk-in-only venues (Jiro-style ramen, yatai, conveyor sushi with queue
  tickets, market seafood bowls) are flagged `walk_in_only`; output must
  state queue/sell-out risk and offer a bookable alternative. The engine
  never marks a seat "secured" without a confirmed reservation.
- Large parties (9+): flag `recommend_phone_first` with the venue number;
  online search still runs; never split into multiple bookings silently.
- Guest booking (no Tabelog account) earns and spends no V points; the
  host must say so before the user chooses. Points balance/expiry come
  from the existing `points` command, not from knowledge.
- Retry ceiling: transient failures retry at most 3 attempts total, then
  report the reason. The engine inherits this; no unbounded retries.
- Search budget: plan output caps provider requests; knowledge retrieval
  must reduce, not increase, Tabelog traffic (rate-limit risk is real;
  429 has been hit).

## What not to build

- No server, no vector database, no embeddings or fine-tuning until error
  evidence from evaluation justifies it (F7 decision, not a starting point).
- No free-text parsing in the engine; the host owns language understanding.
- No user-facing prose from the engine; the host owns tone and language.
- No model-generated facts entering the knowledge base without human review
  and source fields.
- No personal data in the repo: preference state, booking records,
  favorites, sessions stay local and gitignored. Test fixtures are fully
  invented; real booking details never enter tests, docs, or demos.
- No silent behavior change: new recommendation logic ships behind
  evaluation (F6) before becoming default; preview latency must not regress.
- No promising what cannot be booked, no invented hours/prices/dates, no
  English-service promises for venues.

## Acceptance criteria

- Baseline: repo main, 105 tests passing. (A local checkout reporting
  81 tests with 5 failures is out of sync; reconcile before building.)
- 120 evaluation cases authored by the host, including: greasy-rejection
  pruning (yakiniku -> not sukiyaki), rich-but-not-greasy, sweet-sauce
  rejection with oil allowed, January Tokyo solo Ginza -> oden path,
  23:30 omakase -> next-day plan, walk-in-only honesty, 9+ party phone
  first, Disney/USJ day nearby food, crab season/origin, festival crowd
  book-early, allergen hard prune, guest-points disclosure, dietary-memory persistence (lamb dislike stated once is auto-avoided next session; shrimp allergy triggers menu re-check and Japanese note at booking; meal-only override keeps the standing entry; companion allergy not applied to the user; forget/correct takes effect immediately).
- Evidence check: every recommendation conclusion traces to evidence or is
  labeled unverified.
- Counterfactual tests: flipping one intent field (greasy allowed, date
  moved a month, party 1 -> 10) changes the result in the expected way.
- Latency measured on live queries, reported with numbers, not estimates.
- Five-language retrieval returns the same entity for the same intent.

## Implementation order (agreed)

1. Commit `food-understanding.md` design to this repo.
2. GPT: F0-F1 schema (including the six claim fields and three freshness
   layers), validator, legacy FOOD import tool, duplicate/relation report.
3. Karina in parallel: migrate topology/knowledge content into the schema,
   add sources or downgrade, author P0 sensory/decomposition content.
4. GPT: F2-F5 retrieval, plan, evaluate, preference state, pipeline wiring.
5. Karina: 120 cases, blind review, live checks; F6 go/no-go on default-on.

## Feedback loop and visit-history taste profile (Netflix-style, consent-first)

Wayne's requirement (2026-12-22): Tabi should learn like Netflix —
"you watched X, you may like Y" — from (a) casual post-visit feedback and
(b) optionally, with explicit consent, the user's past Tabelog visit
history analyzed in the background. Without consent, recommendations use
only current-conversation information; that is a smaller signal, stated
honestly, never a degraded punishment.

### A. Post-visit feedback (ask once, casually, never nag)

- **Eligibility**: only bookings that actually happened — booked through
  Tabi, not cancelled, visit date passed (Japan time), and not marked
  no-show/changed away. Never ask about a cancelled, future, or
  uncertain booking; if attendance is unknown, the question itself
  confirms it ("昨天那間關東煮有吃到嗎？") and a "didn't go" answer
  closes the loop without penalty.
- **Timing and channel**: roughly the next day, folded into natural
  conversation when the user next talks to Tabi — one casual line, not a
  survey, not a push notification storm. If the host supports scheduled
  proactive messages, at most one gentle next-day check-in per visit,
  merged with any already-scheduled reminder; never a separate nag.
  Skip if the user is mid-task, upset, or has opted out.
- **Frequency caps**: ask about at most one visit per conversation and
  not every visit — sample when the signal is new (first time at that
  cuisine/area/price band, a pick Tabi strongly recommended, or a
  surprising choice). Repeated identical visits need no repeated asking.
  A declined/ignored ask is not retried for that visit.
- **What to capture** (host extracts, engine stores typed): overall
  liked/disliked, what stood out (dish, soup base, texture, portion,
  price-value, atmosphere, service, queue), would-return, and any
  correction to standing preferences. Free text stays local; the stored
  signal is typed (cuisine, sensory attributes, price band, area,
  context) with source `post_visit_feedback`, date, and confidence.
  One bad night is one data point — it adjusts weights, it never becomes
  a permanent ban (same rule as meal-level rejection).
- **Close the loop visibly, briefly**: 「記下來了，下次幫你找湯頭清一點的」
  — then actually use it. Feedback the user never sees applied teaches
  them not to answer.

### B. Visit-history analysis (opt-in only, privacy gate first)

- **Consent before any fetch**: when the user is logged in, Tabi may
  offer once, in plain language: 「要我看你以前去過的餐廳，之後推薦更準嗎？
  只在你自己的 Muse 裡分析，不上傳。」Options: yes / no / ask later.
  No answer = no. Declined = never re-ask unless the user brings it up;
  recommendations continue on current information only, and Tabi says
  so once, without guilt-tripping. Consent is revocable ("不要再用我的
  歷史" / "忘記分析結果") with immediate effect: stop fetching, delete
  the derived profile, keep only what the user separately told Tabi.
- **Fetch (plain HTTP, user's own session)**: same pattern as `points` —
  the user's own Tabelog session cookie read once from
  `TABETAI_TABELOG_COOKIE` / `--cookie-file`, sent only to tabelog.com,
  never cached, logged, or stored; `login_required:true` when absent,
  never invent history. Target: the account's past-booking / visited
  list as JSON or parseable HTML (exact endpoint to be verified against
  the live logged-in page before implementation — do not guess an API).
  Background, rate-limited like other providers (pacing, 429 = stop),
  bounded pages, and only after consent. Guest bookings have no account
  history — say so, don't fabricate.
- **Analyze locally, store the profile, not the raw history**: derive a
  taste profile — cuisine/genre distribution, sensory tendencies (rich
  vs. light, spicy, sweet), price bands, areas, party/context patterns,
  repeat-visit vs. explore ratio, recency weighting — stored locally
  (`~/workspace/tabetai-taste-profile.json`, gitignored, never uploaded,
  never in cards/demos/fixtures). Raw visit list is processed in memory
  and not persisted beyond what the local booking records already hold;
  booking numbers/dates/amounts never enter the repo or shared output
  (existing privacy rule). The user can ask "你從我的歷史學到什麼"
  and get a plain summary, correct it, or delete it.
- **Use it like Netflix, explainably**: candidate scoring gains a
  taste-profile component (bounded bonus like `--prefer`, never a hard
  filter — history must not trap the user in one cuisine; keep an
  exploration share so new genres still surface). Reasons cite the
  pattern, not the raw record: 「你常吃清湯系，這間湯頭應該合你」
  rather than listing past restaurants/dates in chat unless the user
  asks. Explicit current intent always outranks history; dietary
  memory (allergy/dislike) always outranks both.
- **Freshness**: re-analyze only on new consent-scoped fetches (e.g.
  when the user asks, or after several new Tabi bookings), not by
  polling the account with a stored session — the CLI holds no session.
  Profile entries carry `derived_at` and decay with age.

### Division of labor

| Part | Karina (host) | GPT (engine) |
|---|---|---|
| When/how to ask post-visit; casual phrasing, caps, opt-out | ✅ conversation rules in SKILL.md, five languages | — |
| Consent ask, decline/revoke handling, profile summary wording | ✅ | — |
| Feedback signal extraction from chat into typed fields | ✅ host interpretation | schema + storage (`food feedback`) |
| History fetch (plain HTTP, session-once, parser, pagination) | verify live logged-in page shape, privacy review | ✅ `history` command, rate limits, tests |
| Taste-profile derivation (distributions, recency decay, explore share) | define expected behavior + cases | ✅ algorithm + storage |
| Scoring integration (bounded bonus, explainable reasons) | blind-review acceptance | ✅ `food evaluate` component |
| Evaluation cases (feedback applied, consent declined = current-info only, revoke deletes profile, history never hard-filters) | ✅ author + run | scoring harness |

### Acceptance additions

- Feedback asked at most once per eligible visit, never for cancelled/
  future bookings, never repeated after ignore/decline; applied signal
  visible in a later recommendation reason.
- No history fetch without recorded consent; declined/revoked paths
  tested; raw history and profile absent from repo, cards, and logs
  (privacy scan); session cookie never persisted.
- History bonus bounded and non-filtering: a user with all-ramen history
  asking for sushi still gets sushi first; explicit intent and allergy
  rules outrank profile in counterfactual tests.

## Tabelog session sync (browser → plain-HTTP tool), consent-gated

Problem observed 2026-12-22: the user is logged in to Tabelog in the
Muse browser, yet `history`/`points` return `login_required:true` —
the browser session cookie is not visible to the plain-HTTP CLI, which
only reads `TABETAI_TABELOG_COOKIE` / `--cookie-file`. "Auto-sync
cookies" is the requested fix. The CLI side is implemented
(`--cookie-stdin` / `--html-stdin`, tests in `test_session_sync.py`);
the remaining dependency is a host capability that may not exist yet.

### Options evaluated (2026-12-22)

| Option | Can it background-sync? | Verdict |
|---|---|---|
| **Host handoff** (Muse cloud-browser profile, or Muse for Chrome in the user's own Chrome) | Yes, if the host exposes it: host pipes only `tabelog.com` cookies to the CLI on stdin for one invocation, or fetches the page itself and pipes HTML. No new install, cookie never lands on disk/chat. Cloud profile needs one Tabelog login there (phone login does not carry over); Muse for Chrome reuses the desktop Chrome login but not the phone's. | **Best. CLI side done; waiting on host surface.** |
| Own MV3 extension | Technically yes on desktop Chrome: `chrome.cookies` + `cookies` permission + host permission can read even HttpOnly cookies, and a service worker can fetch in the background (`credentials:'include'` attachment from workers is reported unreliable, so explicit cookie read would be needed). But: install friction, scary `cookies` permission + Web Store review, desktop-only (the observed login was on the phone), and no channel to deliver anything into the user's Muse VM — exporting the cookie to a cloud endpoint would be credential exfiltration by design; aggregate-only export still needs a relay Muse does not expose. | Rejected as primary; revisit only if Muse gains an extension→VM channel, and then aggregate-only, never cookie export. |
| Bookmarklet / in-page JS | Cannot read HttpOnly cookies (`document.cookie` excludes them), but same-origin `fetch` rides the session, so it can aggregate in-page and copy only the aggregate. Manual every time, painful install on iOS, CSP/site changes can break it. | Interim manual fallback at most; not background, not auto. |
| Local proxy / MITM | Only by installing a CA cert and routing the phone/desktop through it: captures all traffic, breaks pinning/Cloudflare, huge security liability for a restaurant skill. | Rejected outright. |
| Browser-task data sync (path B below) | Works today in both cloud and device browsers; cost is a browser task (slow, visible on device). Speed it up by deep-linking straight to the account page and returning page HTML to `--html-stdin` — no screenshots, no navigation wandering, no temp file with raw history. | **Interim implementation until host handoff exists.** |

### Hard constraints (non-negotiable)

- A session cookie is a credential. It is never stored (no disk, no
  env persistence, no cache, no log, no chat, no repo, no card/demo),
  never shown to the user or echoed back, and never sent anywhere
  except `tabelog.com` over HTTPS.
- Consent first, per purpose: sync happens only for a read the user
  agreed to (visit-history analysis, V-point balance, login-state
  check). Standing consent for history does not authorize other reads;
  revocation stops sync immediately. No consent = no sync = current
  `login_required` behavior.
- Read-only scope: a synced session may only GET account read pages
  (history, points, login state). It must never submit/change/cancel
  a booking, redeem points, or POST anything — those stay in the
  browser after second confirmation (existing rule; also Cloudflare
  `__cf_bm` and JP-site plain-HTTP drops make blind POST unsafe).
- No extraction hacks: never read/decrypt the Chromium profile cookie
  store, never bypass HttpOnly, never ask the user to paste cookies
  in chat. If the host offers no sanctioned handoff, the cookie does
  not move — see fallback.

### Preferred path A — host-mediated ephemeral handoff (if available)

If/when the host (Muse browser) exposes a sanctioned way to hand a
site's cookies to a local tool:

1. Host checks login state in the background first; already logged in
   = no browser shown, no re-login ask.
2. On a consented read, host obtains only `tabelog.com` cookies
   (domain-scoped, no other sites) and passes them to the CLI
   in-memory only — stdin or a one-shot env var for that single
   process invocation, never argv (visible in process lists), never
   a file. CLI surface implemented: `--cookie-stdin` on
   `points` / `history` / `booking-check` (mutually exclusive with
   `--cookie-file` / `--html-*`); value read once, held in one
   variable, dropped at process exit.
3. CLI sends it only to `tabelog.com`, does not follow redirects to
   other hosts with the header, strips it on any cross-host redirect,
   and never logs headers (existing points/history pattern).
4. TTL is the single invocation (seconds). No daemon, no refresh
   loop, no polling the account. Next read re-syncs from the browser
   the same way — that is the "auto" in auto-sync: the user never
   copies anything, and nothing persists between runs.
5. Failure modes stay honest: expired/absent session →
   `login_required:true` + offer official login in the Muse browser;
   429/403 → stop, no retry storm; never invent history/balance.

### Fallback path B — sync the data, not the cookie (works today)

Until path A exists, the browser task (already logged in) fetches the
authenticated page itself and pipes the HTML to the CLI parser on
stdin (`--html-stdin`, implemented; `--html-file` remains for parser
validation with saved fixtures). Deep-link directly to the account
page (one load, no screenshots) to keep it fast and unobtrusive.
The cookie never leaves the browser; the CLI still does parsing,
visited-only filtering (cancelled/future excluded), and local
aggregation. Same consent gate, same read-only scope, same
no-raw-history persistence. This is the interim implementation and
the permanent fallback if the host never exposes cookie handoff.

### Existing path C — user-provided cookie file (unchanged)

`TABETAI_TABELOG_COOKIE` / `--cookie-file` remain for users who
explicitly provide their own; read once, never stored, never asked
for in chat. Auto-sync must not silently write such a file.

### Acceptance

- No consent → no sync, no fetch (tested); revoke → sync stops and
  derived profile deleted.
- Cookie value absent from disk, logs, process argv, chat, repo, and
  test fixtures (privacy scan + a test asserting `--cookie-stdin`
  input never appears in output/errors).
- Domain scoping: only `tabelog.com` cookies requested/sent;
  cross-host redirect drops the header (tested).
- Read-only: synced session cannot reach any POST path (code review +
  no such CLI surface).
- Logged-in browser + consented `history` returns visited-only
  aggregate without showing a browser or asking for cookies;
  logged-out returns `login_required` and the normal login options.


### Automatic sync flow (shipped 2026-12-22)

Wayne's flow: open the browser, check login, ask the user to log in
only if logged out, then sync automatically. Implemented as a
deterministic planner (`src/tabetai/providers/session_sync.py`, CLI
`session-sync --purpose history|visited-list|points|login-state
--consent --browser-state unknown|logged_in|logged_out [--browser
auto|device|cloud] [--host-cookie-handoff]`, tests
`test_session_sync_flow.py`): consent gate first (no consent = no
browser), background deep-link login check from innerText markers,
login ask only on logged_out and only when the user wants member
features (guest booking on the Japanese site remains available
logged out, no V points): open Tabelog's official login page in
the browser for SSO or email verification code — Tabelog has no
account+password login, so never pop a secure credential /
Secure Vault card; never chat passwords/codes, post-login automatic re-check + sync to the
plain-HTTP tool without re-asking consent, already-logged-in syncs
immediately. Sync transport stays innerText (`--text-stdin`, cookie
never leaves the browser) until a host cookie handoff exists, when
`--host-cookie-handoff` switches the same flow to `--cookie-stdin`.

### No-platform route (shipped, personal/free distribution)

Wayne's constraint: no applying to any platform; personal development,
free mutual-aid for everyone. Evaluated:

| Route | Verdict |
|---|---|
| Browser envelope sync (`--envelope-stdin`, see below) | **Shipped as default (v2, 2026-12-22).** Supersedes innerText as default; innerText (`--text-stdin`) remains fallback. |
| User-exported cookie file (`--cookie-file`) | Kept as desktop fallback only. Export needs an extension (scary permissions, desktop-only, credential handling); never ask users to install one. |
| Local tool reading/decrypting browser cookie DB | Rejected: fragile, desktop-only, credential extraction. |
| Bookmarklet / in-page JS | Rejected as primary: cannot read HttpOnly cookies, painful iOS install, manual every time. Same-origin fetch aggregation is possible but worse than innerText sync. |
| Saved HTML (`--html-file`/`--html-stdin`) | Kept as fallback. |
| Host cookie handoff (`--cookie-stdin`) | Interface ready if a host ever offers it; not required, not applied for. |


### Envelope sync v2 (shipped 2026-12-22, supersedes innerText default)

Re-examined at Wayne's challenge ("your limit is not only this").
Verified again: the Muse host exposes no cookie handoff in its
browser/privacy docs, and the browser planner has no in-page JS
evaluation (measured 2026-12-22 on a public Tabelog page: navigation
returns structured page content/text/screenshots only, no raw
HTML/status, no same-origin `fetch(credentials:'include')`). No
`javascript:` URL or other bypass is used. So the cookie still cannot
move — but innerText was losing real information, and that part is
fixable today:

- **One browser task, not two/three.** The planner
  (`session_sync.py`) now emits a deterministic `browser_plan`:
  login check and collection happen in the same task (already logged
  in = keep collecting, never end the task to re-plan), and combined
  purposes (`--purpose points+history`, consent for each) share that
  one task and one envelope. Previously: check task -> re-plan ->
  sync task, per purpose.
- **Structured envelope instead of bare text.** Per page:
  `final_url`, `title`, `visible_text`, `links[{text,href}]`,
  optional `rows` (cell arrays), `purpose` tag. This restores what
  innerText dropped: hrefs for 次へ pagination (history ≤5 pages in
  one task) and 行った visited-list discovery (reviewer id discovered
  from the page link, never guessed, never printed), row structure
  (rows parse before free text; no neighbouring-row status bleed),
  and the final URL (login redirects detected, not misparsed as an
  empty history).
- **CLI validation before parsing** (`providers/envelope.py`,
  `--envelope-stdin` on `points`/`history`): Tabelog hosts only
  (`tabelog.com`/`s.tabelog.com`/`yoyaku.tabelog.com`), HTTPS only,
  2 MiB envelope cap, per-purpose page caps (history 5, points 2),
  purpose tagging (combined envelope serves both commands, other
  purpose's pages skipped), de-duplication of pages/rows/visits,
  unknown fields dropped (cookie/token-shaped fields never echoed).
  Output adds only counts/booleans (`sync.*`,
  `more_pages_available`); hrefs and raw text never print. Raw
  envelope is never stored or logged; visited-only filtering and
  aggregate-only profile are unchanged.
- **Login routing fixed:** the planner previously offered
  `secure_credential_card` when logged out, contradicting the
  no-password-login rule. It now offers only `sso_in_browser` /
  `email_verification_code_in_browser` with the full SSO provider
  list, and a regression test asserts the card never appears in any
  planner state/purpose.
- Fallbacks unchanged: `--text-stdin` (innerText), `--html-*`,
  user-provided `--cookie-file`, and `--cookie-stdin` if a host ever
  offers handoff. This is still data-sync, **not** plain-HTTP account
  fetching; do not claim otherwise. Remaining limits: a browser task
  is still required per consented read (slower than HTTP, visible on
  device), envelope quality depends on the browser returning links/
  rows faithfully, and logged-in page layout remains unverified
  against a real account (parse warnings stay honest).

### Email verification code: can the CLI mint its own session?

Researched 2026-12-22 from official public docs only; no code was
sent, no login attempted, no blind POST. Conclusion: **not
implemented, and not a sound path to V points/history today.**

- Japanese site: login is linked-account SSO selection. Email enters
  only *after* SSO, as registration verification （仮登録メール URL on
  PC/smartphone web, 認証コード in the app); if the email is already
  tied to an existing account, Tabelog mails a notice telling the
  user to log in with their previous auth method
  (help.tabelog.com 新規登録できない）. There is no standalone
  email-code login that mints a Japanese-site account session.
- Inbound/multilingual: email + verification code is the
  login/sign-up flow *inside reservation* and in the multilingual
  app (support.tabelog.com "How do I log in or sign up?", Tabelog EN
  FAQ), tied to guest details, mandatory payment method and the
  ¥440/person system fee. Official docs give no public form/API
  contract for a CLI, and no evidence that an inbound mail-auth
  session can read Japanese-site V points
  (`/setting/tpoint/history/`) or visit history — that scope is
  **unverified**, and assuming it would be guessing.
- Even if a form POST worked mechanically, the CLI would have to
  receive the code and hold the resulting session cookie — a stored
  credential, contradicting the never-store rule — plus CSRF/bot
  defences make blind POSTs fragile and indistinguishable from
  credential automation. The code also belongs on Tabelog's own
  page in the user's browser (existing rule).
- Verdict: email code stays a browser login option on Tabelog's
  official page, followed by envelope sync. Revisit only if Tabelog
  publishes a sanctioned auth API/OAuth, or a real-account test (with
  the user's explicit consent, in their browser) proves an inbound
  session reaches points/history — and even then via envelope, not a
  CLI-held cookie.

### Optional advanced routes (evaluated, not default)

| Route | Verdict |
|---|---|
| iOS Shortcut / userscript returning aggregate only | Technically possible (same-origin fetch rides the session; aggregate-only export avoids cookie export), but manual every time, painful iOS install, CSP/layout fragility, and no channel into the user's Muse VM except copy/paste. Worse than one envelope browser task. Not built; revisit only if Muse gains a sanctioned device->VM channel. |
| Local companion app (desktop) | Could fetch with the desktop browser's session and return aggregates, but desktop-only (login often lives on the phone), install/signing burden for friends, and credential-adjacent permissions. Raises the install bar Wayne rejected. Not built. |
| Envelope sync (above) | Default. Zero install, zero application, works where the login lives. |
