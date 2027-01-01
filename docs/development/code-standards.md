# Code standards

For everyone who changes `src/tabetai/`, human or AI. Several agents work here at once, so the aim
is that a behavior has one place, and that the next writer can find it.

## Before writing

1. Search for the behavior first, by purpose and by a likely name.
2. If it exists, use it. If it almost fits, extend it and keep its callers' results.
3. If two platforms need the same thing, move it to the shared module in the same change. Do not
   copy it with a plan to merge later.

| Need | Use |
| --- | --- |
| Send one signed-out request, report a refusal, cap the size | `providers/transport/reading.py` |
| Send any other request | `providers/transport/web.py`: `urlopen` for a platform, `page` for a text page, `once` for our own services and for a request that changes something |
| Space the requests to a host | `RULES` in `providers/transport/host_turn.py`; the pause after a 429 is in `cooldown.py`. For half an hour after a 429 the host is asked three times more slowly |
| Ask a platform one question once | `keep` of `reader` in `providers/transport/reading.py`: the answers that later commands may use again. Never name seats or a queue. For Google only facts are kept, never what guests wrote |
| Keep or open an HTTPS connection | `providers/transport/connections.py`, through `keepalive` or `PublicHTTP` |
| Keep an answer on disk, or replace a file safely | `providers/transport/disk_cache.py` |
| Read an id, rating, count, coordinate or photo from a listing | `providers/clients/listing.py` |
| Page through a list, drop duplicates, order it, reuse a menu already read | `providers/adapters/list_workflow.py` |
| Turn a food word into an ID, or an ID into a market's word | `domain/market_food.py` |
| Market search labels and search-only synonyms | canonical `editorial/food-authoring/core.json` via generated SQLite and `domain/market_food.py` |
| City and district aliases | `domain/market_places.py` with country inference restricted in `domain/destination.py` |
| Korean phrase boundaries and token rewriting | `providers/clients/korean_query.py` |
| Whether two listings are one restaurant | `domain/venue.py` |
| Which platforms a country uses | `providers/markets.py` |
| A fixed fact about a platform | `providers/profiles.py` for adapters, `knowledge/platforms.json` for shared decisions via `domain/platforms.py` |

## Rules

- **A card shows only the restaurant's own photos**, never one from a review, a diner or a blog. Filter by the
  uploader in the adapter (OpenTable `source`, Google `bizbuilder:`, the top of a Tabelog page, inline's own files).
  When the address tells, add it to `guest_photos` in `knowledge/platforms.json`: `restaurant_photos` checks every card.
  A photo whose uploader the platform does not name (a list cover, Yelp's page photos) stays in `photo_url` or
  `cover_urls` and only follows the official ones. A menu board is no photo of the place: keep it in `menu_photos`.
  A card with fewer than five is filled up from Google Maps, always after the platforms' photos and covers: the
  restaurant's uploads first, then photos that were not sent with a review. Google does not label menus and
  notices, so `domain/printed_page.py` looks at a small copy; it runs on the map's photos only. The storefront is for a place without any photo.
- **Never read a host that `INSTALL.md` does not name.** Muse stops the search and asks the user about each new one, so
  photos from every restaurant's own site are not an option.
- **No platform names in shared code.** `application/`, `domain/`, `presentation/` and `commands/`
  ask for a fact or a capability. If the fact is missing, add it to the profile.
- **An adapter holds only what differs.** Requests and parsing go in its client, the row shape in
  the adapter, and the shared workflow stays shared.
- **One function, one step.** Aim for 60 lines and split before 120. An older function over the
  limit may not grow: take out the step you are changing.
- **Name inputs and results.** A step takes what it needs and returns one result. Do not read or
  change another step's local state through an inner function.
- **Shared means the same meaning,** not only the same text. Two rules that look alike but change
  for different reasons stay apart. A shared function with a flag per platform is a sign of this.
- **Unknown stays unknown.** Never fill a missing price, rating or seat to simplify code.
- **One table per kind of name.** Do not add another table of cuisines or districts. Add the label
  or alias to the shared vocabulary, and keep only a platform's own codes beside the platform.
- **Safety words are apart.** Allergens and diet rules never share a table with search words.
- **A refusal reaches the caller.** Never catch 401, 403 or 429 and return an empty list.
- **Delete what you replace,** in the same change: code, tests of its internals and documents.

## A refactor

- Changes no result. A fix found on the way is a separate commit.
- Compares old and new code on the same inputs. Passing tests alone do not show that nothing changed.
- Leaves fewer lines of runtime code, or says why not.
- Starts no extra request and does not slow the start of a command.

## Working beside other agents

- Look for uncommitted work in the files you need. Take other files, or wait for it to land.
- Keep one purpose per commit, and move code separately from changing it.
- Write results and dates in `docs/operations/`, not plans per version. Delete a plan once it is
  done: Git keeps it.
