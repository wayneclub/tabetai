# Outside Japan

The program picks the platforms by the country of the place. Do not add `--provider`.
Give the city: `--area "East Village, New York"`. If the name does not say the country, add `--market US`.

| Country | Finds places | Seats after a pick |
|---|---|---|
| Japan | Tabelog and the platforms beside it | The same platforms, then OpenTable |
| United States | Google Maps, and OpenTable for a name | OpenTable connector, or the Resy page when `official_url` is one |
| Any other | Google Maps | The restaurant's own page or phone |

- The rating is Google's. Name it so, and never compare it with a Tabelog number.
- Prices, menus, photos and seats are not known there. Say so when the user asked for one of them. Unknown is not full.
- Dates and times are local to the restaurant. `--now` needs a city whose clock is known.
- No yen budget. If the user gave one, say that prices could not be checked.
- Seats in the United States: `references/opentable.md`, with the city as OpenTable writes it, such as `New York`.
- Resy: give the link in `official_url`. The program does not book there.
- `search --provider opentable --area "New York" --keyword sushi` lists places on OpenTable, without ratings. Use it only
  when the user names OpenTable.
- `search --provider yelp --name` finds some shops by name, without ratings. Use it only when the user names Yelp.
