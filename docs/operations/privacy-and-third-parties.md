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
- `official-check` reads the picked restaurant's own site and the booking page it links to, such as EBICA,
  Resty (EPARK), Toreta or a platform. They see the shop, the date, the party size and an ordinary page visit, but no name or
  phone. The user's own details go to the booking system only after the user approves the final
  confirmation and Muse sends the form.
- Google Maps links send the restaurant to Google only when the user taps them.
- Muse handles personal calendars. Tabetai creates no events and stores no device calendar identifiers in new records.

## Food preferences and visit history

Food commands use private JSON under `~/workspace` for preferences, feedback,
history consent and an aggregate taste profile. A one-time history read does
not grant future access. Ask before saving or enabling recurring history use.
`history consent --answer revoke` removes the profile and blocks subsequent
reads. Explicitly supplied dietary entries are independent. No raw visit
history belongs in bundles, logs, fixtures or Git. Evaluation output may
contain personal constraints and must stay in a private local directory.
