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
| No results | This is not "sold out". Go on as below |
| Page cannot be read | The page may have changed. Offer the restaurant's link |
| `login_required` | Offer guest booking or the official login |
| Python below 3.12 | The skill needs Python 3.12 or newer |

- Read pages at the program's pace. It stops itself on 401, 403 or 429, and sends nothing
  while `wait` is not ready.
- Never work around a refusal with a browser, another tool or a faster rate.
- If a page cannot be read, say so. Never invent a rating, address or seat.

## The program or the web

| The user | Do |
|---|---|
| Wants a change: cheaper, nearer, quieter, another cuisine | The program again, with that change |
| Likes none of them, without a reason | Ranks 6-10, then one new search. Still no, or nothing new: the web |
| Got nothing that fits, or only another cuisine or a far area | The web at once, for the same wish. Offer looser conditions with that answer, not before it |
| Got fewer than five | Show them, and offer to look on the web for more |
| Names a restaurant | `tabelog.py search --name 久兵衛 --area 銀座`. `found: false`: the web |
| Asks what the output lacks: a menu, a closed day, queues | The web, for that fact only |
| Wants what platforms rarely list: a stall, a market, takeaway, an event, a new shop, one from TV | The web at once |
| Asks you to look on the web | The web at once |

If a platform refused or failed, say so. The web may still find other sources, but never open the site that refused.

1. Say it in one line, such as 「訂位平台上沒有，我上網幫你找」. Do not ask first. Search at most three times.
2. Prefer the restaurant's own site, then the town's tourism site or a known guide. Check that it is still open.
3. Look each name up once with `search --name`. A listed one gets the usual answer and booking.
4. Give the others, up to three, as text and not cards: name, why it fits, link. Say that they come from the web and
   were not checked by us. Name the site of any rating, and leave out what the page does not say.
5. To book one, give its official page or phone number. Do not say that seats are free.
