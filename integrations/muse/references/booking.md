# Booking reference

Parameters and edge cases for `FLOW.md` States 6-12. Run the state in
`FLOW.md`, and read the section here with the same number. `FLOW.md` owns the
order, the gates and what is forbidden. `DESIGN.md` owns how cards look.
`tabelog.py <command> --help` lists every option.

Talk to the user in their language. Everything typed into a Tabelog form or note
is Japanese. Every date and time is Japan time.

| Task | Section |
|---|---|
| Check a picked place, or its seats | State 6 |
| Collect details, log in, use points, confirm | State 7 |
| Submit, success card, calendar, reminders | State 8 |
| Wait for seats | State 9 |
| Change or cancel | State 10 |
| Points, visit history | State 11 |
| Ask about a finished visit | State 12 |
| Favorites | Favorites |
| Children, 9+ people, late arrival, payment, accessibility | Special cases |

## State 6: check the place and the slot

- For a named restaurant, find its exact branch with `detail` or `search`
  before checking seats. Same-named places exist across Japan.
- Read `reservation_policy`. Some places refuse agent reservations or require
  the diner's own mobile number. Tell the user before collecting anything.
- `booking-check --url <url> --date <date> --time <time> --people <n>` takes 1-2
  seconds and needs no login. It returns the exact slots, the prefilled
  `form_url`, plan ids, the free-cancellation deadline and whether login is needed.
- `vacancy --days 7` finds the nearest open slots for one chosen restaurant.
  `available: false` alone does not mean sold out. Provider errors, no match and
  nearby-only slots are unconfirmed.
- `online_booking: false` means phone or walk-in only. `null` means unknown, so
  confirm on the Japanese page. A localized page that says "cannot book" does
  not settle it either.
- Check that the restaurant serves that meal. A lunch-only place cannot take a
  dinner booking. Offer another time or place.
- "Not open yet" is not "full". Some places open bookings a fixed number of days
  ahead. Offer to wait for the opening (State 9).
- Weekly closing days, irregular holidays, New Year and Golden Week can close a
  day that looks open. The vacancy result and the form decide.

**Dietary check of the menu.** Compare what they will eat, including the menu for
a seat-only booking, with every active dietary entry: direct ingredients, hidden
sources (pork or fish stock, shrimp paste, egg, milk or wheat in batter and
sauces) and shared-kitchen contact. On a hit, offer another dish or restaurant
and submit only after the user accepts it.

### Seat-only by default

- Book seats only （僅訂座位 / 席のみ予約） unless the user explicitly says they want to pre-book a course.
  The course on the recommendation card is reference only.
- If the restaurant takes course bookings only, say in the final confirmation
  that there is no seat-only option.
- Check the seat-only （席のみ） policy for cancellation. It can differ from the
  course terms.
- When the user switches to a course, check its total, card requirement and
  cancellation terms again before the final confirmation.
- The same default covers pick-for-me auto-booking, waitlist auto-booking and changes.

## State 7: details, login, points, confirmation

### Missing date, time or party size

- `tabelog.py picker --lang <lang> --name <restaurant> --rating <r> --out <dir>/picker.html`
  shows the picker. Add `--date`, `--time` and `--people` for what is known.
- The chat button is the trigger. After the tap, read `{date, time, people}` with `widget.state`.
- A slot tapped on a recommendation card is in
  `selections[<restaurant name>] = {date, time}` and replaces the searched time.

### Details to collect

- Guest: booking name, reachable phone, email. Member: only what the account lacks.
- Send `booking_privacy_note` in the user's language with the question.
- Katakana reading is never required. Generate it from the name's pronunciation
  and show it in the final confirmation.
- Optional fields are not asked. Defaults are non-smoking, no occasion and no
  notes. Use what the user volunteers, plus saved dietary entries.
- The name is the one the diner gives at the door. The phone must be reachable
  in Japan. When the restaurant needs a Japanese mobile number, ask the user for theirs.
- Bring back saved name and phone for a quick confirmation instead of asking again.
- Translate volunteered allergies, occasion and notes into Japanese. Allergy:
  「アレルギーのため、えびを含む料理は提供しないでください」. Dislike:
  「羊肉は食べられません。ほかの食材の料理でお願いいたします。」 No raw food:
  「生ものは食べられません。加熱した料理でお願いいたします。」
