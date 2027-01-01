# Where to search

How to turn an unclear place into one name for `--area`.

| Need | Section |
|---|---|
| "Nearby" with no area | Nearby |
| They want to go now | Going now |
| A sight, a landmark or Mt. Fuji | Sights |
| The area is unknown, or the search covered more than asked | Unknown or wider areas |

## Nearby

Only when the user asks for nearby, or is in Japan and names no area. A named area
always wins.

1. Take one fix from the paired device with `location.get`. A permission prompt is
   normal. If location is not shared, call `location.set_sharing_mode` with
   `when_chatting`, never `always` or background tracking.
2. Turn the fix into the nearest station or area **name**. There is no lat/lng option.
3. Name it in the waiting line so the user can correct it
   (「你在新宿站附近，我找這附近的…」). If they correct it, run again with theirs.
4. Fix outside Japan and no Japanese destination: use the area with its city, as for any place abroad.
5. Denied, no device, fix failed or area unknown: ask for the area once. Never guess or
   ask for permission again in the same request.
6. Coordinates are used once and discarded, never saved anywhere. One fix per nearby request.

## Going now

- "現在", "馬上", "等一下": add `--now` instead of `--date` and `--time`. The program takes the
  clock at the place and the next half hour. "Tonight" needs a time, so pass that. Add `--confirmed-only` when
  the user wants only confirmed opening hours.
- Show the confirmed cards as delivered. The time in `visit` is the estimated local arrival; listed service does
  not guarantee a walk-in seat. Do not show reservation availability on a recommendation card. If
  `visit_assessment.notice` is present, mention it before the user leaves.
- When confirmed cards are fewer than requested, show `alternatives` in their own short section using
  `alternative_heading` and their supplied labels. They are unconfirmed, not ranked cards, not part of the
  comparison or Pick for me; show no reservation details. Briefly say which source has ordinary hours covering arrival,
  without claiming those hours apply to a holiday.
- Offer `visit_actions` after the confirmed cards and alternatives, including when there are no cards. Do not
  widen the area or change the meal time without the user's choice.
- To check a lead, use its original URL and the same local arrival. Verify the current time-specific hours
  on the exact branch's public page (or show its contact details). Do not change it to confirmed without new evidence,
  infer opening from its popularity, or make a booking.
- Listed hours do not show a sudden closing or a private party.

## Sights

- Map a sight to its nearest area or station. Common sights are built in, and
  `query.landmark` records the match. Say which area was searched. Walking minutes
  are from the station, not the sight.
- 河口湖站, 河口湖, 富士山站 and 富士吉田 are different. Ask which one "富士山" means.

## Unknown or wider areas

- An error with `choices` means several places share the name. Follow its `next_step`.
- Pass a known area name or a verified Tabelog code path, never a guessed code.
- Unknown name: try the nearest station or the city once, and say so.
- If `area_searched.wider_than_asked` is true, say which area was really searched.
- If `query.area_fallback` is true, say the area was unknown and same-named places may be mixed in.
