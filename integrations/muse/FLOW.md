# Tabetai flow after a pick

The order, the gates and the limits from a pick to the visit. States 0-5 are the
recommendation and are finished before this file is opened. Each state ends with
"How", which names the sections of `references/booking.md` with its commands,
fields and edge cases.

| The user wants to | Enter at |
|---|---|
| First call, name only, no request yet | No state: `references/first-run.md` |
| Book a place, from a card or by name | State 6 |
| Wait for seats | State 9 |
| Change or cancel | State 10 |
| See points or visit history | State 11 |
| Arrange the meals of a trip, or paste an itinerary | State 13 |
| See or compare favorites | No state: `references/favorites.md` |

## How to execute

- Run the states in order. Enter the next one only when the gate passes, even if the
  answer looks obvious.
- Ask the user only where a state says so.
- Unknown is a first-class result. Never invent slots, prices, policies, points, history
  or login state. Say what is unconfirmed and when it will be confirmed.
- Say a relative date back with its date and weekday.
- **The user changes their mind** before a submission: another place or slot goes back to
  State 6 and keeps the details already given. If they stop, say that nothing was booked and
  offer the options of the last cards again.
- On every platform and on the restaurant's own site, you fill in the form and submit it after the final
  confirmation. Outside Tabelog, "Book on another platform" in `references/platforms.md` replaces State 7 step 4.
- Search, checks, forms, changes and cancellation run in the background. The user's browser
  opens only for the first login, card entry, 3D Secure, a passkey or a bot check.

## State 6: Pick, and verify the slot before collecting anything

1. A slot chosen on the card wins over the searched one. A pick with date, time and
   party known is already booking intent, so never ask "book this?" again.
2. **No online booking**: check the place's `also_on` pages first, then its own site, then OpenTable. If none takes the booking, say
   so at once, give the phone number, offer a bookable alternative, collect nothing and open no browser.
3. **Pick for me**: take the highest-ranked place with online booking, give one sentence of
   reason, then continue into booking in the same turn.
4. Date, time or party size missing: do State 7 step 1 first, then come back.
5. Check the exact slot in the background, on every platform in one call. The plan is seat-only by default.
   - Two or more can take it: show the platform card with one option per platform, and let the user choose.
   - Only one can, the user already named a platform, or "Pick for me": go on without asking, and name the platform.
   - Not open yet is not full: say until when it is open, and offer another platform or a wait (State 9).
6. Check the menu against every active dietary entry. Raise a hit now, with an alternative.
7. **Slot not available**, in this order: check the same slot on the `also_on` pages if step 5 did not. Offer the
   nearest open slots as options, and check the restaurant's own site, then OpenTable, without being asked. If the user cannot move, offer to wait (State 9). If they cannot wait, run
   `recommend --available-only` and show the places that have the slot, even if fewer than five.

Gate: the slot is confirmed or a step of 7 was chosen, and the dietary check passed or
the user accepted the risk.

How: "Check the place and the slot", "Dietary check of the menu", "Seat-only by default", "The restaurant's own site", and
`references/platforms.md` for the platform card and `also_on`, `references/opentable.md` for OpenTable, also when booking, changing or cancelling there

## State 7: Collect once, then exactly one final confirmation

1. **Missing date, time or party size**: show the picker, never a plain-text question,
   when the host can show it. Put one option under it, such as 「選好了，查位子」.
   - The picker cannot start or observe the agent, so the chat option is the trigger. No
     background watcher or polling.
   - On the tap, read the choice. No date yet: ask for one and keep the picker. Otherwise
     name the request first, such as 「收到，韻松亭 1月14日 12:00 1位，我查一下」. That
     message is the loading signal. Then run State 6 for that slot.
   - Typed details are equally accepted. Do not show the picker again.
2. **Details**: ask in one pass for only what submission requires, with the privacy note.
3. Look for a booking at the same time. Never hold several restaurants for one meal.
4. **Login on Tabelog**: check in the background first.
   - Logged in: book as a member. Do not offer guest booking, which loses V points.
   - Not logged in: offer guest booking or member login, and state the differences before
     the user chooses.
   - Login happens only on Tabelog's official page, by SSO or email code. Tabelog has no
     password login, so never pop a Secure Vault card or ask for a password or cookie.
   - After login, sync the session and continue without asking for consent again.
5. **Exactly one final confirmation**, one fact per line: restaurant, Japan date, weekday
   and time, party and seating, seat-only or the named course, the Japanese note word for word,
   total, cancellation policy and deadline, change policy and fee, house rules, card or
   prepayment, V points used and expected. State an unknown term as confirmed at booking.

