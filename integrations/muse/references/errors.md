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
| No results | The conditions were too strict. Offer to loosen them. This is not "sold out". Still none: "Not found by the program" below |
| Page cannot be read | The page may have changed. Offer the restaurant's link |
| `login_required` | Offer guest booking or the official login |
| Python below 3.12 | The skill needs Python 3.12 or newer |

- Read pages at the program's pace. It stops itself on 401, 403 or 429, and sends nothing
  while `wait` is not ready.
- Never work around a refusal with a browser, another tool or a faster rate.
- If a page cannot be read, say so. Never invent a rating, address or seat.

## Not found by the program

The web is the second step, never the first. Use it when:

- nothing fits after loosening the conditions once, or the user does not want to loosen them.
- a restaurant the user names is on none of the platforms.
- the user asks for a detail that the output does not have, such as a menu or a closed day.

Fewer than five places is not "nothing". A 401, 403, 429 or failed read is not either: follow the table above.

1. Say so in one line, such as 「訂位平台上沒有，我上網找一下」.
2. Search at most twice. Prefer the restaurant's own site, then the town's tourism site or a known guide.
   Never use the web to reach a site that refused the program.
3. Look up a name you found once with `tabelog.py search --area … --keyword …`. If it is listed, go on as usual.
4. Otherwise give up to three places as text, not cards: name, why it fits, link. Say that they come from the web and
   were not checked. Name the site of any rating, and leave out what the page does not say.
5. To book one, give its official page or phone number. Do not say that seats are free.
