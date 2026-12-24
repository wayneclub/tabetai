# Other platforms

Tabelog is the main source. TableCheck, Ikyu and Hot Pepper are searched beside it. This file owns
what to say about them, and how to book a place there.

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
| `venue` | Sourced facts, seller offers and dietary evidence. Keep all warnings. Missing evidence never proves safety. |
| `sources` | One state per platform |

- States: `ok`, `late` (slower than Tabelog), `no_area` and `no_cuisine` (no such list there),
  `paused`, `limited` or `refused` (it stopped us), `failed`, `not_connected`.
- Mention a state only when it changes the answer: Tabelog `limited` or `failed`, so these
  places have no Tabelog rating.
- A platform that is not `ok` says nothing about seats. Never call it "no places" or "full".
- If the user asks about a place in `elsewhere`, use `detail --url <url>`, then treat it as a pick.
- Never compare or average ratings of different platforms.

## The same place elsewhere

- Compare once with `booking-check --also all --url <picked-url> --area <area> --date <date> --time <time> --people <n>`.
  Add `--summary <summary>` for a recommended place, else `--name <name>`: other platforms can then
  answer while Tabelog is limited.
  Use proven pages only. Recheck the chosen seller alone before booking.
- `identity.confirmed: false` means the place was found by name alone. Show its address and ask
  whether it is the right one before booking.
- Keep the answers apart: full on one platform and free on another are both true.
- `to_confirm`: say that the time is unconfirmed, then offer these ways in order. `choose_course`:
  show the `plans`, then check again with `--plan-id`. `send_request`: the restaurant must accept it.
  `open_page`: see the times at `form_url`. `phone`: call `telephone`, or give `telephone_url`.
  `walk_in`: no bookings, not even by phone, so the user queues there.
- Price, course and cancellation terms belong to the platform that sells them. Never mix them.
- `reason: plan_not_sold`: the chosen plan is not sold for that visit. Offer the listed `plans` instead.
- No `also_on` means no proven match. Offer no page that only has a similar name.

## Book on another platform

- `booking-check` returns the page with date and party filled in when the platform allows it.
- Give the user that link, with restaurant, Japan date, time and party. The user reads the terms
  and submits there. You do not log in, fill in or submit.
- Tabelog login, guest booking and V points do not apply.
- Until the user says it is booked, say that nothing is booked. Then ask for date, time and booking
  number, save the record, and offer the reminder as usual.
- Changing or cancelling happens on the same platform: TableCheck via its confirmation email link, Ikyu via `https://restaurant.ikyu.com/me/reservations` (logged in), and Hot Pepper via `https://www.hotpepper.jp/CSP/yoyaku/` (logged in). Always check `cancel_policy` / `reserve_limits` from `booking-check` first, then run `bookings update` after completion.
- Waiting for seats works for Tabelog, TableCheck, Ikyu (`waitlist add --provider ...` or `--also all`). Hot Pepper often confirms only the day, so do not offer time-slot watches there alone.
