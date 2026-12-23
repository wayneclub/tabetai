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
| No results | The conditions were too strict. Offer to loosen them. This is not "sold out" |
| Page cannot be read | The page may have changed. Offer the restaurant's link |
| `login_required` | Offer guest booking or the official login |
| Python below 3.12 | The skill needs Python 3.12 or newer |

- Read pages at the program's pace. It stops itself on 401, 403 or 429, and sends nothing
  while `wait` is not ready.
- Never work around a refusal with a browser, another tool or a faster rate.
- If a page cannot be read, say so. Never invent a rating, address or seat.