- A note is a request, not a guarantee. For a severe allergy say that shared
  kitchens carry a risk, and suggest medication and a Japanese allergy card.

### Guest or member

| | Guest, Japanese site | Member |
|---|---|---|
| Account | None | Tabelog account |
| V points | None earned or used | Earned and usable |
| Record | Confirmation email only | Account history |
| Change or cancel | Booking number, email link and phone number | Account booking record |
| ¥440 per person fee | No | No on the Japanese site |

- The /en and /tw sites require an account, a saved card and the ¥440 fee.
  Always book on the Japanese page: drop the `/tw` or `/en` prefix.
- If a guest form insists on login or a card, stop and offer the member path.
- A guest must keep the confirmation email and check spam. Without it, changing
  or cancelling may be impossible.

**Login card.** Show a tappable list card in the user's language, never a bare link.
Title: "Log in to Tabelog". Subtitle: use LINE, Google, Apple or another linked
account, or an email code, on Tabelog's official page. It opens in the Muse
browser, because a login in Safari or Chrome never reaches Muse. With consent, you
may read a fresh code from the user's connected email and fill it in.

### Card and payment

- Prefer places and courses that need no card. When one is needed, say why in
  the final confirmation and open the payment page only with consent.
- The user types card numbers, 3D Secure codes and bank passwords on the official
  page. You see only the last four digits.
- A card held for cancellation fees does not mean the restaurant accepts cards.
  Some places are cash only or refuse foreign cards. Prepaid refunds can take weeks.
- For ramen, `payment.cash_warning` says cash only or possibly cash only. Repeat
  it in the final confirmation.

### V points

- Ask member users whether to use points and how many: all, an amount, or none.
  Run `points` first when a session is available, so "all" is a real number.
- Only places marked 「Vpoint 貯まる・使える」 accept points. One point is ¥1, in units of 10, up to the bill.
  The form's own limit wins.
- Points leave the balance at booking and return on cancellation. At the
  restaurant the user shows the confirmation page. Unused value is not paid out.
- Points from elsewhere need the V-card registration in the user's account.
  The user enters that number, never in chat.
- If the place does not accept points or the balance is unknown, say so.

### The final confirmation

- One fact per line with proper punctuation, then the confirm buttons.
  `FLOW.md` State 7 lists the facts.
- Show amounts with an approximate conversion to the user's currency.
- State any change fee is disclosed before booking, never after. If the terms
  cannot be read, say they are confirmed at booking.
- Before submitting, run `bookings list --upcoming` and look for the same
  restaurant, day or meal. Ask if one exists.

## State 8: submit, then report

- Open `form_url` in the background browser. Date, time and party are already
  filled in. Enter everything else in one pass.
- Report the booking number, date and time, and cancellation deadline.
- Search, checks, forms, submission, changes and cancellation run in the background.
  The user's browser opens only for first login, card entry, 3D Secure or a passkey.

### Success card

- `success-card --booking-json <booking.json> --out booking-success-card.html --lang <lang>`.
  Show it as `FLOW.md` State 5 describes. Plain text alone is not a report.
- Fill in values only. Take `booker_name` from the confirmation page. Leave out
  a value you could not read, so no row is invented.
- Translate every value: course by meaning (たべごろコース is "at its best"), policy,
  notes and dining time. The generator rejects leftover kana and Japanese
  counters. Restaurant name and address stay original.
- `total` is the full amount with tax, service and a conversion. `deposit` is its own line.
- `cancellation` and `change_policy` are short phrases. The full terms belong in
  the final confirmation.
- `notes`: arrive 10 minutes early, late arrival, dining duration, and
  `!!cancellation fee!!`. The card has no field for used points, so write them here.
- Points earned: pass `v_points_earned` from the confirmation page, or
  `v_points_earn_eligible: true` with `party_size` and `visit_time`. Dinner earns
  50 per person and lunch 10, about 9 days after the visit. Leave it out for
  guests and places that are not eligible.
- Under the card put chat buttons "Cancel booking" and "Change booking". They are the only triggers.

### Calendar

The paired device is the only calendar path. `FLOW.md` State 8 owns when to add an event.

