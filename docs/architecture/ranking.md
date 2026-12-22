# Ranking formula

`SCORE_WEIGHTS` in `src/tabetai/domain/ranking.py` is the source of truth. Each
part is scaled to 0-1, weighted, and summed to 100. Every restaurant in the summary
carries `score_breakdown`, `score_weights` and `weighted_rating`. Agents explain
the result with these and never change it.

| Part | Weight | Calculation |
| --- | --- | --- |
| Weighted rating | 35% | `v/(v+100)*R + 100/(v+100)*C`; v reviews, R rating, C pool mean. Few reviews move toward the mean |
| Value | 20% | 70% price advantage, 30% rating quality. Not "cheapest wins" |
| Review count | 10% | Log scale, so large places do not dominate |
| Sampled reviews | 10% | Mean of sampled ratings; 0.5 when unavailable |
| Bookable slot | 5% | Requested slot 1.0, other slots 0.4, unknown 0.5 |
| Meal match | 5% | Match 1.0, unknown 0.7, other meal only 0 |
| Cuisine match | 5% | Cuisine words in name and category |
| Distance | 5% | `exp(-minutes/10)`; unknown 0.5 |
| Badges | 5% | Hyakumeiten or Tabelog Award 1.0, none 0.3 |

Adjustments after the sum:

- Preferences add at most 8 points. The first counts fully, then 75%, 50% and 35%.
- Raw-focused places lose 25 and places with raw items 8, when the user eats no raw food.
- Specialists in an avoided ingredient lose 20 and others 6, at most 30 in total.
- Places without online booking lose 12.
- An allergy adds a warning only.

With a budget, places within it come first, then unknown prices and up to double,
then the rest by how far over they are. None are removed.
