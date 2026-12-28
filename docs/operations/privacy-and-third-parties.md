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

- For Japanese name and area searches the public Cloudflare Worker looks up
  a SHA-256 digest of the normalized market, area and restaurant name in D1.
  A digest is guessable. Cloudflare sees IP and request metadata. No party size,
  dates, credentials or booking records are sent. Use `--live` to bypass it.
  Only an exact, unique identity is returned. Misses and errors use live search.
  The index has no public write endpoint. A result never proves availability.
- Muse requests one embedded photo per recommendation by default. Low-data
  requests use text. Image transfers by the host differ from mobile traffic.
- Card photos are downloaded directly from Tabelog image hosts. The final media
  step embeds raster bytes in the host's HTML, so image display does not
  require a second source request. No image proxy is used and no booking data
  is sent. Clicking a photo's source link still opens Tabelog's image host.
- `official-check` reads the picked restaurant's own site and the booking page it links to, such as EBICA,
  Resty (EPARK), Toreta or a platform. They see the shop, the date, the party size and an ordinary page visit, but no name or
  phone. The user's own details go to the booking system only after the user approves the final
  confirmation and Muse sends the form.
- Google Maps links tell Google who opens them only when the user taps them.
- Search and recommend in the United States, and `search --provider yelp` anywhere, read Yelp's public GraphQL, signed out. Yelp sees the area, the words searched, the restaurant id and an ordinary request, but nothing about the user or the visit.
- `search --provider tripadvisor` reads Tripadvisor's public GraphQL and restaurant overview JSON, signed out. Tripadvisor sees the area, the words searched, the restaurant id and an ordinary request, but nothing about the user or the visit.
- `search --provider ifoodie` reads iFoodie's public JSON API, signed out. iFoodie sees the city, the words searched, the restaurant id and an ordinary request, but nothing about the user or the visit.
- Search and recommend in Korea read Naver Place's public GraphQL, signed out. Naver sees the area, the words searched, the restaurant id and an ordinary request, but nothing about the user or the visit.
- `recommend`, `favorite add` and `favorite maps` look restaurants up on Google Maps over plain HTTP, signed out and
  without cookies. A chosen place may also read Google Search's public review pages the same way. Google sees the
  restaurant's name, address or phone, its coordinates or feature id and an ordinary request, but nothing about the
  user or the visit. Continuation tokens stay in memory for the next page. `TABETAI_GOOGLE=0` turns this off for
  `recommend`. Review writers' names and photos are never kept.
- `favorite maps-save` runs in the user's signed-in Google Maps tab, once the user names a list. It sends
  the name, address and phone of the chosen favorites to Google, and saves only after a yes. Session values stay in that tab.
- Muse handles personal calendars. Tabetai creates no events and stores no device calendar identifiers in new records.

## Food preferences and visit history

Food commands use private JSON under `~/workspace` for preferences, feedback,
history consent and an aggregate taste profile. A one-time history read does
not grant future access. Ask before saving or enabling recurring history use.
`history consent --answer revoke` removes the profile and blocks subsequent
reads. Explicitly supplied dietary entries are independent. No raw visit
history belongs in bundles, logs, fixtures or Git. Evaluation output may
contain personal constraints and must stay in a private local directory.