- `calendar.events.create` takes `events_json`, a JSON array as a string. `start_date` and `end_date`
  need an offset, such as `2027-02-01T19:00:00+09:00`. Add `timezone: Asia/Tokyo`.
- Title is the restaurant name, location the address, `reminder_minutes: 1440`. The length is the known
  dining limit, otherwise 2 hours.
- Notes have one fact per line: number, party, course, total, cancellation deadline.
- Success returns `calendar_name` and `events[].item_id`. Pass `calendar_added: true` and `calendar_name` to the card.
- Save `calendar_added`, `calendar_source: device`, `calendar_name` and `calendar_id` in the local
  record. The event id is never persisted.
- To delete, `calendar.events.delete` takes `targets_json` with `{"event_id": <item_id>}`.

### Record and reminders

- `bookings add --booking-json <booking.json>` saves the booking in the user's Muse only.
- Schedule a reminder for the day before the visit in Japan, in the user's
  morning. If the visit is today or tomorrow, remind in this conversation.
- The reminder has restaurant, date, weekday, party, cancellation deadline, arrive
  10 minutes early, watch for messages from the restaurant, and call if late.
- `bookings reminders --within-days 1` lists what is due. Add `--mark` after reminding.
- `reminder_day_before: false` in the booking JSON turns it off, only when the user asks.
- Limited points expire on the 28th, six months after the visit. Schedule a reminder
  30 days before that date.

## State 9: wait for seats

1. Collect the State 7 details and show the cancellation, card and points terms once.
   The user's yes authorizes booking on opening.
2. `waitlist add --name <name> --url <url> --area <area> --date <date> --time <time> --people <n>`.
3. Schedule `waitlist check`. Check more often as the date gets closer, at polite
   intervals. It only reads availability and never books.
4. On `available: true`, book at once, then report the result.
5. Run `waitlist remove --index <n>` and stop the schedule when it ends. Expired
   watches are marked and no longer checked. Close them with the user.

An existing watch is separate from recommendations. Keep its restaurant and slot
unless the user picks another.

## State 10: change or cancel

### Change

1. Offer date, time, party size, seating and notes with their current values.
   Fields the user does not mention stay the same.
2. Check the new slot with `vacancy` or `booking-check`. If it is not confirmed,
   leave the booking alone and offer near slots or a wait.
3. Compare the total, and check the change fee, the change deadline and whether the
   old booking is already in its cancellation-fee period. If a fee cannot be read, say so.
4. Show old → new, one fact per line, with the Japanese note. If the old booking
   had a course, flag course → seat-only.
5. On the Japanese site open the booking record and look for 予約変更. A guest booking
   opens with booking number, email link and phone number, without an account.
6. With a change entry, edit in one pass and submit once. Without one, book the new slot,
   verify its number, cancel the old booking and verify that too.
7. If the new booking fails, the old one stands. If only the cancellation fails,
   report both booking numbers and the fee risk at once.

### Cancel

- Confirm restaurant, date, time and fee first. Then submit once.
- Report restaurant, date, number, fee, that the restaurant was told, and refunded points.

### Update everything else

- Change: `bookings update --booking-number <n> --booking-json <new.json>` and reschedule
  the reminder. Points are recalculated, so ask again before using them.
- Cancel: `bookings update --booking-number <n> --status cancelled` and delete the reminder.
- Calendar: find the event with `calendar.search`, using the old visit date after a change. Then use
  `calendar.events.update` or `calendar.events.delete` on that event.
- After a change, the new success card carries the calendar result.
- A place with no online booking cannot be changed online. Give its phone number.

## State 11: points and visit history

### Session sync

- `session-sync --purpose <purpose> --consent --browser-state unknown|logged_in|logged_out`
  prints the plan. Start with `unknown`. Purposes: `history`, `visited-list`, `points`, `points+history`.
- The browser task returns `{"version":1,"pages":[...]}`. Each page has `final_url`, `title`,
  `visible_text`, `links[{text,href}]`, and optional `rows` (cell arrays) and `purpose`.
- Follow only the links the plan names: 予約一覧, 行った (tag it `visited-list`) and 次へ. The limit is five
  history pages and two points pages. Stop on 403, 429, a bot check or a login page.
- Pipe the same envelope on stdin to each command you have consent for:

