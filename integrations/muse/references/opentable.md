# OpenTable

Muse holds a built-in OpenTable connector. Call it yourself and follow its own documentation for the calls.
Tabetai proves the restaurant and names the seat state.

## When to ask

- After a pick, when no other page confirms the slot, or when the user names OpenTable or asks to compare.
- Not during a search or recommendation, and not when the exact slot is already confirmed.
- It takes at most 20 people. Never split a party.
- No connector, or the user declines it: skip it silently, unless the user named OpenTable. It never means "full".

## Check the seat

1. Look up the restaurant once by its original name and city (`Tokyo`, not the ward; `New York`). Nothing found: try one other
   spelling, then stop.
2. Send the records to `opentable-match --url <picked-url> --people <n>` on stdin. `--help` lists the fields.
   Leave out what the connector did not give.
3. Only `proven` continues. Drop `possible`, unless the user named the restaurant: then show name and address and ask once.
4. Ask availability for that id, from the wanted time to 150 minutes later. Send the answer to
   `opentable-offer --date <date> --time <time> --people <n>` at once, because seats are valid for 90 seconds.
5. Show it as OpenTable with its state and `times`. `not_checked` and `failed` are not "full". `cancellation: null` is
   unknown, not free. Name its rating as OpenTable's own.

One call at a time. A failed read may be repeated once. After `stop: true` make no more OpenTable calls for this request.
Never show or save slot links or lock data.

## Book, change or cancel

- Print the connector's terms line word for word, then book through the connector after the one final confirmation.
- If another booking exists for that meal, settle it with the user first.
- Unknown outcome: never repeat the call. Read the booking back. If that is impossible, say that it may have gone
  through and where to check.
- Only a confirmed outcome is a booking. Put `provider: "opentable"`, `provider_id` and the confirmation id as
  `booking_number` in the success card JSON and save it with `bookings add --booking-json`.
- Change and cancel with that saved id through the connector, and update the record only after it confirms.
- There is no waiting list here.
