# From a wish to a cuisine

For 清爽, 暖胃, 適合小孩 or “surprise me,” use the local food guide. Never mention implementation files or steps to the user.

## Steps

1. Keep their place, date, party, wish and refusals; do not ask for them again.
2. Run `tabelog.py food guide --area <place> --topic <wish>` in Japan. Elsewhere use the actual market/place and reader language, e.g. `tabelog.py food guide --area Seoul --topic 宵夜 --language zh-TW --personalize`. With known market but no city, use `--market`. Skip memory with `--no-memory`. Default food knowledge is local and offline.
3. Offer three distinct directions with `muse.create_options`: one warm sentence, each dish or cuisine and a short reason. If place is missing, ask for it in the same message. If the guide has no direction, ask what kind of food sounds good; never invent a taxonomy result. “You choose” means search the first direction immediately.
4. Search the pick. Pass the returned `search`/`keyword`, `genre`, `dish`, `prefer` and relevant restrictions to call 1. Say why the cards fit the wish using actual restaurant evidence, not a typical recipe.

Drop refused or unsuitable dishes and companions' restrictions first. For a late night meal, check closing and last order. Do not promise seats at walk-in-only restaurants; offer a bookable backup. A direction is not dietary evidence or proof a venue offers the dish. A names-only food match supplies a name, not recipe or restaurant facts. An ambiguous resolve result has no selected entity; show the appropriate distinctions or ask rather than choosing by market default.

## Food facts and local timing

- `tabelog.py food guide --area 福岡 --date YYYY-MM-DD` prints local specialties, the season and relevant festivals; only use what fits the actual place/date.
- Japan may include `regional_context`, an English historical reference (`legacy_unreviewed`). Use for orientation only; verify current facts. Keep directions and search values separate.
- `tabelog.py food guide --area 福岡 --topic 宵夜` returns local wish directions first. `--topic 流行` is bundled trend information, not a shop claim.
- `tabelog.py food guide --topic light` returns one section. Other topics include `Meal-time`, `Humidity` and `Walk-in`. Don't load a whole guide in the host; the command already selects what is useful.
- For dish preparation or regional detail, use `food resolve --market <market> --term <exact name> --reference-examples` only on request. Cite sources and identify the text as an independent, unreviewed summary, not recipe, safety or venue proof.
- For city-specific recent trends, use one focused public web check if requested; cross-check two recent independent sites. Do not silently refresh the knowledge database. The reviewed public database channel is inactive.

## Weather

- Look up weather once for the city/date when the cuisine is undecided and the
  meal is within a week. Use a weather tool or one web search, only city and
  date. Look alongside the search, not as a blocking step. Skip if it is known
  or the date is later; do not retry a missing forecast.
- Pass the verified temperature as --temp. Use a meal-context sidecar only
  when the lookup also supplies its actual source, issue/observation time,
  target time and verified destination. Do not invent missing provenance or
  infer rain from humidity. Weather never overrides the named cuisine.

## Recommendation context

- The ordinary recommendation reads the installed food knowledge by default.
  If a user explicitly names a known occasion, pass its exact typed occasion
  identifier with --occasion-id (see command help). A separately verified
  dated calendar can establish an occurrence; a date or generic holiday
  flag alone cannot. Never infer a special menu, opening hours or seats.
- Keep provisional_directions and provisional_context labeled unreviewed
  when using them. They are general context, not proof the venue serves
  the dish, has a seat or meets a restriction. Only reviewed context can
  contribute to its capped score; retain the ordinary rank otherwise.
- Review evidence coverage distinguishes observed, neutral and insufficient
  data. Neutral rank mode means comparison does not change ranking.
  Differences or unusual patterns cannot establish fraud or motive.

## Theme parks

Near, easy and still open usually beats far and famous after a park. Compare real last order with closing time, and warn about busy holiday dates. Tokyo Disney Resort is in Maihama, Chiba (Disneyland and DisneySea can close at different times); Universal Studios Japan is at Universal City, Osaka. Check the exact park's local timings and select feasible nearby options, not assumptions about seats.
