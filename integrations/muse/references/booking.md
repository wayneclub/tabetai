# Booking reference

Commands, fields and edge cases for booking, by topic. It does not set the order of
steps. `tabelog.py <command> --help` lists every option.

Everything typed into a Tabelog form or note is Japanese. Every date and time is
Japan time.

| Task | Section |
|---|---|
| Check a picked place, its seats or its menu | Check the place and the slot, The restaurant's own site, Dietary check of the menu, Seat-only by default |
| Collect details, log in, use points, confirm | Missing date, Details to collect, Guest or member, Card and payment, V points, The final confirmation |
| Submit, success card, reminders | Submit, Success card, Record and reminders |
| Wait for seats | Waiting list |
| Change or cancel | Change a booking, Update everything else |
| Points, visit history | Session sync, Points, Visit history |
| Ask about a finished visit | Feedback |
| Favorites | Favorites |
| Children, 9+ people, late arrival, payment, accessibility | Special cases |

## Check the place and the slot

- For a named restaurant, find its exact branch with `search --name <name> --area <area> --live`
  before checking seats. Same-named places exist across Japan: with `outside_area` or
  `area_unchecked`, or more than one branch, ask which one.
- Read `reservation_policy`. Some places refuse agent reservations or require
  the diner's own mobile number. Tell the user before collecting anything.
- `booking-check --url <url> --date <date> --time <time> --people <n>` takes 1-2
  seconds and needs no login. It returns the exact slots, the prefilled
  `form_url`, plan ids, the free-cancellation deadline and whether login is needed.
- `vacancy --days 7` finds the nearest open slots for one chosen restaurant.
  `available: false` alone does not mean sold out. Provider errors, no match and
  nearby-only slots are unconfirmed.
- `walk_in_only: true` means no bookings at all, common for ramen. Tell the user to
  queue, and never to phone for a seat. Read `remarks` and `hours` for numbered
  tickets or a sign-up sheet. Offer a bookable place too if they need a fixed time.
- `online_booking: false` without it means no online booking, so phone. `null` means
  unknown: the page has no booking entry, or accepts bookings by phone only.
- Check that the restaurant serves that meal. A lunch-only place cannot take a
  dinner booking. Offer another time or place.
- `availability_status: not_open_yet` is not "full": the calendar ends at `open_until`. A place may also open its own days
  later than that and look full, so do not say why a far day has no seat.
- Weekly closing days, irregular holidays, New Year and Golden Week can close a
  day that looks open. The vacancy result and the form decide.

## The restaurant's own site

- `official-check --url <Tabelog url> --date <date> --time <time> --people <n>` finds the picked
  branch on the booking pages its own site links to, and reads the seats. Run it for one picked place
  only, after the platforms had no seat. Never run it for a list.
- With a `system` of `tablecheck`, `ikyu` or `hotpepper`, continue as for any place booked there, with its `url`.
- `exact_available`: put the branch and address in `match` and the translated `house_rules` in the final
  confirmation. After the approval open `form_url`, choose what `prefilled` lacks, add the contact details,
  accept those rules and submit. Ask the user about a required field you do not understand.
- Open a Toreta form only after the approval: choosing a time there already holds the table. On Resty,
  「予約内容を確認する」 already sends the user's details, so it needs the approval too.
- After a timeout there, say that the result is unknown and ask the user to look for the confirmation email.
- `nearby_available` or `day_available`: offer the times in `slots`. Without any, follow `to_confirm`.
- `unavailable`: online seats are gone. The restaurant may still have one by phone.
- `not_bookable_that_day` and `unsupported_party`: do not say "full". Give `phone`, and `dates` or `party`.
- `seats_not_read`: the right booking page, but no seats were read. Say so, and offer to look and book there.
- `branch_not_proven`, `no_booking_page`, `no_official_site`, `refused`, `paused` and `failed`: give
  `official_url` and `phone`. Say that its seats were not checked. Do not run it again.
