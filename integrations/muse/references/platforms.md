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

- Compare once with `booking-check --also all --url <picked-url> --area <area> --date <date> --time <time> --people <n>`.
  Add `--summary <summary>` for a recommended place, else `--name <name>`: other platforms can then
  answer while Tabelog is limited.
  Use proven pages only. Recheck the chosen seller alone before booking.
- `identity.confirmed: false` means the place was found by name alone. Show its address and ask
  whether it is the right one before booking.
- Full on one platform and free on another are both true.
- `to_confirm`: say that the time is unconfirmed, then offer these ways in order. `choose_course`:
  show the `plans`, then check again with `--plan-id`. `send_request`: the restaurant must accept it.
  `open_page`: see the times at `form_url`. `phone`: call `telephone`, or give `telephone_url`.
  `walk_in`: no bookings, not even by phone, so the user queues there.
- Price, course and cancellation terms belong to the platform that sells them. Never mix them.
- `reason: plan_not_sold`: the chosen plan is not sold for that visit. Offer the listed `plans` instead.
- No `also_on`: no proven match. Never offer a page with only a similar name.

## Book on another platform

- `booking-check` returns the page with date and party filled in when the platform allows it.
- Give that link with restaurant, Japan date, time and party. The user reads the terms
  and submits there. You do not log in, fill in or submit.
- No Tabelog login, guest booking or V points.
- OMAKASE needs an account and charges about ¥390 a seat, not refunded: say so with its link. Its seats are
  not read, so never call it full.
- Until the user says it is booked, nothing is. Then ask for date, time and booking number, save the
  record, and offer the reminder.
- Changing or cancelling happens on the same platform: TableCheck via its confirmation email link, Ikyu via `https://restaurant.ikyu.com/me/reservations` (logged in), and Hot Pepper via `https://www.hotpepper.jp/CSP/yoyaku/` (logged in). Check `cancel_policy` / `reserve_limits` from `booking-check` first. Run `bookings update` after.
- Waiting for seats works on Tabelog, TableCheck, Ikyu (`waitlist add --provider ...` or `--also all`). Hot Pepper checks a time only with `--plan-id` or a seat-only plan; do not offer time-slot watches there alone.
