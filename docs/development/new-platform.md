# Adding a platform without the usual repairs

The card guide (`docs/architecture/card-integration.md`) says what each field means and who
owns it. This page says in which order to work, which mistakes earlier platforms made, and
how to find the next ones before a user does. Every trap below was a real defect.

## Three rules that save the most time

1. **Fix the kind, not the sample.** A wrong place, dish or label is one of many. List
   20 to 300 of its kind, run them all through the function, and fix every miss together.
   One failed search for 高圓寺 led to 88 unknown towns of 298.
2. **Fix the shared owner, not the platform.** Repair the adapter only when it hands over a
   wrong field. If two platforms could show the same fault, the rule belongs in `domain/`,
   `localization/` or `presentation/`, with a test that names no platform.
3. **Unknown is an answer.** A failed read, a missing field and "none" are three states.
   Never turn the first two into "full", "closed" or zero.

Before you write that a platform lacks a field, open the page in a browser and read the requests that it sends. TheFork's
reviews were noted as unreadable after guessing field names, while its own page asked for them in a separate operation.

## Order of work

Finish a step before the next one. Most repairs came from starting with the card.

| Step | Do | Done when |
| --- | --- | --- |
| 1. Replies | Save real list and detail replies: two cities, a chain with two branches, a place without photos, reviews or hours, and one that takes no online booking. | Each case has a sanitized fixture. |
| 2. List | Return `Row` fields under their exact names. Add a sample to `tests/test_catalog_rows.py` and a line to `PROBES` in `tools/check_platform_apis.py`. | Both pass, live too. |
| 3. Search | Check the kind of food and the area, with the traps below. | A dish, a cuisine and a town search give no place of another kind or city in the first ten. |
| 4. Detail | Fill address, phone, hours, spend, photos, reviews and menu. Give each field that the platform lacks to the partner platforms, not to a guess. | Every empty field is one that the website lacks as well. |
| 5. Seats | Return times, or the reason for none, from `REASONS` in `providers/adapters/day_times.py`. | Each reason was seen live once, or is listed as not seen. |
| 6. Identity | Match against Google Maps and the other platforms of the market. | The same branch merges, and a neighbouring branch stays apart. |
| 7. Live audit | Run the audit below. | No unexplained gap is left. |

## Traps

### Search and kind of food

| Rule | What went wrong without it | Owner |
| --- | --- | --- |
| Hand over every cuisine of a place, the main one first. | Five platforms kept only the first, so a hot pot place filed under a second label was not found. | Adapter, `area_genre` |
| A result of a text search is not a match. Set `genre_listed` for what the platform's search gave, and `word_listed` only when its own category page settles the kind. | British and Chinese places ranked beside Indian ones for curry. | `nearness` in `domain/regional.py` |
| When no platform has a category for a dish, the name of the place is the evidence. | A bar led the list for 牛肉湯 in Tainan. | `titled_after` in `domain/regional.py` |
| A wish such as 約會 or "quiet" is not food. Never look for it in names. | A cafe with 約會 in its name came first. | `preference` in `domain/signals/preferences.py` |
| Send the search word that the platform understands: English abroad, the local word in Japan, Korea, Taiwan and Hong Kong. | 德國菜 found nothing in Berlin. 海膽飯 went to Japanese sites in Chinese. | `search_word` in `domain/market_food.py`, `application/search/dish.py` |
| Compare cuisines by the platform's own labels. | TheFork files pizza under "Pizzeria", so a comparison by the word found none. | Adapter |
| Ask a map for "Swiss restaurant", not for "Swiss". | Museums and watch shops came back. | `place_words` in `domain/market_food.py` |

### Area