- `others` lists further booking pages of the same restaurant. Mention one only when it helps.
- Never send the user to an agent that charges for making the booking, such as AutoReserve, TABLEALL or
  byFood, even when the restaurant's site links to it. Give `phone` instead.
- No V points. Changing or cancelling uses the link in the confirmation email. That link is a secret,
  so never ask for it, store it or repeat it.

## Dietary check of the menu

Compare what they will eat, including the menu for a seat-only booking, with every active
dietary entry: direct ingredients, hidden sources (pork or fish stock, shrimp paste, egg,
milk or wheat in batter and sauces) and shared-kitchen contact. On a hit, offer another
dish or restaurant and submit only after the user accepts it.

## Seat-only by default

- Book seats only （僅訂座位 / 席のみ予約） unless the user explicitly says they want to pre-book a course.
  The course on the recommendation card is reference only.
- If the restaurant takes course bookings only, say in the final confirmation
  that there is no seat-only option.
- Check the seat-only （席のみ） policy for cancellation in `booking-check`. It often differs from the course terms:
  Tabelog's `free_cancellation` has `seat_only` and `course`, elsewhere the chosen plan's own `rule` or
  `cancel_policy` comes before the shop's. TableCheck fees are often only in `house_rules`, so read all of it.
- No deadline there, null, or `form` in `read_failed`: not known. A fee may already apply. Say so before the
  approval, and never call it free.
- When the user switches to a course, check its total, card requirement and
  cancellation terms again before the final confirmation.
- The same default covers pick-for-me auto-booking, waitlist auto-booking and changes.

## Missing date, time or party size

- `tabelog.py picker --lang <lang> --name <restaurant> --rating <r> --out <dir>/picker.html`
  shows the picker. Add `--date`, `--time` and `--people` for what is known.
- `widget.state` returns `{date, time, people}`.
- A slot tapped on a recommendation card is in
  `selections[<restaurant name>] = {date, time}` and replaces the searched time.

## Details to collect

- Guest: booking name, reachable phone, email. Member: only what the account lacks.
- Send `booking_privacy_note` in the user's language with the question.
- Katakana reading is never required. Generate it from the name's pronunciation
  and show it in the final confirmation. Use the user's own if they give it.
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

## Guest or member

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

## Card and payment

- Prefer places and courses that need no card. When one is needed, say why in
  the final confirmation and open the payment page only with consent.
- The user types card numbers, 3D Secure codes and bank passwords on the official
  page. You see only the last four digits.
- A card held for cancellation fees does not mean the restaurant accepts cards.
  Some places are cash only or refuse foreign cards. Prepaid refunds can take weeks.
- `payment.cash_warning` says cash only, no credit cards or, for ramen, possibly
  cash only. Repeat it in the final confirmation.

## V points

- Ask member users whether to use points and how many: all, an amount, or none.
  Run `points` first when a session is available, so "all" is a real number.
- Only places marked 「Vpoint 貯まる・使える」 accept points. One point is ¥1, in units of 10, up to the bill.
  The form's own limit wins.
- Points leave the balance at booking and return on cancellation. At the
  restaurant the user shows the confirmation page. Unused value is not paid out.
- Points from elsewhere need the V-card registration in the user's account.
  The user enters that number, never in chat.
- If the place does not accept points or the balance is unknown, say so.

## The final confirmation

- End with the confirm buttons.
- Show amounts with an approximate conversion to the user's currency.
- If a change fee or another term cannot be read, say it is confirmed at booking.
- `bookings list --upcoming` shows bookings to compare. Ask if one has the same restaurant, day or meal.

## Submit

- Open `form_url` in the background browser. Date, time and party are already
  filled in. Enter everything else in one pass.

## Success card

- `success-card --booking-json <booking.json> --out booking-success-card.html --lang <lang>`.
- Fill in values only. Take `booker_name` from the confirmation page. Leave out
  a value you could not read, so no row is invented.
- Translate every value: course by meaning (たべごろコース is "at its best"), policy,
  notes and dining time. The generator rejects leftover kana and Japanese
  counters. Restaurant name and address stay original.
