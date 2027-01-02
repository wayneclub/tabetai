# Food learning quality and review queue

The canonical authoring registry and the installed food database remain the
single authorities. The learning audit creates an offline inventory and a
bounded review queue. It does not grant review authority, change search or
ranking, create a second knowledge database or send an external request.

## Reproduce the exact release measurement

```sh
python3 tools/food_culture_audit.py --learning-report --as-of 2027-01-02T08:32:58Z
python3 tools/food_culture_audit.py --learning-report --as-of 2027-01-02T08:32:58Z \
  --review-queue-limit 20 --review-queue-offset 0
python3 -m unittest discover -s tests -p 'test_food_learning_quality.py' -v
```

The existing command without flags retains its original P5 validation and
identity counts. The version-1 `knowledge_inventory_not_accuracy` envelope
requires an explicit offset-aware as-of instant. The report binds actual
runtime DB SHA-256 and catalog revision, not a configured version string.
It opens the bundled catalog through the normal verifier before counting
SQLite rows; a changed database, inconsistent source-frame denominator or
changed pilot claim digest fails the report. Queue pages are capped at 40;
no review candidates are emitted by default. The whole source-frame count
remains invariant across pages. This adds no runtime or installed dependencies.

The 2027-01-02T08:32:58Z measurement used released v2.2.2, commit
`9555be7980bbb529d0df375a0da3893ad1c00553`, bundled catalog revision 8,
SHA-256 `7cc9f7ec427a9b6d5cd1d22d150689877e42fd45fcf8f5f6d6f9174e680a2c2f`.
The unchanged KFPI workbook-derived reference frame has 800 distinct native
names and item codes. Its original artifact SHA-256 is
`ea232cbba70390ba60844deda334912727eb0628df76ef7ceced6ecda5276938`.
The current exact Korean locale lookup, without folding, produces:

| Mutually exclusive identity state | Rows |
| --- | ---: |
| One canonical typed dish or beverage identity | 124 |
| Multiple canonical typed identities | 0 |
| A search route without a typed dish or beverage identity | 5 |
| Other identity class, not a typed dish or beverage | 8 |
| No exact locale identity | 663 |
| Total source rows | 800 |

An isolated candidate Muse build preserved the exact 404-file manifest
(SHA-256 `71e7d9b7bafa523dabf32ab19f4ae3645ebb331c2bf84d3f1cac858b57f487b0`),
including the same food DB. The normal installed `food resolve` entry point
reported KR 떡국 `not_found`; JP 雑煮, TW 湯圓 and US Pumpkin pie `resolved`
with `names_only` evidence. This is an offline identity check through the
consumer path, not venue discovery, a host screen or a comparative win.

The 676 remaining rows form a pending identity-review queue, not a set of
676 newly asserted dishes. A source record and canonical ID are different
things; neither a partial overlap nor a foreign generic translation licenses
an exact alias. Historic collisions and draft-only mappings are prioritized,
followed by existing search routes lacking a typed identity. Each page has
stable source item codes, source row digests, current reference IDs, and its
pending status. Review the full source row, native dish boundaries and approved
crosswalk; keep ambiguous or broader terms pending. For example, the KFPI
source lists 떡국 as item 113 (row 116), but the installed catalog lacks its
exact typed identity. The draft candidate is not license to alias all tteok,
rice cake soup variants, or restaurant menu labels. Likewise a meal set with
간장게장 is not interchangeable with the standalone dish simply because its
name contains the dish. Review exact identity, not token overlap.

The existing eight-name convenience probes are JP 4/8, KR 4/8, TW 6/8 and
US 2/8. These are source-scoped identity diagnostics, not national cuisine
understanding or recommendation accuracy. The other 10 routing markets do
not have these source frames; no denominator or zero-coverage assertion is
inferred for them. Before publishing a market coverage claim, freeze a new
versioned, independently chosen finite frame and label classes; report
verified numerator, eligible denominator, ambiguous/unknown, and held rows.

