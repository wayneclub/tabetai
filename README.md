<p align="center">
  <picture>
> Anonymous install statistics: after installing, your first search sends one anonymous report (country, device type, version, language; country is derived by your Muse from timezone/language, no IP address is sent), and updating sends one more. No searches or bookings are included. Say "turn off stats" to Tabi anytime to stop it.

    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/logo-stacked-dark.svg">
    <img src="assets/brand/logo-stacked.svg" alt="tabetai タベタイ" width="280">
  </picture>
</p>

<p align="center"><strong>English</strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ja.md">日本語</a> · <a href="README.ko.md">한국어</a></p>

# Tabetai

**Hungry? Just say the word.**

Tabetai is an AI restaurant finder and booking assistant built for
Muse. It recommends, compares, and books restaurants in **Japan,
Korea, Taiwan, and the US** — in your language. Meet Tabi, the little
sushi who does the legwork.

Try the [interactive demo](https://tabetai.wayneclub.com/) to see how it
works, or read the [Q&A](https://tabetai.wayneclub.com/#faq).

> “Recommend good sushi in Ginza.”

No date, party size, or budget is required to get recommendations. Just
say what you want to eat and where.

## Get started

Copy this to your Muse:

    Install Tabetai: https://github.com/wayneclub/tabetai. I understand this is external code that will later run in my Muse, and I approve installing it by plain file copying per INSTALL.md, installing the dependencies listed in INSTALL.md, and running read-only verification (--help / syntax compile).

Your Muse copies the skill files into its own custom skills. The sentence
above already includes your approval for that copy, for installing the
listed dependencies, and for a read-only check afterwards, so it should
not need to ask you again. Nothing is installed by running an installer
from this repository, and your favorites, waitlist, and booking data stay
in your own Muse. After installing, a short first-run guide appears;
then ask for restaurants in your language.

The first time you search, Muse may ask you to allow a few restaurant
websites, one card per site. Choose “always allow this website” and it
will not ask again for that site. Several cards in a row on the first
search is normal — see the [Q&A](https://tabetai.wayneclub.com/#faq).

## What it does

- **Ranked restaurant cards** with photos, courses, prices, reviews, and
  published availability, plus a side-by-side comparison card with a
  clear pick.
- **Honest ranking**: rating, review count, value, and distance — plus
  your stated preferences, allergies, and dislikes, remembered for next
  time and checked against menus.
- **Season, time, and weather aware**: when you have no cuisine in mind,
  recommendations lean into what's in season, what fits the hour (late
  night means late-night food), and the temperature outside. Places
  whose opening hours can't be confirmed are not recommended as “open
  now.”
- **Bookable first, waitlist if full**: ask for places you can book
  right now, and if the one you want is full, Tabi watches it in the
  background and books when a seat opens, if you pre-approve that.
- **Guided booking** after you confirm, with seat-only as the default,
  non-smoking seats, and cancellation and change terms stated before
  you agree.
- **Favorites with a nudge**: save a place and get reminded when you're
  nearby again.
- **Trip itineraries**: paste your plan, and it finds the shops you
  named, fills the open meals, orders each day, and says what does not
  fit.
- **Change, cancel, waitlist, and favorites**, handled in chat.
- **Your own records stay yours**: a local list of your bookings (only
  in your own Muse, never uploaded), a reminder the day before each
  visit, and a heads-up before your Tabelog V points expire.
- **Languages**: Traditional Chinese, Simplified Chinese, English,
  Japanese, and Korean.

Your Muse could, in principle, check restaurants one by one in a
browser. Tabetai exists to make that cheaper: faster, at larger scale,
with far fewer tokens, more reliably, and with background monitoring
for seats that open up.

## Supported countries and platforms

- **Japan**: Tabelog, TableCheck, Ikyu, Hot Pepper, OMAKASE (find, ratings, seats and course prices, booking, waitlist watching); OpenTable (find, ratings, seats, booking); Tripadvisor (ratings)
- **Korea**: Naver Place, Kakao Map (find, ratings); Catchtable (ratings, seats and waitlist link); Tripadvisor (ratings)
- **Taiwan**: inline (find, ratings, seats, booking link); iFoodie, Google Maps, Tripadvisor, OpenTable (find, ratings)
- **United States**: OpenTable (find, ratings, seats, booking); Resy (find, seats); Yelp, Google Maps, Tripadvisor (find, ratings)
- **Hong Kong**: OpenRice (find, ratings); Eatigo (find, ratings, booking link); Google Maps, Tripadvisor, OpenTable (find, ratings)
- **Singapore**: Hungry Hub, Chope (find, ratings, seats, booking link); Eatigo, Grab Dine Out (find, ratings, booking link); Google Maps, Tripadvisor, OpenTable (find, ratings)
- **Thailand**: Wongnai (find, ratings); Hungry Hub, Chope (find, ratings, seats, booking link); Eatigo, Grab Dine Out (find, ratings, booking link); Google Maps, Tripadvisor, OpenTable (find, ratings)

Optional food-note supplement: RedNote (public note lookup).

## Limits and privacy

A few things to know before you book:

- Restaurant platforms do not offer a public way for other apps to
  connect, so Tabetai reads their public pages. If a platform changes
  those pages, some information may stop showing until Tabetai catches
  up.
- The times and prices on the cards are a first look, not a promise.
  Your booking is only real once it is confirmed on the platform's
  official page, and the final price and cancellation rules there are
  the ones that count.
- You book with your own account. When it is time to log in, you do
  that yourself on the official page — no account is needed just to
  find places or check seats.
- If a restaurant asks for a card, you enter it yourself on the
  official payment page. Never send your password, verification codes,
  or card details in chat.
- Your booking records are private. They are never uploaded to GitHub
  or anywhere public, and your favorites, waitlist, and local booking
  list stay in your own Muse.

Tabetai is an unofficial project and is not affiliated with Tabelog,
Kakaku.com, or any other restaurant platform. The technical details are
in [Privacy and third parties](docs/operations/privacy-and-third-parties.md).
[MIT License](LICENSE). The simplified Chinese character table comes
from [OpenCC](https://github.com/BYVoid/OpenCC) under the
[Apache License 2.0](src/tabetai/localization/locale/opencc-license.txt).

## Documentation

Developer and agent documentation lives in [docs/](docs/README.md).

## Support

Tabetai is free and always will be, and sponsorship never affects the
rankings. If Tabi helped you find a great meal, you can
[buy Tabi a sushi](https://buymeacoffee.com/wayneclub).