- `provider` is the platform that took the booking, `official_site` for the restaurant's own. It is shown, because
  changes happen there. `rating` is Tabelog's only.
- Request sent, not yet accepted: `status: "requested"`. The card and the record then say so.
- `total` is the full amount with tax, service and a conversion. `deposit` is its own line.
- `cancellation` and `change_policy` are short phrases. The full terms belong in
  the final confirmation.
- `notes`: arrive 10 minutes early, late arrival, dining duration, and
  `!!cancellation fee!!`. The card has no field for used points, so write them here.
- Points earned: pass `v_points_earned` from the confirmation page, or
  `v_points_earn_eligible: true` with `party_size` and `visit_time`. Dinner earns
  50 per person and lunch 10, about 9 days after the visit. Leave it out for
  guests and places that are not eligible.

## Record and reminders

- `bookings add --booking-json <booking.json>` saves it in the user's Muse only.
- Second account on one platform: add `account`, a short label, never an email.
- Schedule a reminder for the day before the visit in Japan, in the user's
  morning. If the visit is today or tomorrow, remind in this conversation.
- The reminder has restaurant, date, weekday, party, cancellation deadline, arrive
  10 minutes early, watch for messages from the restaurant, and call if late.
- `bookings reminders --within-days 1` lists what is due. Then add `--mark --id <record_id>`.
- `waiting` there lists requests without an answer. Look on the platform or in the confirmation email. Accepted: show a new
  card and `bookings update --id <id> --status confirmed`. Declined: `--status cancelled`.
- `reminder_day_before: false` in the booking JSON turns it off, only when the user asks.
- Limited points expire on the 28th, six months after the visit. Schedule a reminder
  30 days before that date.

## Waiting list

- Add: `waitlist add --name <name> --url <url> --area <area> --date <date> --time <time> --people <n>` (supports `--provider` for Tabelog/TableCheck/Ikyu/Hot Pepper, and `--also all` to watch all connected platforms for an opening).
- Schedule `waitlist check`, more often as the date gets closer, at polite intervals. It only
  reads availability and never books. Do what `action` says.
- `ask_user_to_choose_course`: seats are open only with a course. Show the courses and prices
  and ask, since the watch agreed to seats only.
- `wait_for_opening`: the day is not on sale yet. `open_until` is the last day on sale now. Check once a day until it
  opens, and never promise when that is.
- `ask_user_to_send_request`: only a request is possible, and the restaurant decides. Ask once, then go on watching.
- `availability_status: unknown` is not full: `unchecked_providers` gave no answer. With
  `ask_user_to_confirm_place`, show the place found and ask before booking.
- `waitlist remove --index <n>` ends a watch. Stop its schedule too. Expired watches are
  marked and no longer checked.
- A watch is separate from recommendations. Keep its restaurant and slot unless the user picks another.

## Change a booking

- Offer date, time, party size, seating and notes with their current values.
  Fields the user does not mention stay the same.
- Check the new slot with `vacancy` or `booking-check`. If it is not confirmed,
  leave the booking alone and offer near slots or a wait.
- Check the change fee, the change deadline and whether the old booking is already in its
  cancellation-fee period. If a fee cannot be read, say so.
- In old → new, include the Japanese note. If the old booking had a course, flag course → seat-only.
- On Tabelog's Japanese site open the booking record and look for 予約変更. A guest booking
  opens with booking number, email link and phone number, without an account.
- On TableCheck open the confirmation email's reservation link to view, change, or cancel (no account needed).
- On Ikyu open `https://restaurant.ikyu.com/me/reservations` (logged in) to view, change, or cancel; check `cancel_policy` from `booking-check`.
- On Hot Pepper log in with Recruit ID at `https://www.hotpepper.jp/CSP/yoyaku/` to view, change, or cancel; its terms are not in `booking-check`, so read them there.
- With a change entry, edit in one pass. Without one, verify the number of the new booking
  before cancelling the old one, and verify the cancellation too.