### Evidence tiers and freshness

At the same exact as-of instant, the bundled provisional observations are
JP 1, KR 1, TW 2, US 1; all five fall inside their admission windows. The
reviewed SQL claim and receipt tables are absent in this schema-2 release
(physical reviewed rows = 0). The frozen P5 pack separately holds 70 draft
claims from 20 reference-only sources and 16 operator case candidates across
16 source families, with zero independently human-reviewed cases. These counts
are not additive measures of deployed culinary knowledge.

The audit partitions provisional claims by temporal admission: start inclusive,
expiration exclusive; `current` means the source-checked admission time
window only. It does not mean matching date, place, occasion, restaurant or
menu, and never means safe for an allergy. Reviewed SQL counts are physical
rows, not an as-of active-claim or independent-human-quality measure.

`trend_snapshots` counts bundled search-interest records and classifies the
recorded date window with inclusive expiry, using the declared UTC audit date.
These do not represent today's live trend feed, actual sales, current dishes
at a restaurant, or review-posting frequency. On this release the recorded
learned date is 2026-12-30 and expiry is 2027-02-13 for all four: JP 4, KR 2,
TW 1, US 0 rows. A present zero-row file and a missing file (rows null) are
distinct; expired and future-dated files retain their historical count but
are not current. The existing domain gates still decide whether a specific
row is eligible for runtime guidance.

## Bounded new source re-observation pilot

The developer-only [pilot packet](../../evals/food/learning-v1/source-pilot.json)
records five official-source attempts on 2027-01-02 UTC: four public source
pages opened as text and one Taiwan page accessible only in a search excerpt
(the full-page open failed). Every proposed observation is bound to an exact
existing draft claim digest. Source checks are narrow, original factual
paraphrases with URLs, publisher, locator and explicit next-review conditions;
no raw HTML, workbook, images, source prose or provider review or menu payload
was downloaded or retained by this pilot. The raw content digests are null,
not hashes of an excerpt presented as HTTP bytes. All five are reference-only;
none is independently human reviewed or admitted. The pilot itself is a
versioned developer record, not a second runtime claim authority.

