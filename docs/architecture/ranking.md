# Ranking formula

`SCORE_WEIGHTS` in `src/tabetai/domain/ranking.py` is the source of truth. Each
part is scaled to 0-1, weighted, and summed to 100. Every restaurant in the summary
carries `score_breakdown`, `score_weights` and `weighted_rating`. Agents explain
the result with these and never change it.

| Part | Weight | Calculation |
| --- | --- | --- |
| Weighted rating | 35% | `v/(v+100)*R + 100/(v+100)*C`; v reviews, R rating, C pool mean. Few reviews move toward the mean |
| Value | 20% | A fixed 0.5 for 70% of it, rating quality for 30%. Prices never change a score: platforms show them unevenly, and a steak house and a snack bar have no common price |
| Review count | 10% | Log scale, so large places do not dominate |
| Sampled reviews | 10% | Mean of sampled ratings; 0.5 when unavailable. The choice waits at most 0.5 s for older review pages. When the first Tabelog list page already has 10 useful recent reviews, it does not wait for page 3. Page 3 is still read when the dates ask for it, and it is used if it has already arrived |
| Bookable slot | 5% | Requested slot 1.0, other slots 0.4, unknown 0.5 |
| Meal match | 5% | Match 1.0, unknown 0.7, other meal only 0 |
| Cuisine match | 5% | Cuisine words in name and category |
| Distance | 5% | `exp(-minutes/10)`; unknown 0.5 |
| Awards | 5% | The best current one counts once: gold or three stars 1.0, silver or two stars 0.9, bronze or one star 0.8, Hyakumeiten, Bib Gourmand or Michelin Selected 0.7, none 0.3, platform does not say 0.5 |

Adjustments after the sum:

- Preferences add at most 8 points. The first counts fully, then 75%, 50% and 35%.
- Raw-focused places lose 25 and places with raw items 8, when the user eats no raw food.
- Specialists in an avoided ingredient lose 20 and others 6, at most 30 in total.
- Places without online booking lose 12.
- An allergy adds a warning only.

Without a budget, prices change nothing. With one, the score stays the same and no place is removed. What happens next depends on who chooses:

- The assistant chooses: the list order stays, and it prefers the places within the budget.
- The program chooses (`recommend` alone, `prefers_budget` in `plan.py`): places within the budget come first, then unknown prices
  and up to double, then the rest by how far over they are. A place whose page shows only dearer courses counts by its cheapest
  course, and up to two more places are read, so one that fits can take the card.
  Lower ratings are tried before dearer places. On Tabelog one more list holds only places within the budget (`listed_within`),
  because the best-rated places of a dear area fill every page. When the user named no food, cake shops, bakeries and bars
  follow the places up to double: they are no cheap meal.

Each candidate carries `budget_status` (`within`, `over`
or `unknown`) and, when known, `budget_price` in the local currency. The assistant prefers the places within it when it chooses.
A band that only starts at the budget, 5,000 to 5,999 for 5,000, is over it.

## Awards

`domain/awards.py` holds the levels. A provider passes what it read to `latest` as `honours`; an
empty list means none, and None means the platform does not say. Tabelog shows badges in its list
and page header. TableCheck lists Michelin and Tabelog editions, and those over two years old are
dropped. Ikyu and Hot Pepper mention awards only in advertising text, such as "sister shop of a
starred restaurant", so they are not read.

## Several platforms

With `--also all`, `domain/discovery_rank.py` compares places from any provider. A new
provider needs no change here. It applies when another platform adds at least one place
and the user set no minimum rating or review count.

1. `reputation` replaces the weighted rating and review count. Quality is the mean of two
   parts: the place's percentile within its own platform's list, and where its rating lies in
   that platform's `rating_scale` (`providers/profiles.py`). Percentile alone would call half
   of an already good list poor. Both are pulled toward 0.5 by few reviews, the percentile also
   by lists with fewer than eight ratings. Review counts are measured against the median of the same
   platform's list, because a usual place has hundreds on one platform and a few on another. The
   median, within 20 to 100, is also how many reviews make half of a rating count. A platform without a scale uses the percentile
   alone. No rating is 0.4 (`UNRATED`), slightly below the middle, unless the place holds an award.
   An award then stands in for the rating, at the quality rated places with the same level usually have
   (`domain/awards.py`). A rated place gets nothing extra here, since its rating already reflects it. Sampled reviews are neutral, since only one platform
   supplies them. Distance counts only when the user named a station or a sight that has its own position
   (`exact_point`). It is then measured from there with the position on each platform's page, for the
   places whose pages were read. For a district it is neutral for all. The other parts keep
   their weights. The summary has `reputation` with the raw rating, and no `weighted_rating`.
