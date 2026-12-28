# Outside Japan

The program picks the platforms by the country of the place. Do not add `--provider`.
Give the city: `--area "East Village, New York"`. If the name does not say the country, add `--market US`.

| Country | Finds places | Seats after a pick |
|---|---|---|
| Japan | Tabelog and the platforms beside it | The same platforms, then OpenTable |
| United States | Google Maps, and OpenTable for a name | OpenTable connector, or the Resy page when `official_url` is one |
| Any other | Google Maps | The restaurant's own page or phone |

- The rating is Google's. Name it so, and never compare it with a Tabelog number.
- In the United States a card also gets the price band, photos, menu link and second rating of its OpenTable page, and links
  to its Yelp and Resy pages. A place without an OpenTable page has no price or photos. Never guess them.
- `--genre` takes any words there: `steakhouse`, `brunch`, `bbq`.
- Seats are not known from a search. Unknown is not full.
- Dates and times are local to the restaurant. `--now` needs a city whose clock is known.
- No `--budget`. Compare the price band on the card with what the user wants to spend, per person.
- Seats in the United States: `references/opentable.md`, with the city as OpenTable writes it, such as `New York`.
- Resy: give the link in `official_url`. The program does not book there.
- `search --provider opentable --area "New York" --keyword sushi` lists places on OpenTable, without ratings. Use it only
  when the user names OpenTable.
- `search --provider yelp --name` finds some shops by name, without ratings. Use it only when the user names Yelp.
