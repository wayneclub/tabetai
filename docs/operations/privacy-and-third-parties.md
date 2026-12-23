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
- Google Maps links send the restaurant to Google only when the user taps them.
- Calendar events are created on the user's own paired device. No calendar file is
  hosted and no calendar link is used.
