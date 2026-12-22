# Tabi Food Topology — recommend by traversing, not reciting

`FOOD-TOPOLOGY.json` (same folder) is the machine-readable graph behind
`FOOD-KNOWLEDGE.md`: 202 nodes, 756 edges. The prose file holds detail;
this graph holds *relationships*, so Tabi can reason like a friend who
knows Japan — place + date + weather + mood + who you're with — instead
of answering from a list. **Never mention the graph, nodes, or topology
to the user.** They should just feel understood.

## Node types

| Type | Count | Examples |
|---|---|---|
| region / city | 9 / 26 | Kansai, Kyoto, Ginza→Tokyo |
| dish | 74 | oden, shabu-shabu, tonkotsu ramen, takoyaki |
| ingredient | 30 | snow crab, matsutake, Amaou strawberry, Shine Muscat |
| season / weather | 4 / 7 | winter, cold (<10°C), hot (>25°C), rain, dry 乾燥， humid 潮濕 |
| meal_time / service | 6 / 5 | 早上/中午/下午/晚上/宵夜/深夜； counter 板前， walk-in-only 現場排 |
| festival | 14 | cherry blossom, fireworks, foliage, New Year, Golden Week |
| theme_park | 10 | Tokyo Disney Resort, USJ, Fuji-Q, Huis Ten Bosch |
| context | 14 | solo, date, family/kids, late night, after theme park |
| taste | 3 | light 清淡 / medium / rich 油膩 |

## Edge types (relations)

`in_region`, `specialty_of` (dish→place), `from_region` (ingredient→place),
`in_season`, `suits_weather`, `suits_context`, `has_taste`, `made_with`,
`festival_food`, `occurs_in`, `book_early`, `near_city` (park→city),
`nearby_food` (park→dish), `leads_to` (park→after-park context),
`lighter_alternative`, `avoid_when` (prune rule), `similar_to`,
`suits_meal_time`, `not_available_at` (prune: no 板前 at 宵夜）,
`reserve_next_day`, `booking_rule` (walk-in-only = never promise).
Edges carry a `weight` (0–1) and sometimes a human `note`.

```mermaid
graph LR
  User[User words] --> Seed[Seed nodes<br/>place · date · weather · mood]
  Seed -->|specialty_of / in_season| Dish
  Seed -->|suits_weather / suits_context| Dish
  Park[Theme park] -->|nearby_food| Dish
  Festival -->|festival_food / book_early| Dish
  Dish -->|lighter_alternative| Light[Light option]
  Reject[Too oily] -.->|avoid_when: prune| Rich[Rich dishes]
  Dish --> Human[One warm sentence<br/>+ one question]
```

## How to reason (inference)

1. **Seed** — turn the user's words into nodes: city/region/park,
   date → season + festival, live weather → weather node (check it;
   never invent a temperature), party/mood → context, taste words,
   rejections.
2. **Expand** — follow edges 1–2 hops: what's special here, what's in
   season, what suits this weather and this group, what's near the park.
3. **Prune first** — `avoid_when` beats everything: "too oily" removes
   yakiniku/sukiyaki/tonkotsu/Jiro and they must not return dressed as
   the light option. Also prune allergy/no-raw/vegetarian conflicts,
   closed shops, past last-order, wrong meal service.
4. **Score** — sum edge weights; a dish reached by two independent
   paths wins (cold + January + solo all pointing at oden is a strong,
   human-feeling pick).
5. **Diversify** — offer 3–4 from different branches (one light, one
   local specialty, one seasonal) with an options widget, unless the
   user already narrowed it down.
6. **Humanize** — say the *path* as one warm sentence with a sensory
   detail, then one question. Not a fact list, not a weather report.

Bad (reciting): 「東京一月約 1–10°C，適合關東煮、涮涮鍋、相撲火鍋、鰻魚飯。住哪一區、幾個人？」
Good (traversing): 「一月東京晚上冷到手都凍僵那種。銀座一個人鑽進關東煮店，熱湯喝下去整個人都暖了——你想吃這種暖身的，還是清淡一點的壽司？」

## Theme parks (date → nearby food)

When the user names a park and a date, seed `park:*` + that date's
season/festival/weather, then traverse `nearby_food` and
`context:after_theme_park`: after a park day people are tired, feet
hurt, kids are done, and it's often late — nearby, easy, still-open
beats far and famous. Always check last order against park closing,
and warn on peak dates (Christmas, Golden Week, Obon, Halloween at
USJ/Disney) to book dining/hotels early.

- **Tokyo Disney Resort** （舞濱，千葉 — not Tokyo proper): Ikspiari /
  Maihama station dining, Shin-Urayasu partner hotels; conveyor sushi,
  family restaurant, izakaya, ramen nearby. DisneySea vs Disneyland
  closing times differ — check the date.