| Rule | What went wrong without it | Owner |
| --- | --- | --- |
| Drop places of another city or country, by distance and by address. | Zurich gave Lucerne, Dubai gave Abu Dhabi, and Hong Kong gave Singapore. | Adapter |
| A town needs a name in every spelling **and** its own position. | Without a position the other platforms searched around a neighbour: 美瑛 became 富良野, 30 km away. | `providers/geography/` |
| A name shared by two places is a question to the user, not a guess. | 日本橋 and 中央区 exist in several cities. | `same_name` in `providers/geography/tabelog_areas.py` |
| Read the page that the search asks for (`start_page`), through `search_page` or `collect`. | TheFork, Eat App and Zomato read their first page three times, so a crêpe search in Paris found nothing. | Adapter |
| Know how many places one list can hold, and ask for districts when it is short. | A Kakao list holds six, so a whole city had six. | Adapter |

### Seats

| Rule | What went wrong without it |
| --- | --- |
| Tell apart: taken, closed, not on sale yet, party too small or large, no online booking, and not read. | Cards asked the user to "check when booking" at places that sell nothing online. |
| An HTTP error can be the normal answer for a place that sells nothing. Confirm it with a second endpoint before giving a reason. | Tabelog answers 400 there, which was read as a failure. |
| Read only times that can be chosen. | Eat App lists taken times with a disabled input. |
| One table kind that fails must not hide the others. | A server error for one Naver item hid every free time. |
| Read party limits from the item **and** from each start time. | The limits were on the start time only, so seats stayed unknown. |
| A failed or missing seat reader must not end the whole search. | A dated search in Korea stopped without cards. |
- Return the limits that the seat read tells as `booking_limits` (`day_times.limits`, or `KnownLimits` on a catalog):
  the smallest and largest party and the last day on sale. The card shows them beside the platform's own name. Do not
  take the end of a calendar for the last day on sale unless the site says so: Hot Pepper shows two months at a time.
- **A card cannot ask again.** It is static HTML, so every day and party size that a reader may turn to is read before
  it is made, by `integration/seat_grid.py`: 14 days and 8 sizes from a platform that answers for many at once, else
  one week and 6 sizes, for at most 10 seconds after the first answers. Look for the wide answer first and give the
  catalog `seat_reads(venue, days, sizes, time)`:

  | Platform | One request holds |
  |---|---|
  | inline, Naver, TheFork | many days and all sizes (TheFork: GraphQL aliases) |
  | Eatigo, OpenTable (`forwardDays`) | many days of one size |
  | OpenRice | all sizes of one day |
  | Catchtable | the sizes that each day takes, then the times of one day and size |

  Any other catalog is asked through `availability_slots`, one day and size at a time. An empty value means that the
  site answered without a time. A failed read must raise, because the card then says that nobody knows. OpenTable and
  TableCheck answer for the hours around the asked one, so an empty answer there is no empty day.

### Clock, hours and dates

| Rule | What went wrong without it | Owner |
| --- | --- | --- |
| Use the clock of the restaurant. If the zone is unknown, the answer is unknown. | Chope times in Thailand were an hour off. | `domain/destination.py`, `domain/local_day.py` |
| An omitted zero is midnight. Expect 24 hours, hours past midnight, hours without minutes and a lunch break. | A midnight close lost the hours of the week. | Adapter, then `domain/week_hours.py` |
| Judge the visit by the same hours that the card shows. A table on sale beats the hours on the map, not those of the platform's page. | The card showed Google's week, but whether the place was open stayed unknown. | `restaurant_visit` and `with_seat` in `domain/food_hours.py` |
| Hours of one day are not hours of the week. Dated holiday hours replace the usual ones. | One day's hours were shown for every day. | Adapter, then `domain/week_hours.py` |

### Price and ratings

| Rule | What went wrong without it | Owner |
| --- | --- | --- |
| State for how many people a price is. | Zomato prices were for two. | Adapter |
| Read every sign that the country uses, such as `Fr`, `CAN$`, `Rp 125-150K` or two lira signs. | The spend stayed empty. | `domain/market_directory.py`, `money_label` |
| A level such as `$$` is no amount. Take the spend from Google's guests or a partner instead. | Cards had no average although Google stated one. | `_guest_spend` |
| A rating without a count does not lead the card. | Reviews and heat were empty although a partner had both. | `presentation/muse/ratings.py` |

