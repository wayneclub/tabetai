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
