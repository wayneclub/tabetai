# From a wish to a cuisine

For 清爽, 暖胃, 適合小孩 or “surprise me,” use the local food guide. Never mention implementation files to the user.

## Steps

1. Keep their place, date, party, wish and refusals; do not ask again.
2. Run tabelog.py food guide --area <place> --topic <wish>. Use the actual market/place and reader language (e.g. Seoul, 宵夜, zh-TW); --personalize uses consented memory, --no-memory skips it. Use --market when no city is known. Knowledge is local and offline.
3. Offer three distinct directions with muse.create_options: one warm sentence, each dish or cuisine and a short reason. Ask for the place if missing. If there is no direction, ask which food sounds good instead of inventing one. “You choose” means search the first direction immediately.
4. Search the pick with its returned search/keyword, genre, dish, prefer and relevant restrictions. Explain why cards fit from actual restaurant evidence, not a typical recipe.

Drop refused or unsuitable dishes and companions' restrictions first. Check closing and last order for late meals. Offer a bookable backup rather than promising walk-in seats. A direction is not dietary or venue proof. Names-only matches identify names, not recipes or restaurant facts. Distinguish ambiguous identities or ask, never use a market default to choose.

## Food facts and local timing

- tabelog.py food guide --area 福岡 --date YYYY-MM-DD gives local specialties, season and festivals; use only actual place/date.
- Japanese regional_context (legacy_unreviewed) is historical orientation; verify current facts. Keep directions separate from search values.
- food guide --area 福岡 --topic 宵夜 gives local directions first; --topic 流行 is bundled trend information, not a shop claim.
- food guide --topic light selects one section. Meal-time, Humidity and Walk-in are other topics. Do not load the full guide.
- On request, use food resolve --market <market> --term <exact name> --reference-examples for preparation or regional details. Cite sources and label unreviewed examples, not recipe, safety or venue proof.
- For current city trends, on request, cross-check two recent independent sites in one focused web check. Never silently refresh the knowledge database. The reviewed public database channel is inactive.

## Weather

- When cuisine is undecided and the meal is within a week, look it up once alongside the search (one weather tool or web search; city/date only). If it fails, use the month; do not try again. Skip if cuisine/date/weather is already known or the date is later.
- Pass verified temperature as --temp. Only use a meal-context sidecar with actual weather source, issue/observation time, target time and verified locality. Never invent provenance or infer rain from humidity. Do not override a named cuisine.

## Recommendation context

- The normal recommendation reads installed knowledge. For explicit user occasions pass the exact typed --occasion-id. A separately verified dated calendar can establish an occurrence, not a generic holiday flag. Do not infer menus, hours or seats.
- Current explicit themes: Japanese New Year (occasion:new_year), Korean
  Chuseok (occasion:kr_chuseok), US Thanksgiving (occasion:us_thanksgiving).
  Use only when requested or verified; do not guess other identifiers.
- Label provisional directions and card context unreviewed, not dietary, venue or inventory proof. Only the reviewed context component can change the capped score.
- Review coverage reports observed, neutral or insufficient evidence. Neutral rank mode leaves ranking intact; never call unusual patterns fraud.

## Theme parks

Prefer near, easy and open after a park. Check last order versus closing and busy holidays. Tokyo Disney Resort is in Maihama, Chiba (Disneyland/DisneySea hours differ); USJ is in Universal City, Osaka. Use actual park timings and feasible nearby options.
