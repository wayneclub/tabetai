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
  clock at the place and the next half hour. "Tonight" needs a time, so pass that.
- Places listed as closed then, and places whose hours could not be confirmed, are already left out.
  `visit` holds the time used and how many were closed. Only when nothing could be confirmed open
  do unconfirmed places appear, with `visit.hours_unconfirmed` true: say plainly that their hours
  are unconfirmed and to phone first, never present them as open.
- Say what is known about each card, in a few words. `requested_slot` available: a seat was open when
  checked, so book before going. `open_then` open: open by its listed hours, seats unknown. `open_then`
  unknown: neither is known, so phone first.
- If they must be sure of a seat, name only the places with `requested_slot` available and say how many there are.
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
