# Favorites

- The heart on a card saves to widget state
  `{favorites: [names], selections: {...}}`. Keep both keys when writing.
- After showing cards, save new hearts with `favorite add --summary <recommend-summary.json> --rank <n>`.
- Keep a local list the user can ask to see any time ("看收藏"): name, area, cuisine, rating, price
  range, platform links, saved date. Show it as cards like recommendations.
- `rating_from` names the platform of a rating. Without it, the rating is Tabelog's.
- "Show favorites" is `favorite list`. "Compare favorites" is
  `favorite compare --out-dir <dir> --lang <lang>`, shown like other cards.
- Remove with `favorite remove --index <n>`. A name that matches several is refused.
- Favorites are snapshots. Check `detail` and `vacancy` again before booking one.
- Taste profile: `favorite profile` only after the user agrees Tabi may learn
  from favorites. It returns cuisine/area/price-band/tag counts from code;
  use it to sharpen recommendations. It stays local and is never uploaded.
- Nearby favorites: get device coordinates once, run
  `favorite nearby --lat <lat> --lng <lng> --within-km 1`, then discard the
  coordinates. Report distance from code, never estimate it.
- Share: `favorite share` (names/links/Maps links) or
  `favorite export-kml --out <file>` for Google My Maps import.
- Google Maps list: `favorite maps` (`--index <n>`, repeatable, for some), then follow its `task`. The user opens
  the link in Google Maps, presses Save (儲存) and picks a list. No sign-in on our side.
- Only if they ask you to save to Google Maps: `favorite maps-save --list <name>`
  in the signed-in Maps tab, following each `task`. Never read or send its cookies.
