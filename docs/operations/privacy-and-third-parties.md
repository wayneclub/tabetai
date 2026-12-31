# Privacy and third parties

Credentials, preferences and booking state stay in the user's host environment.
The optional public identity service receives the lookup described below.
The R2 client accepts only non-storable responses and refuses redirects.
Older releases may retain a previously served answer for up to one hour.

Booking records are private even without a name on them (number,
restaurant, date and time, party size, amounts, itinerary) and are
never uploaded to GitHub or anywhere public. Examples and tests use
entirely fictional data, and every push is scanned file by file before
it goes out.

Third parties:

- Broad mixed discovery in New York, Los Angeles, Taipei, Ginza and Umeda sends a canonical
  market, city code, category and locale to the Cloudflare Pool. IP is visible
  to the edge rate limiter. No host results or personal records are uploaded.
  See [directory retention and controls](../../infra/pool/README.md).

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
- `official-check`, and outside Japan `booking-check --also all` and `waitlist --also all`, read the picked restaurant's own site and the booking page it links to, such as EBICA,
  Resty (EPARK), Toreta or a platform. They see the shop, the date, the party size and an ordinary page visit, but no name or
  phone. The user's own details go to the booking system only after the user approves the final
  confirmation and Muse sends the form.
- Search, recommend and seat checks read the local platforms of the asked market, signed out: Tabelog, TableCheck, Ikyu,
  Hot Pepper, OMAKASE and OpenTable in Japan, OpenRice in Hong Kong, inline in
  Taiwan, Hong Kong and Singapore, Hungry Hub, Chope, Eatigo and
  Grab Dine Out in Southeast Asia, TheFork in Europe, Yelp in North America, Europe and Australia, Zomato and Eat App in
  the Emirates, and Reztoran in Turkey. They see the area, the words searched or the restaurant id. A seat check adds the
  date, time and party size. None of them gets a name, a phone number or an allergy before the user confirms a booking
  or a waitlist seat they approved for automatic booking.
- Anonymous statistics go through the Cloudflare Pool address to Google Analytics: version, language, device type, country,
  install source and a random UUID that prevents double counting.
- A bug report goes to a Cloudflare Worker only after the user has seen the text and agreed. It becomes a public GitHub issue.
- RedNote supplements search public notes by restaurant name and area, on RedNote and through Yahoo! JAPAN Search.
- The website's privacy policy (`i18n/site/home-*.json`) states the same for users. Change both together.
- Google Maps links tell Google who opens them only when the user taps them.
- `booking-check --also all` by name outside Japan asks OpenStreetMap's public search about a name that Google Maps does not
  know and only one platform has. It sees the restaurant's name and the city, but nothing about the user or the visit. An
  address from it is shown with its `credit`.
- US recommendations in New York and Los Angeles and `search --provider resy` can send the
  search words and a fixed city center to Resy. Venue search does not include party or visit details.
- Mixed discovery and `search --provider tripadvisor` read Tripadvisor's public GraphQL, restaurant overview JSON and menu JSON, signed out. Tripadvisor sees the area, the words searched, the restaurant id and an ordinary request, but nothing about the user or the visit.
- Taiwan mixed discovery and `search --provider ifoodie` read iFoodie's public JSON API, signed out. iFoodie sees the city, the words searched, the restaurant id and an ordinary request, but nothing about the user or the visit.
- Search and recommend in the United States, and `search --provider yelp` anywhere, read Yelp's public GraphQL and menu pages, signed out. Yelp sees the area, the words searched, the restaurant id and an ordinary request, but nothing about the user or the visit.
- Search and recommend in Korea read Naver Place's public GraphQL, signed out. Naver sees the area, the words searched, the restaurant id and an ordinary request, but nothing about the user or the visit.
- Search and recommend in Korea also read Kakao Map places from Daum search HTML and the unsigned place API. Daum and Kakao see the area, the words searched, the place id and an ordinary request, but nothing about the user or the visit.
- After a pick in Korea, and `search --provider catchtable`, Catchtable's public API is read signed out. Catchtable sees the shop name, the restaurant id, and with a date the party size, but nothing about the user.
- Search and recommend in Thailand read Wongnai's public HTML pages, signed out. Wongnai sees the area, the words searched, the restaurant id and an ordinary request, but nothing about the user or the visit.
- Search and recommend in Hong Kong read OpenRice's public JSON search and review APIs, signed out. OpenRice sees the area, the words searched, the restaurant id and an ordinary request, but nothing about the user. A seat check adds the date and party size.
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
