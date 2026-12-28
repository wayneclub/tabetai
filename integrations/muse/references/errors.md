# Errors and limits

What to say and do when a command fails. An error that carries `next_step` or
`choices` already says it, so follow that first.

Errors arrive in English as `{"error": "..."}`. Explain them in the user's language
with a next step. Do not paste them.

| Case | Say and do |
|---|---|
| `retry_exhausted` | It failed after 3 attempts, and why (`failure_reason`). Try later or change the request. Do not run it again |
| 429 | The site is limiting requests. Tell the user, run `wait`, repeat once, then stop |
| 401 or 403 | The site refused access. Tell the user and stop |
| `provider_not_in_country`, `use_host_connector`, `no_seat_source` | That platform cannot answer for this country, and nothing was searched. Do its `next_step`. Never say "no results" or "full" |
| No results | This is not "sold out". Judge what helps, as below |
| Page cannot be read | The page may have changed. Offer the restaurant's link |
| `login_required` | Offer guest booking or the official login |
| Python below 3.12 | The skill needs Python 3.12 or newer |

- Read pages at the program's pace. It stops itself on 401, 403 or 429, and sends nothing
  while `wait` is not ready.
- Never work around a refusal with a browser, another tool or a faster rate.
- If a page cannot be read, say so. Never invent a rating, address or seat.

## The program or the web

Judge from the whole chat. These are facts to weigh, not cases to match.

- **The program** knows places on four booking sites, with ratings, prices and seats, and can book them. It knows
  little of stalls, markets, events, new openings, today's queues, or why people talk about a place.
- It does not say when it fails. It fills a thin list with other cuisines or a wider area, so compare
  the places with the wish, not their number.
- **The web** knows more, but a page may be old or wrong, and nothing there is checked or booked by us.
- Hear the reason behind a "no". One you can search for, such as price, goes back to the program. If you
  cannot tell what is wrong, the same search will miss again: change the direction, or ask one short question.
- Searching costs seconds, a question costs the user a turn. Ask only when a wrong guess would waste more.
- Both can go in one answer. Before sending, ask yourself if it settles what the user wanted.

Whatever you choose:

- `tabelog.py search --name <name> --area <area> --live` looks one name up on every site. Try it before saying a place is
  not listed, and for each place found on the web: a listed one gets cards and booking.
- Show the others as text, not cards, with links. Say that they come from the web and were not checked by us.
  Name the site of a rating. Leave out what the page does not say, and never say that seats are free.
- Never open a site that refused the program. Other sources are fine.
- Say in one line that you are looking on the web. Three searches are enough for one wish.
