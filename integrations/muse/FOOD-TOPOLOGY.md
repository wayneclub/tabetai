# From a wish to a cuisine

For a user who says how they want to feel, not what to eat: 清爽, 暖胃, 適合小孩, "surprise me".
Never mention these files or steps to the user.

## Steps

1. **Take what they said**: place, date, meal time, who is coming, the wish, and what they refused or cannot eat.
   Do not ask again for any of it.
2. **Choose three directions**, different from each other: from the wish command under "Food facts" when the place in
   Japan is known, else from the table. Drop everything under "Drop first".
3. **Ask once** with `muse.create_options`: one warm sentence, then the directions as options. Each is a cuisine or
   dish and a reason of a few words, such as 「蕎麥麵：冰涼、不油」. Ask for a missing place in the same message.
4. **Search the one they pick** with call 1, using its `--genre`, `--dish` and `--prefer`. A typed answer counts too.
   "You choose" or "surprise me" means the first direction: search at once and do not ask.
5. **Say in the answer how the cards fit the wish.** Claim it of a restaurant only when its menu, courses or reviews
   in the output show it. Otherwise say it of the dish: soba is light, but this shop may not be.

Good: 「一月晚上這麼冷，先喝口熱湯最舒服。想吃哪一種？」 with 關東煮, 烏龍麵 and 火鍋 as options.
Bad: a list of facts, a weather report or 「想吃什麼料理？」.

## Wishes

Typical matches, not limits. Use another cuisine when it fits better. `tofu` has few places outside Kyoto. Words in backticks are values for call 1.

| The user says | Directions |
|---|---|
| Light, not oily （清爽、不油膩） | `soba`, `sushi`, `udon`, `washoku`, `tofu` |
| Warming, cold day （暖胃、天氣冷） | `oden`, `nabe`, `udon`, `ramen`, `soup_curry` |
| Hot or muggy, no appetite （很熱、沒胃口） | `soba`, `sushi`, `tsukemen`, `unagi`, `kanmi` |
| Tired, hangover, weak stomach （累、宿醉、胃不舒服） | `udon`, `soba`, `teishoku`, `tofu` |
| Rich, comforting, very hungry （重口味、吃飽） | `yakiniku`, `tonkatsu`, `ramen`, `curry`, `sukiyaki` |
| Spicy （想吃辣） | `sichuan`, `korean`, `thai`, `curry` |
| With drinks （下酒、小酌） | `izakaya`, `yakitori`, `robatayaki`, `kushiage`, `standing_bar` |
| Group dinner, party （聚餐、忘年會） | `izakaya`, `nabe`, `yakiniku`, `yakitori`, with `--prefer ayce_drink` or `private_room` if they said so |
| With children （帶小孩） | `conveyor_sushi`, `udon`, `yoshoku`, `okonomiyaki`, with `--prefer child_friendly` |
| With older people （帶長輩） | `washoku`, `soba`, `shabu`, `tofu`, with `--prefer quiet` |
| Date or celebration （約會、慶祝） | `kaiseki`, `sushi`, `teppanyaki`, `french`, with `--prefer date` or `celebration` |
| High-end, a splurge （高檔、無菜單料理） | `omakase`, `kaiseki`, `sushi`, `teppanyaki`, `french`, with their `--budget` |
| Alone （一個人） | `ramen`, `soba`, `conveyor_sushi`, `tempura`, with `--prefer counter` |
| Cheap or quick （便宜、趕時間） | `teishoku`, `udon`, `ramen`, `conveyor_sushi` |
| Late at night （宵夜） | `izakaya`, `ramen`, `yakitori`, `oden` |
| A break, something sweet （下午茶、甜的） | `kissaten`, `kanmi`, `cake`, `matcha`, `cafe` |
| Local, or popular now （當地特色、流行） | The commands below |

## Drop first

- What they refused, and what is alike. After "too oily", no `yakiniku`, `sukiyaki`, `tonkatsu` or tonkotsu ramen,
  also not as the light choice. After "too plain", go richer. After "no fried food", grilled, steamed or raw.
- Allergies, diet and disliked food, also those of companions. Pass them on in call 1 as usual.
- What is closed at that hour. Counter omakase and `kaiseki` have no late-night seating: offer to book tomorrow,
  and a real choice for tonight.
- Never promise a seat at a place that takes no bookings. Offer a bookable backup.

## Food facts

Outside Japan, run `tabelog.py food guide --area Seoul --language zh-TW --refresh --personalize` with the actual destination and reader’s language. Use the returned directions in place of the table and the chosen local search term as `--keyword`. Respect a request to skip memory with `--no-memory`. Treat these as ideas only. Check restrictions against the actual menu. If no direction fits, ask for a cuisine.

In Japan, read facts with the command, never the whole `FOOD-KNOWLEDGE.md`:

- `tabelog.py food guide --area 福岡 --topic 宵夜` gives `directions` for a wish, local dishes first. Use a Chinese
  phrase from the table as the topic. Pass `keyword`, `genre`, `dish` and `prefer` to call 1, and check what `confirm` names.
  No `directions`: use the table.
- `scope: trend` is a dish on the rise in Japan, not a fact about a shop. `--topic 流行` lists them.
- For one city, search the web once: 「福岡 話題 グルメ 2026年12月」. Use a dish that two recent sites name.
- `tabelog.py food guide --area 福岡 --date YYYY-MM-DD` prints what the place is known for, what is in
  season and which festivals to book early for. `--area` takes a city, a prefecture or a region.
  Suggest only what fits the user's own place and date.
- `tabelog.py food guide --topic light` prints one section, here for "too oily". Every answer lists the `topics`.
  More on time, weather and queues is in the topics `Meal-time`, `Humidity` and `Walk-in`.

## Weather

- Look it up once, for the place and date of the meal, when the user has no cuisine yet and the date is within a week.
  Use a weather tool, or one web search if there is none. Send only the city and the date.
- Do it at the same time as `food guide`, or alongside call 1 for a plain any-cuisine search.
  If it fails or is slow, go by the month. Do not try again, and never hold the search for it.
- Skip it when the cuisine is known, the date is later or missing, or the weather is known.
- Pass it to call 1 as `--temp <C>`: cold favours hot soup and nabe, heat favours light and cold food.
  The hour and season nudge any-cuisine ranking on their own; a named cuisine is never overridden.
- Mention it in a few human words, not a weather report: 「半夜了，先找還開著的宵夜」,
  「明天札幌零下，先喝口熱湯」. Never invent a temperature. For a later date say what the month
  is usually like, not a forecast.

## Theme parks

After a park people are tired, it is late and children are done: near, easy and still open beats far and famous.
Compare the last order with the closing time of the park. Warn on peak dates such as Christmas, Golden Week, Obon and Halloween.

- **Tokyo Disney Resort** is in 舞濱, Chiba: Ikspiari, Maihama station and Shin-Urayasu. Disneyland and DisneySea can
  close at different times.
- **Universal Studios Japan**, Osaka: Universal CityWalk at the station, with `takoyaki`, `okonomiyaki` and `kushiage`.
- **Others**: Fuji-Q (`hoto`), Nagashima Spa Land (Nagoya food), Huis Ten Bosch (`champon`), Sanrio Puroland (indoor).
