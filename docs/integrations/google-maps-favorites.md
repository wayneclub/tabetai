# Google Maps favorites

## Default: a link

`favorite maps` prints official [shortlist links](https://developers.google.com/maps/documentation/urls/get-started#create-a-shortlist).
The user opens one in Google Maps, presses Save and picks a list. We need no sign-in, browser or cookie.

- Google allows 20 places in a link, so more favorites give more links. Each needs its own Save.
- A link needs place ids. `recommend` and `favorite add` store them in the favorite's `google` field,
  and `favorite maps` looks up the missing ones.
- A favorite without a proven match is never put in a link. It is listed under `unsure` with choices
  (`--pick INDEX=PLACE_ID`), `not_found`, or `failed` when Google could not be read.
- Only the user sees whether the places were saved, so the program never claims it.

### Where the ids come from

`providers/clients/google_places.py` calls `/search?tbm=map` and reads each place record by position: 10 feature id,
11 name, 9 coordinates, 39 address, 178 phone, 4 rating and review count, 32 description, 78 place id.
`/maps/preview/place` adds 31, the review lines. A place id is the feature id's two numbers in
base64. The program computes it and drops a place whose own id differs, since the positions have then moved.

## Advanced: save it for the user

`favorite maps-save --list NAME` saves local favorites into one existing Google
Maps list, when the user asks for that. The program decides everything that can be decided by code. The host
runs two scripts in the user's signed-in Maps tab and asks one question.

### Flow

1. **Check** (reads only). The script finds the list by name, reads its count and
   searches Maps for each favorite. The program then matches the candidates with
   `domain/venue.py`, the same proof used between booking platforms.
2. **Confirm.** The output names the list, its count, each Google place to be
   saved, and what is unsure or missing. `--pick INDEX=CHOICE` settles an unsure one.
3. **Save.** One `createitem` request per place, in order, then the list is read
   again until the accepted places show or the reads run out.
4. **Report.** A place counts as saved only if the list shows it. The rest are
   listed one by one with a reason. A last script opens the list for the user.

`application/workspace/maps_tab.js` is the only code that runs in the tab.
`application/workspace/maps_save.py` runs the steps and `domain/maps_save.py`
holds matching and the report.

### Why it is built this way

- **No first save by hand.** The page the user is signed in to already holds the
  session id and action tokens that a save needs. The script reads them, uses them
  in the same tab and never returns them.
- **Phones.** The mobile Maps page has none of these values. `/maps?force=tt`
  returns the desktop page to a phone browser too, so the script fetches that.
- **Never the first search hit.** One building can hold several shops of a brand,
  and some answers hold only the district's id. Only a proven match is saved.
- **The save token moves.** It was entry 28 of `APP_OPTIONS[28]` in the sources
  below. On HTTP 400 the script tries up to eight neighbours on the first place. A
  wrong token changes nothing. If all fail, the batch stops.
- **Google's human check** (`/sorry` or HTTP 429) stops the batch at once.

These endpoints are not public and may change without notice. Request shapes were
learned from [miros/dotfiles](https://github.com/miros/dotfiles),
[YellowViking/sabbatical-2026](https://github.com/YellowViking/sabbatical-2026),
[places-sync](https://github.com/alexjmiller5/places-sync) and
[Multiplex](https://github.com/IntelliTect-dev/Multiplex). No code was copied.

## Verified

- 2026-12-27, real Google, signed out: `favorite maps` found three Tokyo favorites in 2.6 s. The link
  opened those places on the desktop and phone pages, with a Save button on the phone page.
- 2026-12-27, real Google, signed out, phone page: the desktop page state is
  readable, sign-out is recognised, and three Tokyo favorites were found in 2.7 s
  and matched, including a shop with sister shops at the same address.
- 2026-12-27, real account, by hand: one place was saved from the Google Search place
  panel into an existing list. The phone page's Save button only stars a place.
- `tests/test_maps_save.py` runs the real script in Node against a stand-in for
  Google: refusals, a moved token, late reads, a human check, wrong list names.

## Not verified

The shortlist link inside the Google Maps app, and the list after pressing Save there.

On a real signed-in account: reading the lists, `createitem` for several places,
reading the list back, opening it on a phone, and running the scripts in Muse's
own browser.

## Hard rules

- Never return, log, store or send cookies, tokens, the session id, the list id or
  a request address from the tab.
- Save only into a list the user named, after they confirmed the places.
- Favorites stay on the device. Share and KML export only on request.