| Data | Command |
|---|---|
| Bookings | `history --consent --envelope-stdin` |
| Visited places | `history --consent --envelope-stdin --visited-list` |
| Points | `points --envelope-stdin` |

- If no envelope is possible, pass `innerText` with `--text-stdin` and say pages may be missing.
- `--cookie-stdin` is for a host that hands over cookies. Muse does not.
- Take the reviewer id from the profile link, never a guess.
- If the user already has a cookie file or a saved page, use `--cookie-file` or
  `--html-file` once. Do not ask for one or suggest an exporter.

### Points

- Report balance, limited balance, expiry and history exactly as returned.
- When `expiry_alerts.remind` is true, tell the user now: amount, date, days left.
  Otherwise schedule a reminder for `remind_from`.
- `login_required: true` means no session. Follow State 7 login.

### Visit history

- Offer once: 「要我看你以前去過的餐廳，之後推薦更準嗎？只在你自己的 Muse 裡分析，不上傳。」
  Without a yes, recommend from this conversation and do not ask again.
- `history --consent --save-profile` keeps only a taste profile. `history --revoke`
  deletes it, and you confirm in one line.
- On `consent_required`, `login_required` or `history_link_not_found`, stop and say
  why. Guest bookings have no history.
- The profile adds a small ranking bonus. What the user asks for now comes first,
  then allergies and dislikes, then the profile. Keep suggesting new cuisines.
- Explain by pattern: 「你常吃清湯系，這間應該合你」. The user can ask what was learned,
  correct it or delete it.

## State 12: after the visit

- One warm line in normal conversation: 「昨天那間關東煮如何？湯頭合你嗎？」 Ask when
  it teaches something new, such as a new cuisine, area or price range.
- If attendance is unknown, the question settles it. "Didn't go" closes it.
- Save liked or disliked, standout dish, portion, value, mood and whether they would return.
  Say how it helps: 「記下來了，下次找湯頭清一點的」.

## Favorites

- The heart on a card saves to widget state
  `{favorites: [names], selections: {...}}`. Keep both keys when writing.
- After showing cards, save new hearts with `favorite add --summary <recommend-summary.json> --rank <n>`.
- "Show favorites" is `favorite list`. "Compare favorites" is
  `favorite compare --out-dir <dir> --lang <lang>`, shown like other cards.
- Remove with `favorite remove --index <n>`. A name that matches several is refused.
- Favorites are snapshots. Check `detail` and `vacancy` again before booking one.

## Special cases

- **Children**: ask only if the user mentions them: how many, ages, stroller or high chair. They usually
  count as guests and may need a child course. Some places have an age limit. Confirm it on the Japanese page.
- **9 or more people**: give the phone number after the pick and suggest calling.
  If they prefer online, check the real number. When `large_party.action` says no
  seats, suggest a private-room plan or another place. Deadlines, minimums and
  cancellation terms are stricter. Splitting needs the user's approval.
- **Courses**: many need two or more people, start everyone together or have a
  minimum spend. State the start time, time limit and last order when known.
- **Running late**: call the restaurant as early as possible. Many cancel after a
  short wait and charge the fee. Promise no grace period the restaurant did not state.
- **No-show**: it can cost the full fee and the points.
- **After midnight**: a late slot belongs to the next calendar day unless the form
  shows otherwise. Confirm which date it shows.
- **Diet and age**: "vegetarian option" or "halal option" is not certification.
  Pregnancy and food limits go in the Japanese note. Alcohol is from age 20.
- **Access**: ask when relevant. Stairs, counter seats and tatami can rule out a place.
- **Celebrations**: outside cake, corkage, plates and flowers may be refused or charged. Ask through the note.
- **Receipts**: split bills and 領収書 are requested at the restaurant.
- **Restaurant changes**: a restaurant can change or cancel by email or phone. Check
  the booking record when the user mentions an odd message. Bad weather does not waive fees by itself.
- **At the restaurant**: staff may not speak the user's language. The success card
  shows the Japanese name, address and phone.
- **Sharing**: screenshots and calendar invites reveal the plan. Say so before sharing.
- **User data files**: updating the skill keeps them. If one is damaged, stop and report it.

For error wording, see "Errors" in `references/recommendation.md`.
