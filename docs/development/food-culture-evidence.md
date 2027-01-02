# P5 culture evidence and public menu diagnostics

Status: **first source-backed draft tranche; no reviewed knowledge publication, independent human gold, or superiority result.**

## Measured boundary and denominators

This work is based on `7a6e8e160e206894d3136a7da0e672e3ecdeeb1a`,
bundled catalog revision 8. The developer-only [coverage snapshot](../../evals/food/culture-v1/coverage.json)
contains the exact database and acquired artifact hashes, observation date, measurement definitions,
and unavailable-source outcomes. No national cuisine has a known exhaustive denominator.

| Scope | Measured |
| --- | --- |
| Original imported draft graph | 4,231 claims; 3,624 entities; 332 sources. 3,551 draft, 643 reference-only, 37 quarantined, **0 reviewed**. |
| New first-party evidence | 70 atomic claims, 46 draft entities, 20 distinct source URLs. JP 16 / KR 18 / TW 24 / US 12 claims. |
| New combined draft graph | 4,301 claims, 3,670 entities, 352 sources; 3,621 draft, 643 reference-only, 37 quarantined, **0 reviewed**. |
| KR KFPI menu guide | 800 distinct Korean native names and item codes in the previously acquired workbook. 124 distinct rows uniquely match a typed canonical name (15.5%), none ambiguous, 676 without typed match; five of those have search-only references. |
| TW MOA rural specialty dataset | Actual public CSV contained 107 data rows and 107 nonempty food-feature fields, but **zero** nonempty food-month fields. Not a food-identity or season-coverage denominator. |
| JP / KR / TW / US small curated probes | 4/8, 4/8, 6/8, 2/8 exact native typed identity matches respectively. These 32 mixed culture/venue labels are deliberately selected developer diagnostics, not population samples. |
| Public menu candidate cases | 16 cases across 16 operator source families (4 per market), zero human-adjudicated, zero evaluated model arms. |

The KR membership measurement uses the existing indexed catalog with
`lookup(name, locale="ko", folded=False)`, only typed dish-family, dish-variant,
and beverage references; canonical IDs are deduplicated per source row. A search-only
concept or ingredient/seasoning match does not pass this narrower criterion. Other
audits use a broader union and are not comparable. A known Korean term may therefore
have a search route despite absence of a typed identity. None of these numbers measures
culinary accuracy, correct variants, ranking quality, food safety, or completeness.

The 70 first-party claims are **draft and source-scoped**. They add no lexical
admissions or reviewed claim assertions. The v2 authoring compiler validates and hashes
the source authority, but a new artifact source digest alone is not permission to
expose these draft claims. P2 reviewed-ledger requirements apply independently.

## Culture evidence and review

The new assertions are in the existing market regional-candidate ledgers, not a new
production catalog. The generated [review packet](../../evals/food/culture-v1/review-packet.md)
groups each claim by source with the primary URL, title, precise locator, consultation
timestamp, rights, typed IDs, scope and caution. Its manifest binds every candidate
claim and source record to a SHA-256 of its canonical JSON (and every file in the packet
to its byte hash). The source consultation timestamp is the batch evidence record time,
not a claimed timestamp returned by the publisher. The packet is a review projection;
edit only the canonical authoring ledger and regenerate affected review material,
never create a second source of truth.

Representative first-party relations:

- Korea: [traditional drinks](https://english.visitkorea.or.kr/svc/contents/infoBscView.do?menuSn=206&vcontsId=140731)
  distinguish sikhye, sujeonggwa and makgeolli ingredients; [weather and food](https://english.visitkorea.or.kr/svc/sp/HallyuNew/contentsView.do?dataSetId=70&vcontsId=230364)
  supports rainy-day jeon as a cultural association; [samgyetang](https://www.korea.net/NewsFocus/Culture/view?articleId=138749)
  is associated with summer Boknal observances despite its hot serving temperature.
  [Seollal foods](https://english.visitkorea.or.kr/svc/contents/contentsView.do?vcontsId=231916)
  and [Chuseok foods](https://english.visitkorea.or.kr/svc/contents/contentsView.do?menuSn=219&vcontsId=231126)
  are separate lunar traditions; do not fix their Gregorian dates or make health claims.
- Taiwan: [mango seasons](https://fae.moa.gov.tw/map/food_item.php?id=103&type=AS03)
  and [pineapple cultivars](https://fae.moa.gov.tw/theme_data.php?id=4310&sub_theme=knowledge&theme=topics)
  support **cultivar-specific** approximate windows, not a universal fruit or restaurant
  season. [Festival customs](https://www.tad.gov.tw/m1.aspx?sNo=0020552) distinguish Lantern,
  Dragon Boat, Mid-Autumn and Lunar New Year foods. [Tea Research Station](https://www.tbrs.gov.tw/theme_data.php?id=3778&sub_theme=agricultural_news&theme=news)
  describes a qualitative floral aroma, not floral ingredients or a numerical rating.
  [Kinmen distiller](https://www.kkl.com.tw/tc/about04.aspx) identifies sorghum mash and
  wheat starter at that producer, not a universal finished-bottle allergen decision.
- Japan comparator: MAFF [Tokyo ozoni](https://www.maff.go.jp/e/policies/market/k_ryouri/search_menu/2449/index.html)
  and [Tottori azuki zoni](https://www.maff.go.jp/e/policies/market/k_ryouri/search_menu/1698/index.html)
  are distinct regional examples, not definitive recipes for all households; the
  [amazake variants](https://www.maff.go.jp/e/policies/market/dento_syoku/bunrui/inryou.html)
  distinguish rice-koji and sake-lees forms without a zero-alcohol product guarantee.
- US: the [NPS Ojibwe history](https://www.nps.gov/articles/000/home-of-the-ojibwe.htm)
  is specific to the Apostle Islands community and historical practice, not all
  Indigenous nations; [South Dakota WIC seasonal produce guidance](https://www.sd.gov/wic?id=kb_article_view&sysparm_article=KB0041262)
  uses a consumer table and does not measure local harvest or menu supply;
  [2025 whisky standard](https://www.govinfo.gov/content/pkg/CFR-2025-title27-vol1/pdf/CFR-2025-title27-vol1.pdf#page=91)
  concerns mash grain, not finished drink allergy status or today's legal certification.
  [Chicory coffee](https://www.nps.gov/articles/000/coffee-rationing-on-the-world-war-ii-home-front.htm)
  and [South Carolina sweet tea](https://agriculture.sc.gov/wp-content/uploads/2024/01/SpecialtyFoodCatalog2023_digital.pdf#page=7)
  offer regional drink associations, not individual preference.

### Mandatory review before promotion

For each claim, an independent qualified market-language reviewer must verify the exact
source and scope, identity equivalence, regional/temporal qualification, exceptions and
type of evidence. An independent rights reviewer must confirm the **actual acquired
artifact** and allowed derivative/redistribution scope (including third-party exclusions);
record source hashes, dates and a durable review receipt. The fact that a government
site is publicly accessible is not a grant to reproduce its content, and the fact
that a source is an operator is not a guarantee of recipe completeness, live stock or
safe modifications. Never bulk copy menus, recipes, protected photographs, descriptions
or unneeded contact fields. Every P5 source remains reference-only, with no purported
source snapshot hash. The existing Korean workbook and government open data catalogue
grants have separate scopes and are not blanket permission elsewhere.

No human reviewer has accepted these assertions yet. Draft entities, including sikhye
and sujeonggwa where existing core search concepts already exist, may require mapping
or merging with established IDs; new typed draft identities must not shadow existing
search concepts. A prepared food used as a component may need a typed reviewed
relationship rather than automatic ingredient equivalence. Do not admit new aliases
or create another canonical identity merely because names appear similar.

**Conflicting ingredient lineage:** the legacy `claim:draft:02a77bb01715f240dce8dbd1`
(`beverage:junmai_ginjo uses_ingredient ingredient:wheat`, source
`source:draft:1f966bfbbd43fd4332f49df2`, locator `/claims/270`) conflicts with
the [National Tax Agency's description of junmai-ginjo ingredients](https://www.nta.go.jp/about/organization/fukuoka/sake/seizouhou/pdf/02_en.pdf#page=1).
[Conflict queue](../../evals/food/culture-v1/review-conflicts.json) records this and
other related legacy claims awaiting adjudication; they must remain excluded from
reviewed publication. The existing imported records remain unchanged for provenance,
not endorsed. The candidate source does not establish allergen absence, and this work
does not change user-facing exclusions or infer gluten-free safety.

## Independent menu case candidates

The [frozen case pack](../../evals/food/culture-v1/manifest.json) contains original
case prompts, short factual expected/prohibited conclusions, and independent operator
source URLs grouped by operator domain. Every product is scoped to the published branch,
market, or catalogue; some sources use a first-party indexed excerpt because the
live page loads content dynamically. Such sources require rechecking before any
independent evaluation. No current dates, prices, seats, account details, whole
menus, screenshots or proprietary text are retained. A single positive ingredient
cannot prove absence of other ingredients; no case can certify allergy, vegan,
halal or alcohol safety. These public named-operator cases are **development**
diagnostics (not a sealed test) and must never be copied into culture authoring.

The pack validates one source family per case, manifest digests, case/judgment
denominator, all pending human review statuses, and no operator source-domain overlap
with the canonical authoring JSON sources (subdomains included). Domain separation
does not prove unrelated corporate ownership; independent reviewers should check
that too. Public examples are visible to any model or developer, so do not advertise
performance on these as blind generalization.

The separate comparator evaluation protocol should sample independent restaurants
and source families across the markets, freeze held-out clusters before tuning,
keep hidden judgments outside runtime/authoring and public fixtures, and use
independent bilingual raters plus adjudication. Keep source evidence and rights
per claim. Compare identical user constraints, date/time/location and observed
weather, Search, Maps and optional Gemini/AI Overview as separate arms, report all
attempts, unknowns and failures, and publish clustered confidence intervals and
risk gates. Do not use Google Search snippets, Maps cards or menu data as bulk
training content. Zero blind outcomes and zero real booking actions are claimed
here.

## Reproduction and next gate

```sh
python3 -B tools/food_culture_audit.py
python3 -B -m unittest discover -s tests -p test_food_culture_evidence.py
python3 -B tools/food_knowledge.py build-draft --out /tmp/tabetai-culture-review --as-of 2027-01-02T01:22:30Z
```

The build result is quarantine/draft, 0 validation errors. Runtime measurement
reports the currently bundled DB hash and recomputed exact membership; the
historical 124/800 snapshot is only asserted when the DB hash is unchanged.
The compiler/release owner must regenerate canonical bundled artifacts from the
combined authoring authority after merging concurrent work. Do not regenerate or
push separately from this draft tranche.

Open remaining work: obtain an independent Seoul menu CSV with verifiable row and
venue counts ([catalog](https://www.data.go.kr/data/15097004/fileData.do); no count
was verified here), resolve temporary TFDA food composition CSV HTTP 503
([catalog](https://data.gov.tw/en/datasets/8543)), acquire exact licensed
[USDA FoodData Central](https://fdc.nal.usda.gov/) records if useful, and organize
independent review and the sealed menu benchmark. A source may be correct about
composition yet say nothing about cultural suitability. No verified current trend
observations were acquired. A future trend record needs a defined geography,
time window, representative panel, source methodology, observed eligible
denominator, freshness and rights; do not turn static tourism storytelling,
old popularity numbers, or normalized search interest into current restaurant
demand. The project still lacks per-market reviewed coverage denominators, and
cannot claim to outperform Google without the independent comparison.

## Initial source-checked provisional runtime subset (2027-01-02)

This small **provisional**, independently source-checked but not independently
human-reviewed subset is separate from the frozen P5 review packet and from
reviewed knowledge. It is a product-development acceptance source, not a
representative sample, population denominator, causal trend, Google comparison,
food-safety determination, or proof of any restaurant's current availability.
Only the exact claim IDs and source record hashes in the new
`provisional-claims/{jp,kr,tw,us}.json` admission ledgers are eligible. All five
canonical authoring assertions still have `review_status: draft`, `confidence:
tentative` and empty verification/review fields. No other draft content is
implicitly admitted by source, market, relation, or kind. The receipts bind
canonical records, selected permitted factual derivatives, source content hashes,
terms URLs, and a dated recheck window; they do not attest human/editor review.

| Market | Narrow, source-backed observation | Exact scope and evidence boundary |
| --- | --- | --- |
| JP | [MAFF Tokyo ozoni](https://www.maff.go.jp/e/policies/market/k_ryouri/search_menu/2449/index.html) associates ozoni with New Year. | `dish_variant:ozoni`, `place:jp:_:tokyo`, `occasion:new_year`; local custom, not every household or every ozoni preparation. |
| KR | [RDA / NIHS 2022-08-26 article](https://rda.go.kr/board/board.do?dataNo=100000781667&mode=view&prgId=day_farmprmninfoEntry) documents apple and pear on Chuseok ceremonial tables. | Only `ingredient:apple`, `place:kr`, `occasion:kr_chuseok` is admitted; the source's general pear evidence is not sufficient to establish the catalog's narrower Japanese pear identity. No fixed date, crop harvest month or current supply assertion. |
| TW | [MOA dataset 8120 / unit 061](https://data.gov.tw/en/datasets/8120) lists crop-specific peak production months. | `ingredient:mango` in `place:tw:_:tainan`: April, May, June, July, September; `ingredient:strawberry` in `place:tw:_:taipei`: January–April and December. Individual listed cultivars and localities only. The union is not a continuous supply window or all varieties. |
| US | [NPS Lincoln and Thanksgiving](https://www.nps.gov/liho/learn/historyculture/lincoln-and-thanksgiving.htm), agency introductory description, identifies pumpkin pie in the customary Thanksgiving meal. | `dish_variant:pumpkin_pie`, `place:us`, `occasion:us_thanksgiving`; not Canadian Thanksgiving, a universal preference or an assumed date. |

The four-market receipts cover five assertions from four independently acquired
source URLs (one per market). The baseline P5 food identity
and menu diagnostic denominators are unchanged; this is not a new measured
accuracy or global coverage result. Exact raw HTTP response SHA-256 values are
stored as `source.content_hash`; no raw HTML, source prose, third-party photo,
recipe, confidential details or contact fields are included. The source
consultation timestamps are the documented batch retrieval/observation times, not
publisher publication timestamps. The source rights fields identify the scope of
these **original factual projections only**, not a blanket license to redistribute
all page assets:

- MAFF's [terms](https://www.maff.go.jp/e/use/term_use.html) grant reuse of
  eligible agency material under Public Data License 1.0, excluding third-party
  rights. Exclude the credited ozoni photographs and media,
  recipes and any source language beyond factual identifiers.
- The exact RDA article expressly displays KOGL Type 1. The [official Korean
  license explanation](https://www.mcst.go.kr/site/s_open/kogl/koglType.jsp)
  allows attributed reuse and modification; retain attribution to RDA/NIHS and
  source URL, omit any health, storage or historical price/volume assertions.
- MOA dataset #8120's catalogue explicitly states the [Open Government Data
  License 1.0](https://data.gov.tw/en/license), with irregular updates (last
  catalogue update observed 2026-12-01). The actual official CSV download had
  4,010 data rows. Exact projection:
  - `crop=芒果`, `county=臺南市`: 30 rows, listed varieties `在來種`,
    `愛文、聖心、金煌`, `凱特`; union of integer `month` fields
    `[4, 5, 6, 7, 9]`. August is not listed in this slice; that is not evidence
    of unavailability. It must not be silently added or interpolated.
  - `crop=草莓`, `county=臺北市`, `town=內湖區`, `variety=內湖1號`:
    5 rows; integer `month` fields `[1, 2, 3, 4, 12]`. This is a specific cultivar
    in a specific area, not a national strawberry harvest calendar.
  - The source catalogue describes **peak production**, not actual restaurant
    sourcing. `picture_url` and all image assets were excluded. Attribution: MOA,
    dataset 8120 / unit 061, retrieved 2027-01-02; independent field-grouping
    transformation, no endorsement.
- NPS [Ownership disclaimer](https://www.nps.gov/disclaimer.htm/index.htm)
  states eligible NPS-created/owned information is public domain subject to
  applicable law. Use the agency's own introductory factual observation only,
  not separately credited pictures, quoted material, narrative text or marks.

All admissions expire 365 days after their dated checks (2028-01-02 UTC; exact
seconds in each ledger). Renew at or before expiration only after verifying
actual source content, rights, factual scope and unchanged canonical identities;
without renewal they cease to be eligible. A static cultural association is not
fresh venue availability. Local seasonal observations require validated exact
city scope **and** local date; national or ambiguous nearby place is not an
acceptable substitute. Occasion observations require an exact explicitly chosen
occasion or a separately verified date-specific calendar occurrence. Explicit
food choice and rejection take precedence; provisional evidence must not override
hard dietary/restriction assertions or affect restaurant availability, price,
booking, allergy status or ranking scores.

**Preserved evidence gaps.** The RDA article names pears (배) generically in
its holiday table description. The installed `ingredient:pear` identity denotes
Japanese pear (水梨 / 일본배); no exact species equivalence was independently
verified for the general holiday observation. The proposed pear assertion and
receipt were removed rather than silently treating the broader term as a specific
fruit. The [MAFF beverage text](https://www.maff.go.jp/e/policies/market/dento_syoku/bunrui/inryou.html)
independently corroborates a contemporary New Year association for amazake, with
historic summer usage and different variants. The runtime presently abstains
on beverage context; no new beverage receipt, alcohol-free guarantee, eligibility
or admission is created. Existing P5 Korean Boknal/samgyetang is corroborated
by the [RDA/NIAS 2024 Type 1 article](https://rda.go.kr/board/board.do?dataNo=100000796953&mode=view&prgId=day_farmprmninfoEntry),
but its exact claim/scope matches the frozen P5 assertion; do not create a second
logically duplicate claim or quietly change the P5 source receipt. Re-source
and version that claim explicitly in a later evidence batch. KTO rain/jeon
remains a draft reference: rights for its source material were not verified for
this derivative use, and no rainfall/temperature threshold or current trend was
invented; the generic weather path must abstain when scoped eligible evidence is
absent. The P5 legacy junmai-ginjo wheat conflict remains quarantined for
adjudication; neither the conflict nor a reference-only negative assertion can
become a safety conclusion. No alcohol-content, allergen absence, hard ingredient,
health, venue, popularity, current trend or meal-price assertion is in these
receipts. Existing P5 source hashes, public menu diagnostics, and independent
human evaluation requirements remain untouched.