### Identity

| Rule | What went wrong without it |
| --- | --- |
| Compare names without accents, spacing and script variants. | "Cafe" and "Café" were two restaurants. |
| Read every branch style: "Name @ Branch", "Name - Branch", 〇〇店. | Branches of one chain filled the list. |
| Join results by URL or ID, never by position in a list. | Two choices that were one place ended the search with an error. |
| Clean the address before matching: no shop name, no repeated city, postcode beside the city. | Addresses were shown twice or did not match. |

### Text

| Rule | What went wrong without it | Owner |
| --- | --- | --- |
| Put all cuisine labels of the platform in the table, in five languages. Collect them from its filter list, not from samples. | Labels stayed in English, Turkish or Simplified Chinese. | `localization/kinds.py` |
| Readable is decided by the characters of the reader's language, not by "it is Chinese writing". | Japanese readers got Simplified Chinese names untranslated. | `localization/` |
| An everyday word is not a dish. | Korean 주시 was counted as Okinawan rice. | `_LOOSE` in `storage/dish_mentions.py` |

### Requests and tests

- Ask for exactly the content type you need. Chope asked for "json or html", its own page was
  taken for a visitor check, and the platform paused itself.
- A test that replaces the opener skips the real transport. Keep one test that uses it.
- A 401, 403 or 429 means stop. Do not try another address or a faster rate.
- Running four markets at once makes pages time out, and fields then look missing. Run two.
- Write visit dates in tests as 2099, or pass `today`. `2026-12-31` stopped every push on the
  day it was over in Japan.

## Live audit

Fixtures prove the parser. Only a live run shows what the website really gives. The audit
searches two weeks ahead, in about a minute for six searches, and never books. Pass `--date`
when that day is a public holiday there.

```sh
python3 tools/audit_cards.py --market FR --provider thefork --area Paris --food french  # the new platform alone
python3 tools/audit_cards.py --market FR --area Paris --area Annecy --food crêpe --food couscous --keep /tmp/tabetai-audit
```

The first run shows what the platform gives by itself. The second shows the cards that a user
gets, with the partners. `WRONG` is a defect wherever it appears. `EMPTY` is a search without a
match, with the number of places that each platform gave. `gap` is an empty field, and the
table at the end counts gaps by platform: a field marked `!` is never filled, so look there first.
`--read DIR ...` checks saved cards again after a change to the audit.

Choose `--area` and `--food` so that these situations are covered. The audit itself adds lunch, a
late evening, a party of eight and the five card languages:

| Situation | It finds |
| --- | --- |
| A cuisine, a single dish, and a local dish that no platform lists | Wrong kinds, wrong order |
| The city, a district and a small town, each in two languages | Unknown names, wrong city |
| A budget, a diet and an allergy, with `recommend` itself | Prices, wishes read as food |

Two things still need your eyes, on the list that it prints and on the kept cards:

- The first three places are what the guest asked for. The kind of food is printed beside each name.
- No label is in another language, and names, dishes and photos look right.

For each gap, open the restaurant on the website. Then decide:

| The website | It is |
| --- | --- |
| Shows the field | A defect. Find the rule above, or add one. |
| Lacks it, and a partner has it | A matching or enrichment defect. |
| Lacks it everywhere | Correct. Write it in the platform's page under `docs/integrations/`. |
| Shows it only sometimes | Repeat the run alone before changing code. It may be a timeout. |

## After each repair

1. Add a test that fails without it, with the opposite case beside it: the near branch that
   must stay apart, or the wish that is not a dish.
2. Re-run the situation that failed **and** one that worked. The first repair for 牛肉湯
   put a cafe named after 約會 on top.
3. If the defect was new in kind, add one row to the tables above in the same commit.
