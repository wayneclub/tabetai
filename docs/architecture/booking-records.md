# Booking records

The user's own list of bookings, in `~/workspace/tabetai-bookings.json`. It is
never uploaded. `domain/booking_record.py` decides what one booking is, and
`application/workspace/bookings.py` runs the commands.

## One booking, one record

- `record_id` is given once and never changes. `version` goes up when the
  content changes. A sent reminder is not a content change.
- Two receipts are one booking only with the same platform, account and
  confirmation number. When no account was given on either side, they count as
  the same account. When neither names a platform, the restaurant must agree too.
- Without a number, only an identical repeat is the same booking.
- Anything less certain is kept as two records and reported in
  `possible_duplicates`. Nothing merges them automatically.
- Adding a receipt again fills in what was missing and can confirm a request.
  It cannot undo a change, reopen a closed booking or turn a confirmed one back
  into a request. `not_changed` lists the fields where the receipt disagrees.
- `update` is the only way to replace a number. The old one is kept in
  `replaced`, so its receipt does not come back as a new booking.

## Selecting a record

Use `--id`, with `--version` to refuse a record that changed since it was
shown. `--index` changes nothing and answers with the id at that position,
because positions move whenever a booking changes.

## Files from before ids

They work as they are. A read derives the same id each time and writes nothing.
The next change saves the ids for the whole file. `bookings check` counts
records without an id and possible duplicates, and also writes nothing.

The new fields are additions, so an earlier version can still read the file.
It would again merge two bookings of one slot, and drops the new fields of a
record it changes. Bookings overwritten before this change cannot be recovered.

## Writing at the same time

`locked(path)` in `storage/workspace.py` holds a file from read to save and
gives up after ten seconds without saving. It uses `flock`, so on Windows, and
on network folders without `flock`, run one command at a time. Favorites and
the waitlist save atomically but do not hold the lock yet.