2. A budget the user named (when the program chooses), cuisine and the requested time come first, as tiers. Score never crosses a tier.
   Within the time tier (`seat_rank`), a confirmed seat leads, but a place rated under 3.3 with a seat
   stays behind one rated 3.5 or more whose seats are unread. Many of the best bars take no bookings
   online. A search for right now keeps confirmed seats first.
   For a vegetarian or halal wish, places that call themselves so come from one more text search
   (`DIET_SEARCHES`) and lead. A search hit whose name and labels do not say so is not used: half of them
   do not mention it on their page either.
3. `diversify` fills the cards one at a time. Each card already taken costs the next one from
   the same platform 6 points (at most 18) and from the same cuisine 4 (at most 8). A clearly
   better place still wins, so five cards may all come from one platform. The words of each
   platform for one cuisine count as one (`domain/cuisines.py`).
4. `tie_key` settles equal scores: more known facts first (rating, photo), then a hash of
   the name. Provider order, arrival order and list position never decide. A list may start with
   an advertisement.
5. A rating or position that only the restaurant's page shows counts once the page is read. It is measured
   against the places that were first compared, so the scale of the others stays the same. The host takes
   the list in order, so the places whose pages were read are ordered again, within their tiers, before
   it is asked. Places that were not read stay behind them.

A matched page elsewhere adds its own rating and review count to `also_on` and the card. It is a second
opinion under its own name, never averaged in. No platform has a reserved card, a turn or a bonus.

Other platforms list no seats. With a date, an ordinary run checks the time of the best two
(`SLOT_PROBES`) next to the detail pages. A confirmed one competes with the Tabelog places that
have that time. An unconfirmed one stays behind them. When a page elsewhere cannot be read, the
next place takes its card.

A list may hold only a translated name, so one restaurant can arrive from two platforms
unnoticed. `distinct` compares them again once their pages are read. The page with the
requested time stays, else the Tabelog one, and the next place takes the free card.

Every ordinary dated run, with one platform or several, reads the seat calendars before the
final order. A place whose calendar lacks the requested time falls behind those that have it,
even if its list showed the time. Calendars get one more second after the detail pages
(`SLOT_WAIT_S`).

## Rating distribution evidence

`domain/review_distribution.py` runs after selection. Each source keeps its own
scale and denominator. A full vector uses ascending score order, one count per
star, or nine half-point buckets for Tabelog (1.0–1.4 through exactly 5.0).
The Tabelog reader uses the linked ratings page only for emitted cards with
30 or more reviews. A late response is omitted. Never pool excerpts with a
histogram. A recent sample can describe its own counts only.

The two provisional display rules use a 95% Wilson lower bound. Both require
at least 30 votes and suppress alerts when the total differs from the published
review count by more than the larger of two reviews and 5%. A split requires
both tails to clear 15% and together account for 80% or more. The tails are
1–2 and 4–5 on a five-star scale, below 3 and at least 4 on Tabelog, and
1–4 and 8–10 on a ten-point scale. Concentration requires 100 votes and a
lower bound of 90% for the highest bucket. Report the count, never reviewer intent.

`same_bucket` measures agreement of two votes drawn without replacement.
Bucket widths differ across sources. `rating_gap` records a same-scale gap of
at least one fifth of the maximum with 30 reviews per independent feed.
Neither statistic changes ranking. A site's weighted restaurant score can
differ from the raw vote distribution.

### Review integrity diagnostics

The published summary may include per-source `review_integrity` counts. These
counts do not enter score calculation, selection, or guest warnings. Missing
signals do not establish review authenticity. A review ID identifies a record,
not a distinct customer. Tabelog profile paths provide account keys for its
history counts. Display names are never used as account keys.

- Repeated text requires three records sharing at least 32 normalized
  alphanumeric characters as the entire normalized original text. Ignore
  translations without original text. Repeated IDs count once.
- Limited history means at least 80% of ten or more known history observations
  report at most two reviews. This depends on platform participation and on
  the sampling method. Missing counts are excluded.
- A burst needs at least eight posts in seven calendar days and at least
  as many as in the preceding 28 days. Require an ordered newest feed
  extending past that window. Do not substitute visit dates or a
  language-prioritized list. The audit uses the date of collection.

These thresholds describe exploratory checks. Report the number of eligible
samples separately for each check. Estimating false positives requires
independently verified negatives. Score-only replay on returned restaurants
cannot estimate candidate replacement or diversity effects.

### Replaying initial selection

Use a dedicated read-only discovery process for each market. From the repository
root, with an existing local output directory, a city run can be recorded with

```sh
PYTHONPATH=src:tools python3 -c 'from integrity_trials import capture; capture("scratch/US.json")' \
  recommend --market US --area "New York" --also all --limit 5 \
  --backup-limit 0 --prefetch-limit 0 --search-pages 1 --availability-days 1 --out-dir scratch
python3 tools/integrity_report.py scratch
```

