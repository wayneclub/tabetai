# Other platforms

Tabelog is the main source. TableCheck, Ikyu, Hot Pepper and, for counter dining or a high budget,
OMAKASE are searched beside it.

| Need | Section |
|---|---|
| Read `sources`, `elsewhere`, `also_on` or `unrated` | What the output means |
| Check a pick, and let the user choose where to book | The same place elsewhere |
| The picked place is not from Tabelog | Book on another platform |

## What the output means

| Field | Meaning |
|---|---|
| `provider` | Where this place was found |
| `quality_band: unrated` | No Tabelog rating was found. It is not a low rating, and the place may still have one. `source_rating` is the other platform's own: name it |
| `also_on` | Pages of the same restaurant on other platforms, already matched, with that platform's own `rating` and `reviews` when known. Name the platform and never average them |
| `elsewhere` | Up to three places only found elsewhere |
| `venue` | Facts, offers and dietary evidence. Keep all warnings. Missing evidence never proves safety. |
| `sources` | One state per platform |

- States: `ok`, `late` (no answer in time), `no_area` and `no_cuisine` (no such list there),
  `paused`, `limited` or `refused` (it stopped us), `failed`, `not_connected`.
- Mention a state only when it changes the answer: Tabelog `limited` or `failed`, so these
  places have no Tabelog rating.
- A platform that is not `ok` says nothing about seats: never "full".
- For a place in `elsewhere`, use `detail --url <url>`, then treat it as a pick.

## The same place elsewhere

- Compare once: `booking-check --also all --url <picked-url> --area <area> --date <date> --time <time> --people <n> --summary <summary> --card platforms.html --lang <lang>`. Recheck the chosen platform before booking.
- `choices` can take the visit; `card` is there for two or more. Show it (widget); recommend one.
- `points` need a login there: state only `amount`, never a guess. `request: true` still needs the restaurant's yes.
- `day_only: true`: seats that day; say the time is not sure.
- `not_open_yet`: the last day on sale per platform, `null` when unknown. When later days open is unknown.
- `identity.confirmed: false`: matched by name alone. Show its address and confirm before booking.
- `to_confirm`: offer in order: `choose_course` (show `plans`, recheck with `--plan-id`), `send_request` (shop must accept), `open_page` (look up the times at `form_url` yourself), `phone` (`telephone` / `telephone_url`), `walk_in` (queue only).
- `reason: plan_not_sold`: offer the listed `plans` instead.
- No `also_on`: no proven match. Never offer a page with only a similar name.

## Book on another platform

- After the final confirmation, open `form_url` in Muse's background browser, fill in the form and submit it yourself. Never hand the user a link to finish.
- TableCheck books as a guest, or logged in for TC Points if the user wants them. Ikyu, Hot Pepper and OMAKASE need the user's login there. V points are Tabelog's only.
- The user does only the login, card, 3D Secure, passkey or bot check. Show a tappable card for it, never a bare link; it opens in Muse's browser, which Safari and Chrome logins never reach. Then recheck the seat and go on to submit without asking again.
- Never ask for passwords, codes or cards in chat.
- If a price, rule or time on the page differs from the confirmation, stop and ask.
- OMAKASE needs a saved card even to view its form. Say its ~¥390/seat fee is non-refundable. Its listing badge is paid-member only; unread seats are not full.
- Only a completion page or booking number proves a booking.
- Changes/cancellations stay on that platform: TableCheck (email link), Ikyu (`https://restaurant.ikyu.com/me/reservations`), Hot Pepper (`https://www.hotpepper.jp/CSP/yoyaku/`). Read their terms first; run `bookings update` after.
- Waitlists work on Tabelog, TableCheck and Ikyu (`waitlist add --provider ...` or `--also all`). Hot Pepper needs `--plan-id` or a seat-only plan for time watches.
