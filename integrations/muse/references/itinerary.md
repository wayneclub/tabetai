# Trip itinerary

How to turn the user's trip text into a draft and run the planner. The program finds the shops, fills the
open meals and makes the schedule.

| Need | Section |
|---|---|
| Turn the user's text into a draft | Write the draft |
| Run it, or fix a rejected draft | Run the plan |
| Read the output | What the output means |
| Swap a meal, add a shop, move a day | Change the plan |
| Keep a copy of the saved trip | Export |
| Send the trip to a friend | Share |

## Write the draft

Save it as `~/workspace/tabetai-itinerary-draft.json`. Write only what the user said. Leave out what they did not say,
and never put a shop of your own in it: the program recommends.

```json
{"title": "京都三天", "dates": {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}, "party": 2, "city": "京都",
 "base_area": "京都駅", "budget_per_meal_jpy": 6000,
 "days": [{"date": "YYYY-MM-DD",
   "anchors": [{"type": "station", "name": "京都駅", "time": "11:00", "event": "arrive"},
               {"type": "sight", "name": "嵐山竹林", "area": "嵐山", "time_hint": "morning"}],
   "meals": [{"slot": "lunch", "status": "wanted", "cuisine": "湯豆腐", "area_hint": "嵐山"},
             {"slot": "dinner", "status": "fixed", "shop_name": "SHOP", "time": "18:30"}]}],
 "wishlist": [{"shop_name": "SHOP", "area_hint": "祇園", "priority": "must"}, {"cuisine": "抹茶甜點", "priority": "nice"}],
 "preferences": {"allergy": ["蝦"], "avoid": ["內臟"], "prefer": ["quiet"], "no_raw": false}}
```

- `status`: `fixed` is decided or booked and is never moved. `wanted` names a cuisine or a shop that may move to another
  day. `open` is for the program to fill. Lunch and dinner the user left out are added by themselves.
- `slot`: `breakfast`, `lunch`, `snack`, `dinner`, `late`. `time_hint`: `morning`, `noon`, `afternoon`, `evening`, `night`.
- `anchors` are the sights, hotels, stations and airports. `type`: `sight`, `hotel`, `station`, `airport`, `other`. Mark
  the first arrival and the last departure with `event` `arrive` or `depart` and a `time`.
- Give each sight or hotel an `area`: the station or district beside it, by its Japanese name. Many sights are only known this way.
- A shop or dish the user wants without a day goes in `wishlist`. `must` when they insist, else `nice`.
- Dates without a year mean the next such date in Japan. No dates at all: ask once, because closing days depend on them.
- Saved dietary memory applies itself. Put in `preferences` only what this chat adds.

## Run the plan

Send one waiting line first, such as 「收到，京都三天，我把店名查清楚、空的餐補上，稍等。」

```bash
python3 ~/workspace/custom-skills/tabelog-booking/bin/tabelog.py itinerary plan --draft ~/workspace/tabetai-itinerary-draft.json --lang zh-TW
```

- `errors` in the answer lists every problem of the draft at once. Fix what the chat already answers. Ask the user the
  rest in one spoken message, never with field names, then run it again.
- `itinerary show --lang <chat language>` writes the cards of the saved plan again and sends no request.
- `itinerary export --format md|kml --out <file> --lang <chat language>` writes the saved plan. It sends no request.
- `itinerary share --lang <chat language>` returns paste-ready text and map links. It writes no file and sends no request.

## What the output means

| Field | Meaning |
|---|---|
| `cards` | One card per day, in order |
| `brief` | Finished sentences: the result, what moved and why, what was assumed |
| `conflicts` | What does not fit. `text` is finished, `options` are its ways out |
| `options` | Tap labels. `booking` holds the shop, date, time and party of that meal. A wait option holds `wait` for `waitlist add` |
| `saved_needs` | Saved diet the program did not apply: another person's, or an `error` when the memory could not be read. Say so before any booking |

- `status: partial` means that at least one conflict is open. The rest of the plan stands.
- `text` tells full, not on sale yet, closed to online booking and unsold for this party size apart. Keep that difference. "No seats listed" means
  that the reason is unknown, never a full house.
- "Not confirmed" hours need a check before booking.
- Travel times are estimates. Never present them as a route.
- The draft and the plan stay on this machine.

## Change the plan

Edit the draft, then run the plan again.

- To keep a shop the user liked, write it in its meal as `fixed` with the shown name and time.
- To replace one, write the new shop or cuisine in that meal as `wanted`, or set it to `open`.
- A branch or a name the user picked from `options` goes in as `shop_name` exactly as printed.

## Export

The user keeps the file. Markdown lists every stop, including sights and lodging. KML pins meals that have a position and names any shop left out for want of one.

- Give the absolute path the command returns.
- Seat status is from the last plan. Never call it booked.
- Travel times, when written, are estimates.

## Share

Show the returned text to the user before they paste it. The title is kept as written and may hold a person's name.

The text has the title, dates, meals, sights, addresses and links. It leaves out lodging, party, budget, diet, seats, bookings and conflicts.