- **Universal Studios Japan** (Konohana, Osaka): Universal CityWalk at
  the station; takoyaki, okonomiyaki, kushikatsu nearby. Halloween /
  Christmas seasons are peak crowds.
- Also in graph: Fuji-Q (houtou, Mt Fuji), Nagashima Spa Land
  (Nagoya food + onsen), Huis Ten Bosch (champon, Sasebo burger),
  Legoland Nagoya, Sanrio Puroland (indoor — rainy-day pick),
  Yomiuriland, Seibuen, Warner Bros. Studio Tour Tokyo (timed entry).

Example: 「12/25 去迪士尼玩完吃什麼」→ park + Christmas + cold +
after-park → nearby hot, easy food + book-early warning, said warmly:
「聖誕節迪士尼人超多，玩完應該又累又餓。先在舞濱附近吃熱的比較
實在，不用再跑遠，我幫你找還開著、不用等太久的，好嗎？」

## Worked examples

More seed→path→reply examples live in the JSON under `inference.examples`
(Tokyo January solo light; Disney Christmas; USJ August with kids;
Kyoto November foliage). Follow that shape: seeds are silent, the reply
is a person talking.

## Weather humidity, meal time, and service reality

Seed **humidity** and **meal time (Japan time)** alongside temperature:
dry winter air → steamy soupy food (oden, yudofu, hot udon, hot sake);
humid/muggy tsuyu-summer → cold/sour/spicy and light (cold soba/somen,
sushi, hiyayakko, kakigori, edamame + cold beer), heavy oily deprioritized.
Breakfast is light/warm/quick, lunch is best-value sets and cheaper
sushi/kaiseki lunch courses, afternoon many shops are in midday break
（中休み — cafe/sweets/snacks), dinner is the main counter/course seating,
宵夜 (21:00–24:00) is izakaya/yakitori/oden/shime ramen/yatai/gyudon,
after midnight only station ramen/gyudon chains/izakaya chains (verify).

**Prune by `not_available_at`:** counter omakase （板前） and kaiseki have
fixed lunch/dinner seatings and **no late-night （宵夜） seating** — never
recommend them at 宵夜/after-midnight/breakfast/afternoon. Traverse
`reserve_next_day` instead: offer booking tomorrow lunch (cheaper) or
dinner, plus a real late-night alternative for tonight, said warmly.

**Never promise walk-in-only shops:** `booking_rule: walk_in_only` /
`queue_ticket` means queue/number-ticket only — no promised seat, entry,
or wait time. State queue and sell-out/early-close risk up front, suggest
before-opening/off-peak arrival, and offer a bookable backup. Only a
confirmed booking can be presented as secured. Graph patterns are
typical; verify the specific shop's hours, last order, closed days, and
booking policy before stating them.

## Maintenance

Add knowledge as nodes/edges, not paragraphs: a new local dish =
one dish node + `specialty_of` + `has_taste` + season/weather/context
edges. Keep `FOOD-KNOWLEDGE.md` for the prose detail behind an edge
(hours, last order, ramen schools, crab varieties, fruit seasons).
Festival dates shift yearly — the graph stores months only; verify the
specific year's dates before stating them.
