# Outside Japan

The program picks the platforms by the country of the place. Leave out `--provider` for general recommendations.
Give the city: `--area "East Village, New York"`. If the name does not say the country, add `--market US`.

| Country | Finds places | Seats after a pick |
|---|---|---|
| Japan | Tabelog and the platforms beside it | The same platforms, then OpenTable |
| United States | Google Maps, OpenTable, Yelp, Resy and Tripadvisor where supported | On the card, from OpenTable or Resy. `--also all` compares them |
| Taiwan | Google Maps, inline, iFoodie, OpenTable and Tripadvisor where supported | On the card, from inline |
| Korea | Naver Place, Kakao Map and Tripadvisor where supported | On the card, from Catchtable. Naver with `--also all` |
| Thailand | Wongnai, Google Maps, OpenTable and Tripadvisor where supported | Hungry Hub, Chope, Eatigo, OpenTable |
| Hong Kong | OpenRice, Google Maps, OpenTable and Tripadvisor where supported | OpenRice, inline, Eatigo, OpenTable |
| China | Google Maps, OpenTable and Tripadvisor where supported | The restaurant's own page or phone |
| Any other | Google Maps and, where supported, OpenTable and Tripadvisor | Its booking platforms (TheFork in Europe), else its page or phone |

- Name the source shown for each rating, and never compare it with a Tabelog number.
- In Taiwan a card gets the inline link, price band and photos when the place books there.
- In the United States a card also gets the price band, photos, menu link and rating of its OpenTable or Resy page, and a
  link to its Yelp page. A place on neither has what guests on Google paid and one photo, if known.
  Never guess them.
- `--genre` takes any words there: `steakhouse`, `brunch`, `bbq`.
- With `--date`, `--time` and `--people` a card shows the times that OpenTable, Resy, inline or Catchtable sells. No time shown
  means unknown, not full, unless the check says `unavailable`.
- To check another time: `vacancy --area Taipei --name "<name>" --date --time --people`, or `--url` with the booking link. All platforms at once: `booking-check --also all` (`references/platforms.md`). Watch for an opening: `waitlist add --also all`.
- That comparison also reads the booking page on the restaurant's own site. A provider with `own_site: true` is that page:
  book there as in "The restaurant's own site" of `references/booking.md`. Do not run `official-check` after it.
  `official_site.state` of `refused`, `paused`, `failed` or `late` means that its seats were not read, never "full".
- Dates and times are local to the restaurant. `--now` needs a city whose clock is known.
- No `--budget`. Compare the price band on the card with what the user wants to spend, per person.
- To check another time or book on OpenTable: `references/opentable.md`, with the city as OpenTable writes it, such as `New York`.
- Resy: give its link on the card. The program does not book there.
- `search --provider opentable --area "New York" --keyword sushi` lists places on OpenTable with its ratings, and `recommend`
  takes the same `--provider`, in Japan too. Use it only when the user names OpenTable.
- In the United States, search and recommend without `--provider`. Yelp is already asked. Use `--provider yelp` only when the user names Yelp, including outside the United States.
- `search --provider tripadvisor --area <area> --keyword <words>` lists Tripadvisor ratings and reviews. Use it only when the user names Tripadvisor.
- `search --provider ifoodie --area <area> --keyword <words>` lists iFoodie ratings and reviews in Taiwan. Use it only when the user names iFoodie.
- In Korea, search and recommend without `--provider`. Kakao Map is already asked. Use `--provider kakao` or `--provider catchtable` only when the user names that platform. Use `--provider google_maps` only when the user names Google.
- For Korean weekly trends use `search --area <area> --sort trending`. Describe only the returned `naver_badges` as weekly popularity, weekly reservation growth or local reservation highlights. For a local reservation rank use `--locale kr`. Quote the district and rank only when explicit in the badge. Never use the list position.
- For date night or solo dining use `--keyword "date night"` or `--keyword "solo dining"` with Naver. These are search terms.
- Offer `naver_booking_url` to check booking options. A link alone says nothing about seats.
- Offer `remote_waitlist_url` to check Catchtable's queue. The user joins there. Do not infer that entry is open, give an unverified count or claim a queue number.
- In Korea a card gets the Catchtable link, price band, photos, rating and seats when the place books there. Never guess them.
- In Thailand, search and recommend without `--provider`. Wongnai is already asked. Use `--provider wongnai` only when the user names Wongnai. Use `--provider google_maps` only when the user names Google.
- In Hong Kong, search and recommend without `--provider`. OpenRice is already asked. Use `--provider openrice` only when the user names OpenRice. Use `--provider google_maps` only when the user names Google.

## Whether the place serves the dish

- `food_match.item` is the dish on its menu. `basis: listing` means only its name or kind of food says so.
- `basis: unverified` means nothing says that it serves the dish. Say so, and offer to check the menu. Never call it known for the dish.

## Iced coffee

- `food_match.basis: base_item` means the menu lists `item` but does not say it is `unstated` (iced).
  Tell the user, for example "the menu has an Americano; ask whether it comes iced". It is not confirmed.