- JP control: the [MAFF Tottori record](https://www.maff.go.jp/e/policies/market/k_ryouri/search_menu/1698/index.html)
  corroborates the frozen regional red-bean zoni occasion and its local
  exceptions. Do not collapse the draft Tottori identity into generic zoni.
- KR: the [RDA press release](https://www.rda.go.kr/board/board.do?dataNo=100000800621&mode=view&prgId=day_farmprmninfoEntry)
  adds independent source support to the draft tteokguk/Seollal relation.
  Native identity and stock variants need review; a general cultural
  association does not establish a restaurant menu or dietary compliance.
- TW: the [MOA winter-solstice page](https://www.moa.gov.tw/ws.php?id=2507794)
  identifies a second customary occasion for tangyuan. Its underlying sources
  are credited publications; review rights and an exact occasion identity
  before authoring a new scoped claim. A separate page on yuanxiao versus
  tangyuan could not be opened: no finding or automatic alias change is
  authorized. Treat the installed zh-TW yuanxiao alias as an identity-review
  question, not a proven synonym or error from this unavailable source.
- US: the [NPS historical article](https://www.nps.gov/articles/000/traditional-thanksgiving-cooking.htm)
  corroborates the pumpkin-pie holiday association in its historical context
  without generalizing to all US regions, present-day tastes or menu supply.

These sources add useful review leads, not new production assertions. Raw
acquisition and exact source-rights receipts remain a separate authorized
step. Do not alter the frozen P5 records to improve their measured counts;
create a new versioned candidate ledger only after comparing semantic scope,
reviewing any duplicates, and retaining provenance. The report fails closed
if a referenced draft changed; version or supersede the evidence packet after
rechecking the changed claim, rather than quietly refreshing its hash.

## Repeatable ongoing learning and release gates

The existing weekly food-trends workflow reports this aggregate inventory in
its log after the usual learning/publish steps. No additional live scan, secret,
service or scheduled job is introduced. Existing `daily_learning.py`,
`learn_menu_gaps.py`, `learn_food_trends.py`, `learn_market_trends.py` and
`publish_food_trends.py` continue to own their current panels and feeds. Their
counts do not become independently checked culinary facts. Use the existing
canonical compiler for authorized evidence changes, not a second crawler.

1. Route aggregate failures into distinct queues: identity/alias, scoped
   cultural or seasonal fact, actual branch-menu/time evidence, dietary
   confirmation, and comparable review evidence. Do not persist raw personal
   prompts, private locations, reviews, booking data or account information.
2. Prioritize the known KR, TW, US gaps with JP as control. A source-backed
   candidate needs exact source identity, scope, factual paraphrase, access
   and recheck timestamps, rights basis, digest where actual bytes are
   acquired and permitted, counterexamples, and unresolved identity conflicts.
   A source-only record, stale/withdrawn fact, unsupported identity, or a
   disputed claim remains outside the reviewed release.
3. Have an actual qualified native-market reviewer and a source-rights
   reviewer verify selected rows and record current exact receipts. Never
   substitute an assistant's source observation for independent human approval.
   Use the existing `food_knowledge.py` build/check and review-inventory
   workflows. No automatic promotions happen through this audit. Scope,
   source and freshness changes require renewed review.
4. Freeze an independent held-out evaluation before adjusting the runtime.
   Reuse the food-understanding gates: relevant evidence top 12 on at least
   90% of answerable held-out cases; 100% tested factual reasons grounded;
   zero known hard conflicts/unknown-safety assurances; 95% corrections;
   90% counterfactual direction/invariance. Track verified facts and honest
   abstentions separately. The documented 60-pair 70% preference target is
   new mode versus legacy, not a proof against ordinary AI.
5. For a superiority comparison, require the separate matched-host independent
   evaluation and its full planned, feasible and judged denominators. Only
   publish a comparative result when the predeclared effect, coverage,
   agreement and safety gates pass. Fixture pass counts, source inventory,
   no-response and a missing score never represent measured preference.

The public website may read only a versioned, allowlisted aggregate from this
report (never the detailed review queue). Keep exact pinned catalog/source
frame, as-of instant, market label and metric definition. Display unknown or
not evaluated as such. A rise in typed membership, more review candidates, or
more trend records is not automatically better recommendations or user value.

## Structural graph audit and claim-review pages

The same offline command reports two intentionally separate graph inventories:
`learning.graph_audit.identity_projection` and
`learning.graph_audit.legacy_japan_reference`. It also reports
`learning.claim_review_queue`, with a stable digest for all draft candidates
and a separate bounded page of detailed review records:

```sh
python3 tools/food_culture_audit.py --learning-report --as-of 2027-01-02T11:16:00Z
python3 tools/food_culture_audit.py --learning-report --as-of 2027-01-02T11:16:00Z \
  --claim-review-limit 40 --claim-review-offset 0
python3 tools/food_culture_audit.py --learning-report --as-of 2027-01-02T11:16:00Z \
  --claim-review-limit 40 --claim-review-offset 40
python3 -m unittest discover -s tests -p 'test_food_graph_audit.py' -v
```

The pinned authoring revision and DB hash identify the inspected artifact
and canonical records. The two paginations (Korean identity and draft
claim) are independent, and default to aggregate counts with no review rows.
Claim pages use the same record schemas and authority manifest as the
existing compiler. They expose claim, ledger and source-record digests,
exact ID mappings, unresolved references, typed values, scoped conditions,
evidence locators, original draft confidence and publication blockers.
A fixed as-of instant and unchanged authoring yield the same queue digest
across pages. Source observations are prioritized, then contextual/seasonal
and variant questions, then missing subject identities and specific
ingredient/technique claims; remaining rows follow stable market/ID order.
The ordering is a reviewer worklist, not ranking or confidence scoring.

On the same revision-8 database and the authoring snapshot cited above:

- **Canonical identity projection:** 3,412 nodes, 226 crosswalk rows,
  including 155 canonical self-equivalence rows and 42 without an edge.
  Only 29 non-self directed typed edges (18 broader, 9 narrower, 2 related)
  connect 57 canonical nodes; 3,355 nodes are isolated *in this projection*.
  Crosswalk degree is an identity-mapping diagnostic. It is not a food
  popularity measure and does not represent all parent, locale or context
  relationships. Market breakdowns count configured guide picks with
  crosswalk connectivity, not national cuisine coverage. Exact weak-component
  counts ignore direction only for this structural measurement: 3,383
  components (3,355 isolates, 27 size-two components and one size-three
  component), largest size three. There is no basis here for meaningful
  cuisine-community inference. Market diagnostics report configured guide
  pick counts, isolated/connected picks in the full identity projection,
  touched global components, and induced components/typed links among
  that market's own configured picks. On this pinned snapshot only KR
  has an induced crosswalk link (one link within 44 picks); the other
  13 market pick subsets have no induced links. These are not sampled
  dishes, claim quality, geographic coverage, or recommendation rankings.
- **Legacy Japanese reference:** 202 nodes, 756 source edge rows, 680 unique
  directed typed triples, 76 repeated triple rows and two isolated nodes.
  It spans season, weather, locality, ingredients, service and other types.
  These are historically authored reference patterns, not reviewed SQL
  facts; deduplication for a count does not approve their contents. Its
  exact undirected reachability is one size-200 component plus two
  size-one isolates. The large connected reference component is not
  evidence of reviewed culinary communities or of runtime path authority.
- **Pending editorial claims:** 262 existing draft records across all 14
  registered markets, including the 70 frozen P5 candidates. All 262 have
  tentative confidence, no independently reviewed receipt and a missing
  reviewed freshness window at the audit instant. There are 152 source
  records (139 linked to claims); 146 are reference-only, six carry
  recorded redistribution approval, and four carry recorded content
  digests. The latter are metadata counts, not new source acquisition or
  independent verification in this audit. 257 draft claims lack source
  approval and a content digest; 207 have missing exact subject, object or
  auxiliary value references in the current catalog. A scope region is a
  string in the reviewed schema, so an absent catalog reference for that
  region is reported separately and not counted as a failed foreign key.
  These blocker counts overlap. This audit creates zero review receipts
  or runtime admissions.

The separate [source recheck packet](../../evals/food/learning-v1/source-recheck-v1.json)
adds four narrowly scoped public-text re-observations (AU, CA, GB, SG) on
2027-01-02 UTC. Each points to an existing authored source and exact draft
claim, and retains reference-only status, a locator, an original factual
paraphrase and the next review gate. It does not replace the earlier
five-source pilot, expand the frozen evaluation cases, preserve external
source prose/images, or claim a new content hash or independent review.
It uses the same pilot validator and no new crawler or external model.

The [Graphify project](https://github.com/Graphify-Labs/graphify/tree/v0.9.140)
inspired the distinction between explicit and inferred edges, and
[Obsidian's backlinks and local graph](https://obsidian.md/help/plugins/backlinks)
inspired navigable reverse references. Neither is an implementation
dependency. A source statement, a broader/narrower link, high degree,
an unlinked mention, a probable interpretation, and a reviewed evidence
receipt remain different concepts. No package, model, graph database,
service or public runtime asset is required for this diagnostic. The
existing v3 compiler/receipt workflow, not this report, remains the
publication gate. A future installed claim sharing a draft ID is shown
as a counterpart requiring reconciliation, not as proof that the draft
itself was approved. Detailed draft pages and source rechecks are for
developer review only; they must not be displayed as verified facts on
the public Index or Learning screens.
