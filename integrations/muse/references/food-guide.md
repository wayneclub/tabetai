# From a wish to a cuisine

For 清爽, 暖胃, 適合小孩 or “surprise me,” use the local guide. Keep implementation details private.

## Steps

1. Keep place, date, party, wish and refusals. Do not ask again.
2. Run `food guide --area <place> --market <CC> --language <lang>`; include actual --date, --topic and --occasion-id when known. --personalize uses consented memory; --no-memory skips it. Local and offline.
3. Prefer applicable `context_directions` with their provenance, not generic cuisine picks. If the user asks you to choose and one clearly useful dish fits, search it immediately. Offer choices with muse.create_options if ambiguous, ingredient-only or dessert vs full meal. Never invent a dish or imply a seasonal ingredient is locally sourced by a shop.
4. Select a lead with `recommend --context-direction <claim_id>`, same place/date/occasion. A compatible named genre stays a filter; a same named dish uses its native search term. Never replace a different named food or restrictions. Do not prewarm. For ordinary picks use search/genre/dish. Only flexible food choice permits --context-flexible.

Drop refused dishes and companions' restrictions first. If context selection is refused by dietary memory, keep the restrictions and use ordinary safe-search guidance. Check actual menus, closing/last order and seats. A direction is not dietary, venue or ingredient proof; names-only identities are not recipes.

## Food facts and local timing

- tabelog.py food guide --area 福岡 --date YYYY-MM-DD gives local specialties, season and festivals; use only actual place/date.
- Japanese regional_context (legacy_unreviewed) is historical orientation; verify current facts.
- food guide --area 福岡 --topic 宵夜 gives local directions first; --topic 流行 is bundled trend information, not a shop claim.
- food guide --topic light selects one section; Meal-time, Humidity and Walk-in are other topics.
- On request, use food resolve --market <market> --term <exact name> --reference-examples for preparation or regional details. Cite sources and label unreviewed examples, not recipe, safety or venue proof.
- Only for an explicitly requested shadow graph explanation or development test, use `food paths --market <CC> --term <exact name>` with the actual place/date and, when relevant, `--intent seasonal` or `--intent alternative --dimension <soft sensory dimension> --max-level <0–4>`. Unknown, ambiguous, names-only and provisional-only results are not reviewed culinary claims. Do not add a second search, change recommendations or ranking, propagate graph evidence to actual menus, or assess dietary safety from paths. Never use this opt-in shadow tool automatically in the normal guide/recommendation workflow.
- For current city trends, check two recent independent sites once, on request. The reviewed public database channel is inactive.

## Weather

- When cuisine is undecided and the meal is within a week, look it up once alongside the search (one weather tool or web search; city/date only). If it fails, use the month; do not try again. Skip if cuisine/date/weather is already known or the date is later.
- Pass verified temperature as --temp. Only use a meal-context sidecar with actual weather source, issue/observation time, target time and verified locality. Never invent provenance or infer rain from humidity. Do not override a named cuisine.

## Recommendation context

- Exact explicit themes: Japanese New Year (occasion:new_year), Korean Chuseok (occasion:kr_chuseok), US Thanksgiving (occasion:us_thanksgiving). Pass --occasion-id only when asked or independently calendar-verified; a generic holiday flag is not an actual dated event.
- Label `context_directions` provisional. Use one existing search; respond to its text task or finished delivery. Count only ranked matches. `named_food_advisories` report a source-listed specialty, not a current menu; `context_alternatives` are general options, not matches. Neither is a pick, proof of seats, or part of a comparison. If empty, offer verification or a broader search. Never pad a named dish.
- Only reviewed evidence may change the capped context score. Review coverage is observed, neutral or insufficient, not fraud proof.

## Theme parks

Prefer near, easy and open after a park. Check last order versus closing and busy holidays. Tokyo Disney Resort is in Maihama, Chiba (Disneyland/DisneySea hours differ); USJ is in Universal City, Osaka. Use actual park timings and feasible nearby options.