Use a directory containing only two-letter market snapshots. The recorder
intercepts discovery in this process and exits before card publication.
It stores the primary list before candidate filtering, secondary listings
returned by the combined catalog after identity checks, and the full competing
list at mixed selection. It cannot observe source-side or earlier catalog
exclusions. Ordinal identifiers, chains, cuisines and tie keys are local to one
run. Never join ordinal keys between runs. Normal recommendations do not write
snapshots.

The replay uses the production greedy selection function and rejects mixed
slates whose five leading IDs differ from the recording or the pool order.
Single-source controls approximate default searches without additional
preferences and are reported separately. The single-source comparison uses
the default relaxed floor and excludes varying tier tuples. Historical
first-page reconstructions lack eligibility tiers and are exploratory only.

The fixed trial subtracts two internal points. The confidence trial removes
25% of the positive part of quality above 0.5 and recomputes the score with
the volume and peer distribution held fixed. Both trials use the same set of
affected rows. The observed scenario needs two distinct same-feed diagnostics.
An empty observation does not mean a verified negative. The one-row sensitivity
test rotates through each rated top-five entry. The two-row test targets the
first two rated entries together. Both retain the entire pool for replacement.
All trials measure initial ordering and exposure. They do not estimate guest
satisfaction, confirmed fraud or post-detail card order.

### Reusing anonymous review counts

The listing stage reads local observations collected before discovery started.
It attaches them to the internal `_review_stats` field. Neither scoring nor
the published integrity claims use that field. A cache miss costs no provider
request. The detail reader, selected-card detail completion and publication
save existing source evidence, including linked pages under their own keys.
A same-source audit and a histogram can share one observation. A histogram
must match its native vote total. No cross-visit aggregation is performed.

Keys hash the market, provider and native venue identifier. A missing ID,
different market or different rating feed prevents reuse. This is a local
pseudonymous cache, not an export of identifiers. Records use an allowlist
of counts and diagnostic names. No review body or account ID is persisted.
Files under `review-stats-v1` use the configured TABETAI_CACHE_DIR or
`~/.cache/tabetai`, owner-only permissions and atomic replacement. The
disposable cache skips fsync. Other private writes retain durability.
TABETAI_NO_CACHE=1 disables both directions. Reads ignore future observations,
expire time-window evidence after one day and the full observation after seven
days. This is a read expiry, not a scheduled file deletion. The time is
collection time, not necessarily the date of the newest review. Google union
observations carry their original collection timestamp across cache hits.

A hit does not mean every test is possible. Measure separately the fraction
of rows with text, history, histogram and enough ordered publication dates.
Keep unobserved rows out of false-positive denominators. A recurring search
tends to have the most evidence for its previously selected venues. Compare
coverage inside and outside the top five before testing score adjustments.

### Review opinion pills (display-only)

The reader counts opinions in the source's already-fetched review list before
`domain/reviews.py` selects the five display excerpts. The review display
samples, sampling policy, request budget, rank components and preferences
used in ranking are unchanged. Non-assisted paths may use the whole review
list already present in a detail page; selected/featured excerpts alone do not
establish a denominator. The existing platform `mine_reviews` capability is
honored; disabled or unknown sources get no derived opinion pills.

`domain/review_topics.py` recognizes explicit praise and complaints about
freshness, taste, service, service speed, noise, cleanliness, value, portions
and waiting. English, Traditional and Simplified Chinese, Japanese, Korean
and Spanish rules are conservative: an ambiguous or quoted/attributed
statement can remain unclassified. Opposite observations in one review count
as mixed for that topic. Native review IDs distinguish page duplicates and
different views of the same review; an explicitly identified original takes
priority over translations. Known translated-only records without an original
are omitted. For records without native IDs, exact normalized body text is a
conservative fallback; identical independent texts can collapse. No author
identity, text fingerprint or review body is saved by the new aggregate.
Existing provider-supplied localized or truncated review excerpts are
observations of that text, not a claim about complete original reviews.

The count-only `review_topics` field records each verified source separately,
including its deduplicated text sample size, received rows, rows with at least
one recognized opinion, and per-topic positive/negative/mixed counts. Never
combine denominators across providers, count a repeated word twice, or infer
opinion from the star score. No-match or unsupported text contributes only to
the sample denominator, never to a positive or negative count. Evidence from
a conflicting branch, rating feed or provider is excluded. Missing evidence
is unknown.

Both the recommendation and comparison use the same source-labeled renderer.
A polarity needs at least 10 sampled texts, three distinct supporting
observations and a Wilson 95% lower endpoint of at least 0.10. At most two
positive and two negative pills are shown independently, so a supported
complaint does not disappear behind praise. These are conservative display
thresholds, not population confidence claims: the received text sample is
not random or exhaustive. No derived opinion alters a score, a booking fact,
a food safety claim, or a fraud diagnosis. Ranking with aspect evidence and
temporal changes require separate evaluation and are outside this change.
