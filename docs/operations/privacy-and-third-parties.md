# Privacy and third parties

All execution, credentials, preferences, and booking state run and stay
locally in each user's own host environment (such as Muse AI or Gemini);
Tabetai operates no central server and collects no user information.

Booking records are private even without a name on them (number,
restaurant, date and time, party size, amounts, itinerary) and are
never uploaded to GitHub or anywhere public. Examples and tests use
entirely fictional data, and every push is scanned file by file before
it goes out.

Third parties:

- Card photos are downloaded directly from Tabelog image hosts. The final media
  step embeds raster bytes in the host's HTML, so image display does not
  require a second source request. No image proxy is used and no booking data
  is sent. Clicking a photo's source link still opens Tabelog's image host.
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