- If the new booking fails, the old one stands. If only the cancellation fails,
  report both booking numbers and the fee risk at once.
- A place with no online booking cannot be changed online. Give its phone number.

## Update everything else

- Change: `bookings update --id <id> --version <n> --booking-json <new.json>` and reschedule
  the reminder. Points are recalculated, so ask again before using them.
- Cancel: the same with `--status cancelled` and delete the reminder.

## Session sync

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

## Points

- Report balance, limited balance, expiry and history exactly as returned.
- When `expiry_alerts.remind` is true, tell the user now: amount, date, days left.
  Otherwise schedule a reminder for `remind_from`.
- `login_required: true` means there is no session.

## Visit history

- Check `history status` before offering personalization. If `may_offer` is false,
  respect the recorded answer. Use `history consent --answer yes|no|later|revoke`
  for an explicit decision. A one-time read cannot undo a refusal or withdrawal.
- Offer once: 「要我看你以前去過的餐廳，之後推薦更準嗎？只在你自己的 Muse 裡分析，不上傳。」
  Without a yes, recommend from this conversation and do not ask again.
- `history --consent --save-profile` keeps only a taste profile. `history --revoke`
  deletes it, and you confirm in one line.
- Use `history show` to explain the aggregate and `history exclude --cuisine ramen`
  to correct a cuisine. Count only confirmed visits. Never infer meals from missing data.
- On `consent_required`, `login_required`, `parse_warning` or `history_link_not_found`, stop and say
  why. Guest bookings have no history.
- The profile adds a small ranking bonus. What the user asks for now comes first,
  then allergies and dislikes, then the profile. Keep suggesting new cuisines.
- Explain by pattern: 「你常吃清湯系，這間應該合你」. The user can ask what was learned,
  correct it or delete it.

## Feedback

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
- Taste profile: `favorite profile` only after the user agrees Tabi may learn
  from favorites. It returns cuisine/area/price-band/tag counts from code;
  use it to sharpen recommendations, local only.
- Nearby favorites: get device coordinates once, run
  `favorite nearby --lat <lat> --lng <lng> --within-km 1`, then discard the
  coordinates. Report distance from code, never estimate it.
- Share: `favorite share` (names/links/Maps links) or
  `favorite export-kml --out <file>` for Google My Maps import.
- Save into Google Maps list (phone-simple, batch HTTP inside the browser):
  1. Confirm target list name. Run `favorite maps`; use its `save_plan`.
  2. Open Google Maps in the built-in browser signed in as the user. Save one
     place through the UI into the target list while capturing that single
     `entitylist/createitem` request URL as the session template.
  3. For each remaining place, resolve its Maps feature id (`0x...:0x...`
     from its place URL) and coordinates; build its createitem URL by changing
     only coordinates, feature-id decimal pair and name
     (`tabetai.domain.favorites.createitem_url` is the reference logic).
     Keep list id and session tail untouched.
  4. Fetch those URLs serially from inside the signed-in Maps tab with
     credentials included, ~60-100 ms apart. HTTP 200 with the XSSI prefix is
     success; on 400, re-harvest the template once, then fall back to UI
     saving or KML and say which places failed.
  5. Verify names/count in the target list before reporting success.
  Never log, save, send or reuse the template/session tail outside that tab,
  and never extract Google cookies for an external pure-HTTP client.

## Special cases

- **Children**: ask only if the user mentions them: how many, ages, stroller or high chair. They usually
  count as guests and may need a child course. Some places have an age limit. Confirm it on the Japanese page.
- **9 or more people**: give the phone number after the pick and suggest calling. Do not claim
  Tabelog has a limit of 8.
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
- **Bug reports**: when a command or provider fails unexpectedly, run `bug-report --title ... --command ... --error ...` to build a privacy-sanitized preview, show the full sanitized text to the user, and only run `--submit --consent` (or share `prefilled_issue_url`) after their explicit approval.
