# Privacy and third parties

Booking records are private even without a name on them (number,
restaurant, date and time, party size, amounts, itinerary) and are
never uploaded to GitHub or anywhere public. Examples and tests use
entirely fictional data, and every push is scanned file by file before
it goes out.

Third parties:

- Card hero photos are enhanced via the wsrv.nl image proxy. The
  Tabelog image URL is sent there; no booking data is sent.
- Google Maps and Google Calendar links send the restaurant or event
  details to Google only when the user taps them.
- The Apple calendar button uses an .ics file uploaded to Muse's
  built in file storage as a public link that expires in about
  48 hours. Anyone with the link can download it, so the user's Muse
  asks for approval before uploading. The same .ics is always attached
  in chat as a non expiring backup.

Agent installation paths live in [INSTALL.md](../../INSTALL.md).
Architecture and contribution guidance live in
[architecture](../architecture/README.md), [AGENTS.md](../../AGENTS.md), and
[CONTRIBUTING.md](../../CONTRIBUTING.md).
