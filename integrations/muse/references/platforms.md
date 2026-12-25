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
- `to_confirm`: time is unconfirmed; offer in order: `choose_course` (show `plans`, recheck with `--plan-id`), `send_request` (shop must accept), `open_page` (`form_url`), `phone` (`telephone` / `telephone_url`), `walk_in` (queue only).
- Prices, courses and cancellation terms belong to the selling platform.
- `reason: plan_not_sold`: offer the listed `plans` instead.
- No `also_on`: no proven match. Never offer a page with only a similar name.

## Book on another platform

- `booking-check` returns the prefilled URL when supported. Open it in Muse's browser, never as a bare link in chat.
- Show restaurant, Japan date, time and party with it. The user reads the terms and submits there.
- No Tabelog login, guest booking or V points.
- If login, a card, 3D Secure, a passkey or a bot check is needed, show a tappable card (never a bare link) to open the official page in Muse's browser; Safari or Chrome logins never reach Muse.
- Never ask for passwords, codes or cards in chat. After the user completes them on the official page, keep checking live seats without re-asking consent.
- OMAKASE has no guest path and needs login plus a saved card even to view `/r/<slug>/reservations/new` (else redirects to `/users/profile/credit_card/edit`). Say its ~¥390/seat fee is non-refundable. Its listing badge is paid-member only; unread seats are not full.
- Nothing is booked until the user confirms. Then collect date, time and booking number, save the record, and offer a reminder.
- Changes/cancellations stay on that platform: TableCheck (email link), Ikyu (`https://restaurant.ikyu.com/me/reservations`), Hot Pepper (`https://www.hotpepper.jp/CSP/yoyaku/`). Check `cancel_policy` / `reserve_limits` first; run `bookings update` after.
- Waitlists work on Tabelog, TableCheck and Ikyu (`waitlist add --provider ...` or `--also all`). Hot Pepper needs `--plan-id` or a seat-only plan for time watches.