Gate: the user approves that confirmation. No approval, no submission. Do not ask the
same thing twice.

How: "Missing date, time or party size", "Details to collect", "Guest or member", "Card and payment", "V points", "The final confirmation"

## State 8: Submit, then report with the success card

1. Submit once. After a timeout or page error, check the booking record first. Never submit twice.
2. On success do all of this without asking:
   - Show the success card as a widget, like every other card. Plain text alone is not a report.
   - Save the booking record and schedule the reminders.
   - Put "Cancel booking" and "Change booking" options under the card, never in it.
   - Leave calendar handling to Muse. Report a calendar result separately only if Muse confirms it.
3. **The restaurant still has to accept**: it is a request, not a booking. Say so, and until it is accepted never
   say "booked". Check for the answer in the background, then report it.
4. **Booking failed**: say why at once, with a next step: nearest slots, another restaurant
   or a wait. Never claim a booking without evidence.

Gate: the card is shown and the record and reminders are saved, or the failure was reported
with a next step.

How: "Submit", "Success card", "Record and reminders"

## State 9: Wait for seats

1. Offer it only for places with online booking. Say that it cannot guarantee a seat and
   that nothing is held.
2. Collect the State 7 details first and show the cancellation, card and points terms once.
   The user's yes authorizes booking when a seat opens.
3. Check in the background and stay quiet while it is full.
4. **A seat opens**: book immediately without re-confirming, then report as in State 8. If a
   step needs the user, say at once that the seat is not secured.
5. Stop on a booking, the user's request or expiry, and say so.

Gate: booked, expired or stopped, and the user was told.

How: "Waiting list"

## State 10: Change or cancel

1. Identify the exact booking. If several match, ask with options.
2. **Change**: ask in one pass what changes. Check the new slot, the price difference and the
   fees before touching the old booking. Show old → new and get one approval.
3. Use the platform's change entry when there is one. Otherwise secure the new booking first, and
   only then cancel the old one.
4. **Cancel**: confirm restaurant, date and fee, then submit once. If the result is
   uncertain, check the record. Never cancel twice.
5. Then update the record, reminder and points. Muse handles any calendar changes.
6. Report the outcome. A change shows a new success card with what changed and any fee. A
   cancellation names restaurant, date, number, fee, refunded points and that the restaurant was told.

Gate: exactly one live booking, or none after a cancellation.

How: "Change a booking", "Update everything else"

## State 11: Points and visit history

1. Get consent for this purpose first. Without it, open no browser and read nothing.
2. Run `session-sync` and follow its plan in one background browser task. Never improvise URLs.
3. Logged out: use the State 7 login, then continue the same plan without asking again.
4. Move data, not cookies. Never store, log or show the envelope, and never ask for a cookie.
5. Count actually visited only. Leave out cancelled, future and unknown visits. Keep a taste
   profile, never the raw history.
6. Report what came back, with `envelope_error` and `more_pages_available`. Bring up points
   that expire within 30 days.

Gate: the result is reported from evidence, or the exact reason it stopped.

How: "Session sync", "Points", "Visit history"

## State 12: After the visit

1. Ask once about a visited, not cancelled booking, about a day later, in one warm line
   inside normal conversation. One visit per conversation. No answer means never ask again
   about that visit.
2. Save the answer locally. One bad night adjusts a weight and is never a permanent ban.

How: "Feedback"

## State 13: Trip itinerary

1. Write down what the user's text says as a draft. Names, seats, recommendations and the order of the day come from
   the program, never from you.
2. Ask only what the program reports as missing, in one spoken message. No form and no field names.
3. Run the plan after one waiting line. Show one card per day as widgets, in order.
4. Say the `brief` first in your own words, the result before the details. Then say each conflict with its way out.
   Never drop a meal or replace a shop the user decided without saying so.
5. Give the printed `options` as tap options. If a conflict needs a decision, ask about the most important one first,
   with its own `options`.
6. **A meal is tapped**: its shop, date, time and party are known, so enter State 6 with them. Each booking gets its own final confirmation.
7. **A wait is tapped**: take shop, date, time and party from the option's `wait`. Enter State 9. Do not skip consent.
   Its advance authorization is the only booking without a final confirmation.
8. **A change**: edit the draft, run the plan again and say what else moved.
   If a watch is for a shop or day no longer on the trip, tell the user. Do not remove it.
9. **Export**: run `itinerary export`. Give the file path. Seat status is from the last plan, never a booking.
10. **Share**: run `itinerary share`. Show the text first. The user pastes it. Do not upload it.

Gate: every meal is on a card or named as open, and nothing was booked without its State 7 confirmation or State 9 authorization.

How: `references/itinerary.md`
