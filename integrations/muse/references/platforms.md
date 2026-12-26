# Other platforms

Tabelog is the main source. TableCheck, Ikyu, Hot Pepper and, for counter dining or a high budget,
OMAKASE are searched beside it.

| Need | Section |
|---|---|
| Read `sources`, `elsewhere`, `also_on` or `unrated` | What the output means |
| Tabelog has no online booking, or the slot is full | The same place elsewhere |
| The picked place is not from Tabelog | Book on another platform |

## What the output means

| Field | Meaning |
|---|---|
| `provider` | Where this place was found |
| `quality_band: unrated` | No Tabelog rating was found. It is not a low rating, and the place may still have one. `source_rating` is the other platform's own rating: name that platform |
| `also_on` | Pages of the same restaurant on other platforms, already matched, with that platform's own `rating` and `reviews` when known. Name the platform and never average them |
| `elsewhere` | Up to three places found only on another platform |
| `venue` | Facts, offers and dietary evidence. Keep all warnings. Missing evidence never proves safety. |
| `sources` | One state per platform |

- States: `ok`, `late` (slower than Tabelog), `no_area` and `no_cuisine` (no such list there),
  `paused`, `limited` or `refused` (it stopped us), `failed`, `not_connected`.
- Mention a state only when it changes the answer: Tabelog `limited` or `failed`, so these
  places have no Tabelog rating.
- A platform that is not `ok` says nothing about seats: never "full".
- For a place in `elsewhere`, use `detail --url <url>`, then treat it as a pick.
- Never compare or average ratings of different platforms.

## The same place elsewhere

- Compare once: `booking-check --also all --url <picked-url> --area <area> --date <date> --time <time> --people <n>`. Add `--summary <summary>` (or `--name <name>`) so others answer if Tabelog is limited. Use proven pages only; recheck the chosen seller before booking.
- `identity.confirmed: false`: matched by name alone. Show its address and confirm before booking.
- Full on one platform and free on another are both true.
- `to_confirm`: time is unconfirmed; offer in order: `choose_course` (show `plans`, recheck with `--plan-id`), `send_request` (shop must accept), `open_page` (look up the times at `form_url` yourself), `phone` (`telephone` / `telephone_url`), `walk_in` (queue only).
- Prices, courses and cancellation terms belong to the selling platform.
- `reason: plan_not_sold`: offer the listed `plans` instead.
- No `also_on`: no proven match. Never offer a page with only a similar name.

## Book on another platform

- After the final confirmation, open `form_url` in Muse's background browser, fill in the form and submit it yourself. Never hand the user a link to finish.
- TableCheck books as a guest. Ikyu, Hot Pepper and OMAKASE need the user's login there. No V points.
- The user does only the login, card, 3D Secure, passkey or bot check. Show a tappable card for it, never a bare link; it opens in Muse's browser, which Safari and Chrome logins never reach. Then recheck the seat and go on to submit without asking again.
- Never ask for passwords, codes or cards in chat.
- If a price, rule or time on the page differs from the confirmation, stop and ask.
- OMAKASE needs a saved card even to view its form. Say its ~¥390/seat fee is non-refundable. Its listing badge is paid-member only; unread seats are not full.
- Only a completion page or booking number proves a booking.
- Changes/cancellations stay on that platform: TableCheck (email link), Ikyu (`https://restaurant.ikyu.com/me/reservations`), Hot Pepper (`https://www.hotpepper.jp/CSP/yoyaku/`). Check `cancel_policy` / `reserve_limits` first; run `bookings update` after.
- Waitlists work on Tabelog, TableCheck and Ikyu (`waitlist add --provider ...` or `--also all`). Hot Pepper needs `--plan-id` or a seat-only plan for time watches.
